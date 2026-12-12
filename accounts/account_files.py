"""Simple atomic CSV account storage, with read-only legacy compatibility.

No database is created or migrated. Legacy SQLite rows stay in their source;
CSV deletion markers hide a legacy history row without rewriting that source.
The existing public history import/export format is independent of these files.
"""
import csv
import io
import json
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import time, time_ns
from uuid import uuid4
from PyQt6.QtCore import QIODevice, QLockFile, QSaveFile
from accounts.account_storage import (
    HISTORY_LIMIT,
    SESSION_SECONDS,
    RequestError,
    password_hash,
    read_credentials,
    AccountStorage,
)
HEADERS = {'accounts': ['id', 'email', 'salt', 'password_hash'],
 'sessions': ['token_hash', 'owner', 'expires_at'],
 'history': ['id',
             'owner',
             'created_at',
             'product',
             'action',
             'details',
             'snapshot_present',
             'parameters'],
 'history_deleted': ['owner', 'entry_id']}

class FileAccountStorage:

    def __init__(self, legacy_database):
        self.legacy_path = Path(legacy_database)
        self.directory = self.legacy_path.parent
        self.path = self.directory / 'accounts.csv'

    def read(self, name):
        path = self.directory / (name + '.csv')
        if not path.exists():
            return []
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream, delimiter=';', strict=True)
            if reader.fieldnames != HEADERS[name]:
                raise RequestError(503, f'Неизвестный формат файла {path.name}. Файл не изменён.')
            rows = list(reader)
        if any((None in r or any((v is None for v in r.values())) for r in rows)):
            raise RequestError(503, f'Повреждён файл {path.name}. Файл не изменён.')
        return rows

    def write(self, name, rows):
        buffer = io.StringIO(newline='')
        writer = csv.DictWriter(buffer, HEADERS[name], delimiter=';')
        writer.writeheader()
        writer.writerows(rows)
        data = buffer.getvalue().encode('utf-8-sig')
        file = QSaveFile(str(self.directory / (name + '.csv')))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        if file.write(data) != len(data):
            error = file.errorString()
            file.cancelWriting()
            raise OSError(error)
        if not file.commit():
            raise OSError(file.errorString())

    def legacy_user(self, email):
        if not self.legacy_path.exists():
            return None
        with closing(sqlite3.connect(self.legacy_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute('SELECT id,email,salt,password_hash FROM users WHERE email=?', (email,)).fetchone()
            return dict(row) if row else None

    def legacy_history(self, owner):
        if not owner.startswith('legacy:') or not self.legacy_path.exists():
            return []
        user_id = int(owner.split(':', 2)[1])
        with closing(sqlite3.connect(self.legacy_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            user = db.execute('SELECT id,salt FROM users WHERE id=?', (user_id,)).fetchone()
            if user is None or self.legacy_owner(user) != owner:
                raise RequestError(401, 'Сеанс завершён. Войдите снова.')
            has_snapshot = 'snapshot' in {r['name'] for r in db.execute('PRAGMA table_info(history)')}
            columns = 'id,created_at,product,action,details' + (',snapshot' if has_snapshot else '')
            rows = db.execute(f'SELECT {columns} FROM history WHERE user_id=? ORDER BY id DESC', (user_id,))
            result = []
            for row in rows:
                item = dict(row)
                raw = item.get('snapshot')
                try:
                    item['snapshot'] = json.loads(raw) if raw else None
                except (ValueError, TypeError):
                    item['snapshot'] = None
                result.append(item)
            return result

    @staticmethod
    def legacy_owner(user):
        # A local user ID can be reused if somebody restores another old DB.
        # The original per-account salt is stable across normal history writes.
        return f"legacy:{user['id']}:{bytes(user['salt']).hex()}"

    def session(self, owner, email):
        token = secrets.token_urlsafe(32)
        now = int(time())
        rows = [r for r in self.read('sessions') if int(r['expires_at']) > now]
        rows.append({'token_hash': sha256(token.encode('ascii')).hexdigest(), 'owner': owner, 'expires_at': str(now + SESSION_SECONDS)})
        self.write('sessions', rows)
        return {'token': token, 'email': email}

    def authenticate(self, token):
        digest = AccountStorage.read_token(token).hex()
        row = next((r for r in self.read('sessions') if secrets.compare_digest(r['token_hash'], digest) and int(r['expires_at']) > int(time())), None)
        if not row:
            raise RequestError(401, 'Сеанс завершён. Войдите снова.')
        return row['owner']

    def request(self, path, *, data=None, token=None):
        self.directory.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.directory / 'accounts-files.lock'))
        if not lock.tryLock(5000):
            raise RequestError(503, 'Файлы аккаунта заняты другим окном. Повторите действие.')
        try:
            return self.route(path, data, token)
        finally:
            lock.unlock()

    def route(self, path, data, token):
        if data is not None and (not isinstance(data, dict)):
            raise RequestError(400, 'Ожидаются данные в виде объекта.')
        if path in ('/register', '/login') and data is not None:
            email, password = read_credentials(data, registering=path == '/register')
            users = self.read('accounts')
            user = next((r for r in users if r['email'] == email), None)
            legacy = None if user else self.legacy_user(email)
            if path == '/register':
                if user or legacy:
                    raise RequestError(409, 'Эта почта уже зарегистрирована. Войдите в аккаунт.')
                salt = secrets.token_bytes(16)
                owner = 'csv:' + uuid4().hex
                users.append({'id': owner, 'email': email, 'salt': salt.hex(), 'password_hash': password_hash(password, salt).hex()})
                self.write('accounts', users)
                return (201, self.session(owner, email))
            salt = bytes.fromhex(user['salt']) if user else legacy['salt'] if legacy else bytes(16)
            actual = password_hash(password, salt)
            expected = bytes.fromhex(user['password_hash']) if user else legacy['password_hash'] if legacy else bytes(32)
            if not (user or legacy) or not secrets.compare_digest(actual, expected):
                raise RequestError(401, 'Неверная почта или пароль.')
            return (200, self.session(user['id'] if user else self.legacy_owner(legacy), email))
        if path == '/logout' and data is not None:
            digest = AccountStorage.read_token(token).hex()
            self.write('sessions', [r for r in self.read('sessions') if not secrets.compare_digest(r['token_hash'], digest)])
            return (200, {})
        if path not in ('/history', '/history/delete'):
            raise RequestError(404, 'Действие личного кабинета недоступно.')
        owner = self.authenticate(token)
        rows = self.read('history')
        if path == '/history/delete':
            entry_id = (data or {}).get('entry_id')
            if type(entry_id) is not int:
                raise RequestError(400, 'Неизвестная запись истории.')
            if entry_id < 0:
                own = any((int(r['id']) == entry_id and r['owner'] == owner for r in rows))
                if not own:
                    raise RequestError(404, 'Запись не найдена в истории текущего аккаунта.')
                self.write('history', [r for r in rows if not (int(r['id']) == entry_id and r['owner'] == owner)])
            else:
                own = any((r['id'] == entry_id for r in self.legacy_history(owner)))
                deleted = self.read('history_deleted')
                marker = {'owner': owner, 'entry_id': str(entry_id)}
                if not own or marker in deleted:
                    raise RequestError(404, 'Запись не найдена в истории текущего аккаунта.')
                self.write('history_deleted', deleted + [marker])
            return (200, {})
        if data is not None:
            self.save_history(owner, data, rows)
            return (201, {})
        deleted = {int(r['entry_id']) for r in self.read('history_deleted') if r['owner'] == owner}
        entries = [r for r in self.legacy_history(owner) if r['id'] not in deleted]
        for r in rows:
            if r['owner'] != owner:
                continue
            snapshot = None
            if r['snapshot_present'] == '1':
                snapshot = {}
                for key, kind, value in csv.reader(io.StringIO(r['parameters'], newline=''), delimiter='\t', strict=True):
                    if kind not in ('str', 'int'):
                        raise RequestError(503, 'Повреждены параметры записи истории.')
                    snapshot[key] = int(value) if kind == 'int' else value
            entries.append({k: r[k] for k in ['created_at', 'product', 'action', 'details']} | {'id': int(r['id']), 'snapshot': snapshot})
        entries.sort(key=lambda r: r['created_at'], reverse=True)
        return (200, {'entries': entries[:HISTORY_LIMIT]})

    def save_history(self, owner, data, rows):
        product, action, snapshot = (data.get(k) for k in ['product', 'action', 'snapshot'])
        details = data.get('details', '')
        if not isinstance(product, str) or not product.strip():
            raise RequestError(400, 'Проверьте название товара в записи истории.')
        if not isinstance(action, str) or not 1 <= len(action.strip()) <= 64:
            raise RequestError(400, 'Проверьте действие в записи истории.')
        if not isinstance(details, str):
            raise RequestError(400, 'Проверьте описание результата.')
        if snapshot is not None and (not isinstance(snapshot, dict) or any((type(v) not in (str, int) for v in snapshot.values()))):
            raise RequestError(400, 'Проверьте параметры сохранённого расчёта.')
        entry_id = -time_ns()
        while any((int(r['id']) == entry_id for r in rows)):
            entry_id -= 1
        row = {'id': str(entry_id), 'owner': owner, 'created_at': datetime.now(timezone.utc).isoformat(timespec='microseconds'), 'product': product.strip(), 'action': action.strip(), 'details': details, 'snapshot_present': '1' if snapshot is not None else '0'}
        parameters = io.StringIO(newline='')
        if snapshot is not None:
            csv.writer(parameters, delimiter='\t').writerows(((str(k), 'int' if type(v) is int else 'str', str(v)) for k, v in snapshot.items()))
        row['parameters'] = parameters.getvalue()
        self.write('history', rows + [row])

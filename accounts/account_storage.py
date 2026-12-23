import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from hashlib import pbkdf2_hmac, sha256
from pathlib import Path
from time import time

from accounts.account_files import import_account_files


DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data" / "accounts.sqlite3"
PASSWORD_ROUNDS = 600_000
SESSION_SECONDS = 24 * 60 * 60
HISTORY_LIMIT = 100
EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash BLOB PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    product TEXT NOT NULL,
    action TEXT NOT NULL,
    details TEXT NOT NULL,
    snapshot TEXT
);
CREATE INDEX IF NOT EXISTS history_by_user ON history(user_id, id);
CREATE TABLE IF NOT EXISTS recovery (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash BLOB NOT NULL
);
"""


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def open_database(path):
    database = sqlite3.connect(path)
    database.row_factory = sqlite3.Row
    database.execute("PRAGMA foreign_keys = ON")
    return database


def password_hash(password, salt):
    return pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)


def read_credentials(data, *, registering):
    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        raise RequestError(400, "Введите почту и пароль.")
    email = email.strip().casefold()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise RequestError(400, "Проверьте адрес электронной почты.")
    if registering and not 15 <= len(password) <= 128:
        raise RequestError(400, "Введите пароль длиной от 15 до 128 символов.")
    if not 1 <= len(password) <= 128:
        raise RequestError(400, "Проверьте пароль.")
    return email, password


def create_session(database, user_id, email):
    now = int(time())
    token = secrets.token_urlsafe(32)
    database.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    database.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (sha256(token.encode("ascii")).digest(), user_id, now + SESSION_SECONDS),
    )
    return {"email": email, "token": token}


class AccountStorage:
    def __init__(self, database_path=DEFAULT_DATABASE):
        self.path = Path(database_path)
        self.initialized = False

    def initialize(self):
        if self.initialized:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(open_database(self.path)) as database:
            database.execute("PRAGMA journal_mode = WAL")
            with database:
                database.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
                if "snapshot" not in {row["name"] for row in database.execute("PRAGMA table_info(history)")}:
                    database.execute("ALTER TABLE history ADD COLUMN snapshot TEXT")
                if database.execute("PRAGMA user_version").fetchone()[0] == 0:
                    if self.path.name == DEFAULT_DATABASE.name:
                        try:
                            import_account_files(database, self.path.parent)
                        except (ValueError, sqlite3.IntegrityError, OverflowError) as error:
                            raise RequestError(503, "Не удалось перенести аккаунты. Проверьте CSV в папке data.") from error
                    database.execute("PRAGMA user_version = 1")
        self.initialized = True

    def request(self, path, *, data=None, token=None):
        self.initialize()
        with closing(open_database(self.path)) as database, database:
            # Keep credential checks and the corresponding changes in one transaction.
            database.execute("BEGIN" if path == "/history" and data is None else "BEGIN IMMEDIATE")
            return self.route(database, path, data, token)

    def route(self, database, path, data, token):
        if data is not None and not isinstance(data, dict):
            raise RequestError(400, "Ожидаются данные в виде объекта.")
        if data is not None and path == "/register":
            return 201, self.register(database, data)
        if data is not None and path == "/login":
            return 200, self.login(database, data)
        if data is not None and path in ("/change", "/recover", "/code", "/delete"):
            return 200, self.manage_account(database, path, data, token)
        if data is not None and path == "/logout":
            database.execute("DELETE FROM sessions WHERE token_hash = ?", (self.read_token(token),))
            return 200, {}
        if path == "/history/delete":
            user_id = self.authenticate(database, token)
            entry_id = (data or {}).get("entry_id")
            if type(entry_id) is not int or not -(2**63) <= entry_id < 2**63:
                raise RequestError(400, "Неизвестная запись истории.")
            result = database.execute("DELETE FROM history WHERE user_id = ? AND id = ?", (user_id, entry_id))
            if not result.rowcount:
                raise RequestError(404, "Запись не найдена в истории текущего аккаунта.")
            return 200, {}
        if path == "/history":
            user_id = self.authenticate(database, token)
            if data is not None:
                self.save_history(database, user_id, data)
                return 201, {}
            rows = database.execute(
                "SELECT id, created_at, product, action, details, snapshot FROM history "
                "WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                (user_id, HISTORY_LIMIT),
            )
            entries = []
            for row in rows:
                try:
                    snapshot = json.loads(row["snapshot"]) if row["snapshot"] else None
                except (ValueError, TypeError):
                    snapshot = None
                entries.append({**row, "snapshot": snapshot})
            return 200, {"entries": entries}
        raise RequestError(404, "Действие личного кабинета недоступно.")

    def register(self, database, data):
        email, password = read_credentials(data, registering=True)
        salt = secrets.token_bytes(16)
        result = database.execute(
            "INSERT INTO users (email, salt, password_hash) VALUES (?, ?, ?) ON CONFLICT(email) DO NOTHING",
            (email, salt, password_hash(password, salt)),
        )
        if not result.rowcount:
            raise RequestError(409, "Эта почта уже зарегистрирована. Войдите в аккаунт.")
        return create_session(database, result.lastrowid, email)

    def login(self, database, data):
        email, password = read_credentials(data, registering=False)
        user = database.execute(
            "SELECT id, salt, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        salt = user["salt"] if user else bytes(16)
        actual_hash = password_hash(password, salt)
        if user is None or not secrets.compare_digest(actual_hash, user["password_hash"]):
            raise RequestError(401, "Неверная почта или пароль.")
        return create_session(database, user["id"], email)

    def manage_account(self, database, path, data, token):
        email, password = read_credentials(data, registering=path in ("/change", "/recover"))
        user = database.execute(
            "SELECT id, salt, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
        if path == "/recover":
            code = data.get("code")
            stored = database.execute(
                "SELECT code_hash FROM recovery WHERE user_id = ?", (user["id"],)
            ).fetchone() if user else None
            if not stored or not isinstance(code, str) or not secrets.compare_digest(
                sha256(code.strip().encode()).digest(), stored["code_hash"]
            ):
                raise RequestError(403, "Неверная почта или код восстановления.")
        else:
            if not user or self.authenticate(database, token) != user["id"]:
                raise RequestError(401, "Сеанс завершён. Войдите снова.")
            current = data.get("current") if path == "/change" else password
            if not isinstance(current, str) or not secrets.compare_digest(
                password_hash(current, user["salt"]), user["password_hash"]
            ):
                raise RequestError(403, "Неверный текущий пароль.")
            if path == "/change" and current == password:
                raise RequestError(400, "Новый пароль должен отличаться от текущего.")

        user_id = user["id"]
        if path == "/code":
            code = secrets.token_hex(16)
            database.execute(
                "INSERT INTO recovery (user_id, code_hash) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET code_hash = excluded.code_hash",
                (user_id, sha256(code.encode()).digest()),
            )
            return {"code": code}

        database.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        database.execute("DELETE FROM recovery WHERE user_id = ?", (user_id,))
        if path == "/delete":
            database.execute("DELETE FROM history WHERE user_id = ?", (user_id,))
            database.execute("DELETE FROM users WHERE id = ?", (user_id,))
        else:
            salt = secrets.token_bytes(16)
            database.execute(
                "UPDATE users SET salt = ?, password_hash = ? WHERE id = ?",
                (salt, password_hash(password, salt), user_id),
            )
        return {}

    @staticmethod
    def read_token(token):
        if not isinstance(token, str) or len(token) != 43 or not token.isascii():
            raise RequestError(401, "Войдите в аккаунт.")
        return sha256(token.encode("ascii")).digest()

    def authenticate(self, database, token):
        session = database.execute(
            "SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
            (self.read_token(token), int(time())),
        ).fetchone()
        if session is None:
            raise RequestError(401, "Сеанс завершён. Войдите снова.")
        return session["user_id"]

    def save_history(self, database, user_id, data):
        product = data.get("product")
        action = data.get("action")
        details = data.get("details", "")
        snapshot = data.get("snapshot")
        if not isinstance(product, str) or not product.strip():
            raise RequestError(400, "Проверьте название товара в записи истории.")
        if not isinstance(action, str) or not 1 <= len(action.strip()) <= 64:
            raise RequestError(400, "Проверьте действие в записи истории.")
        if not isinstance(details, str):
            raise RequestError(400, "Проверьте описание результата.")
        if snapshot is not None and (
                not isinstance(snapshot, dict) or any(type(value) not in (str, int) for value in snapshot.values())):
            raise RequestError(400, "Проверьте параметры сохранённого расчёта.")
        parameters = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) if snapshot is not None else None
        created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        database.execute(
            "INSERT INTO history (user_id, created_at, product, action, details, snapshot) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, created_at, product.strip(), action.strip(), details, parameters),
        )

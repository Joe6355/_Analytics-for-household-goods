"""One-time import of the previous internal CSV files into SQLite."""

import csv
import io
import json
from time import time


HEADERS = {
    "accounts": ["id", "email", "salt", "password_hash"],
    "recovery": ["owner", "code_hash"],
    "sessions": ["token_hash", "owner", "expires_at"],
    "history": ["id", "owner", "created_at", "product", "action", "details",
                "snapshot_present", "parameters"],
    "history_deleted": ["owner", "entry_id"],
}


def read_rows(directory, name):
    path = directory / (name + ".csv")
    if not path.exists():
        return
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=";", strict=True)
        try:
            # A user-exported history file is independent of the internal store.
            if name == "history" and reader.fieldnames in (
                ["Дата", "Товар", "Действие"], ["Дата", "Товар", "Действие", "Подробности"]
            ):
                return
            if reader.fieldnames != HEADERS[name]:
                raise ValueError(f"Неверные заголовки {path.name}")
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"Повреждён файл {path.name}, строка {reader.line_num}")
                yield row
        except csv.Error as error:
            raise ValueError(f"Ошибка чтения {path.name}") from error


def decode_snapshot(row):
    if row["snapshot_present"] == "0":
        return None
    if row["snapshot_present"] != "1":
        raise ValueError("Неверный формат параметров расчёта")
    snapshot = {}
    stream = io.StringIO(row["parameters"], newline="")
    try:
        for key, kind, value in csv.reader(stream, delimiter="\t", strict=True):
            if kind not in ("int", "str"):
                raise ValueError("Неизвестный тип параметра расчёта")
            snapshot[key] = int(value) if kind == "int" else value
    except csv.Error as error:
        raise ValueError("Ошибка чтения параметров расчёта") from error
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))


def import_account_files(database, directory):
    # The caller commits the data and the schema version together. An old SQLite
    # ID alone is insufficient to identify an owner after a database restore.
    owners = {
        f"legacy:{row['id']}:{row['salt'].hex()}": row["id"]
        for row in database.execute("SELECT id, salt FROM users")
    }
    for row in read_rows(directory, "accounts"):
        key = row["id"]
        salt = bytes.fromhex(row["salt"])
        digest = bytes.fromhex(row["password_hash"])
        if not key.startswith("csv:") or key in owners or len(salt) != 16 or len(digest) != 32:
            raise ValueError("Повреждена запись аккаунта")
        result = database.execute(
            "INSERT INTO users (email, salt, password_hash) VALUES (?, ?, ?)",
            (row["email"], salt, digest),
        )
        owners[key] = result.lastrowid

    def owned_rows(name):
        for row in read_rows(directory, name):
            owner = row["owner"]
            if owner in owners:
                yield owners[owner], row
            elif not owner.startswith("legacy:"):
                raise ValueError(f"Не найден владелец записи в {name}.csv")

    for user_id, row in owned_rows("history_deleted"):
        database.execute(
            "DELETE FROM history WHERE user_id = ? AND id = ?",
            (user_id, int(row["entry_id"])),
        )

    for user_id, row in owned_rows("history"):
        database.execute(
            "INSERT INTO history (user_id, created_at, product, action, details, snapshot) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, row["created_at"], row["product"], row["action"], row["details"], decode_snapshot(row)),
        )

    for user_id, row in owned_rows("recovery"):
        database.execute(
            "INSERT INTO recovery (user_id, code_hash) VALUES (?, ?)",
            (user_id, bytes.fromhex(row["code_hash"])),
        )

    now = int(time())
    for user_id, row in owned_rows("sessions"):
        expires_at = int(row["expires_at"])
        if expires_at > now:
            database.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                (bytes.fromhex(row["token_hash"]), user_id, expires_at),
            )

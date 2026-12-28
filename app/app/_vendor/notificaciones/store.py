"""Almacén SQLite del módulo `nucleo`."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


USER_VERSION = 1
CIPHER_PREFIX = "enc:"
CLEANUP_KEY = "cifrado_limpieza"
_CIPHER_ERROR = (
    "La configuración de notificaciones está cifrada y falta la clave "
    "para descifrarla."
)


@dataclass(frozen=True)
class Notice:
    id: int
    created_at: datetime
    level: str
    kind: str
    title: str
    body: str
    url: str | None
    data: dict
    html: str | None


@dataclass(frozen=True)
class EmailContent:
    subject: str
    text: str
    html: str


@dataclass(frozen=True)
class Delivery:
    id: int
    notice_id: int
    channel: str
    rhythm: str
    due_at: datetime
    first_due_at: datetime
    state: str
    attempts: int
    notice: Notice
    expires_at: datetime | None


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_iso(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class Store:
    """Acceso a la base SQLite. Todo el SQL del módulo vive aquí."""

    def __init__(self, path: str | Path, cipher: Any = None):
        self.path = str(path)
        self._memory = self.path == ":memory:"
        self._cipher = cipher
        self._lock = threading.RLock()
        if not self._memory:
            base = Path(self.path)
            for suffix in ("", "-wal", "-shm"):
                target = str(base) + suffix
                fd = os.open(target, os.O_RDWR | os.O_CREAT, 0o600)
                os.close(fd)
                os.chmod(target, 0o600)
        self._conn = sqlite3.connect(
            self.path,
            timeout=15.0,
            isolation_level=None,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 15000")
        self._conn.execute("PRAGMA foreign_keys = ON")
        # Lo que se sobrescribe al cifrar o borrar se pone a cero en la página;
        # si no, el JSON en claro seguiría en los huecos libres del fichero.
        self._conn.execute("PRAGMA secure_delete = ON")
        if not self._memory:
            self._conn.execute("PRAGMA journal_mode = WAL")
        try:
            self._init_schema()
            self._prepare_config()
        except BaseException:
            self._conn.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self):
        """Agrupa varias escrituras: o se guardan todas o ninguna. Se puede anidar."""
        with self._lock:
            if self._conn.in_transaction:
                yield
                return
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._conn.execute("COMMIT")
            except BaseException:
                # Un COMMIT fallido puede dejarla abierta y se tragaría lo siguiente.
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    def _init_schema(self) -> None:
        with self._lock:
            version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
            if version > USER_VERSION:
                raise RuntimeError(
                    "La base de datos de notificaciones fue creada por una versión "
                    "más nueva que este programa. Actualiza el programa."
                )
            with self.transaction():
                # Tabla interna para la marca de limpieza del cifrado; se crea
                # también en bases existentes sin subir user_version.
                self._conn.execute(
                    "CREATE TABLE IF NOT EXISTS meta("
                    " key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                )
                if version != USER_VERSION:
                    self._conn.execute(
                        "CREATE TABLE IF NOT EXISTS config("
                        " key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                    )
                    self._conn.execute(
                        "CREATE TABLE IF NOT EXISTS notices("
                        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                        " created_at TEXT NOT NULL,"
                        " level TEXT NOT NULL,"
                        " kind TEXT NOT NULL,"
                        " title TEXT NOT NULL,"
                        " body TEXT NOT NULL,"
                        " url TEXT,"
                        " data TEXT NOT NULL,"
                        " html TEXT,"
                        " in_app INTEGER NOT NULL DEFAULT 0,"
                        " dedupe_key TEXT,"
                        " expires_at TEXT)"
                    )
                    self._conn.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS notices_dedupe"
                        " ON notices(dedupe_key) WHERE dedupe_key IS NOT NULL"
                    )
                    self._conn.execute(
                        "CREATE INDEX IF NOT EXISTS notices_created"
                        " ON notices(created_at)"
                    )
                    self._conn.execute(
                        "CREATE TABLE IF NOT EXISTS deliveries("
                        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                        " notice_id INTEGER NOT NULL REFERENCES notices(id) ON DELETE CASCADE,"
                        " channel TEXT NOT NULL,"
                        " rhythm TEXT NOT NULL,"
                        " due_at TEXT NOT NULL,"
                        # Primer vencimiento: los reintentos mueven due_at, este no.
                        " first_due_at TEXT NOT NULL,"
                        " state TEXT NOT NULL DEFAULT 'pending',"
                        " attempts INTEGER NOT NULL DEFAULT 0,"
                        " UNIQUE(notice_id, channel))"
                    )
                    self._conn.execute(
                        "CREATE INDEX IF NOT EXISTS deliveries_pending"
                        " ON deliveries(state, channel, due_at)"
                    )
                    self._conn.execute(
                        "CREATE TABLE IF NOT EXISTS incidents("
                        " key TEXT PRIMARY KEY, opened_at TEXT NOT NULL)"
                    )
                    self._conn.execute(f"PRAGMA user_version = {USER_VERSION}")

    # --- Cifrado de la configuración ---

    def _cleanup_pending(self) -> bool:
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = ?", (CLEANUP_KEY,)
        ).fetchone()
        return row is not None and row["value"] == "pendiente"

    def _cleanup_config_secrets(self) -> None:
        # Fuera de transacción: VACUUM y checkpoint no admiten una abierta.
        # Si no se puede (disco lleno, base ocupada), lo guardado ya está cifrado:
        # se sigue, y la marca hace que se repita en la próxima apertura.
        try:
            self._conn.execute("VACUUM")
            busy = not self._memory and self._conn.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()[0]
        except sqlite3.OperationalError as exc:
            logging.getLogger(__name__).warning(
                "Limpieza de la configuración antigua pendiente: %s", exc
            )
            return
        if busy:
            return
        with self.transaction():
            self._conn.execute("DELETE FROM meta WHERE key = ?", (CLEANUP_KEY,))

    def _migrate_config(self) -> None:
        rows = self._conn.execute("SELECT key, value FROM config").fetchall()
        clear = [
            (row["key"], row["value"])
            for row in rows
            if not str(row["value"]).startswith(CIPHER_PREFIX)
        ]
        if self._cipher is not None and clear:
            with self.transaction():
                self._conn.execute(
                    "INSERT INTO meta(key, value) VALUES(?, 'pendiente')"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (CLEANUP_KEY,),
                )
                for key, value in clear:
                    context = f"config:{key}"
                    encrypted = CIPHER_PREFIX + self._cipher.encrypt(value, context)
                    if self._cipher.decrypt(
                        encrypted[len(CIPHER_PREFIX):], context
                    ) != value:
                        raise RuntimeError(
                            "No se pudo comprobar un valor cifrado al migrar "
                            "la configuración."
                        )
                    self._conn.execute(
                        "UPDATE config SET value = ? WHERE key = ?",
                        (encrypted, key),
                    )
        if self._cleanup_pending():
            self._cleanup_config_secrets()

    def _verify_config(self) -> None:
        rows = self._conn.execute("SELECT key, value FROM config").fetchall()
        if self._cipher is None:
            if any(str(row["value"]).startswith(CIPHER_PREFIX) for row in rows):
                raise RuntimeError(_CIPHER_ERROR)
            return
        for row in rows:
            value = str(row["value"])
            if not value.startswith(CIPHER_PREFIX):
                continue
            self._cipher.decrypt(
                value[len(CIPHER_PREFIX):], f"config:{row['key']}"
            )

    def _prepare_config(self) -> None:
        self._migrate_config()
        self._verify_config()

    # --- Configuración ---

    def config_exists(self, key: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM config WHERE key = ?", (key,)
            ).fetchone()
            return row is not None

    def get_config(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM config WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return default
            raw = str(row["value"])
            if raw.startswith(CIPHER_PREFIX):
                if self._cipher is None:
                    raise RuntimeError(_CIPHER_ERROR)
                raw = self._cipher.decrypt(
                    raw[len(CIPHER_PREFIX):], f"config:{key}"
                )
            return json.loads(raw)

    def _stored_config(self, key: str, value: Any) -> str:
        text = json.dumps(value, ensure_ascii=False)
        if self._cipher is None:
            return text
        return CIPHER_PREFIX + self._cipher.encrypt(text, f"config:{key}")

    def set_config(self, key: str, value: Any) -> None:
        with self._lock:
            with self.transaction():
                self._conn.execute(
                    "INSERT INTO config(key, value) VALUES(?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, self._stored_config(key, value)),
                )

    def set_configs(self, values: dict[str, Any]) -> None:
        with self._lock:
            with self.transaction():
                for key, value in values.items():
                    self._conn.execute(
                        "INSERT INTO config(key, value) VALUES(?, ?)"
                        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, self._stored_config(key, value)),
                    )

    # --- Avisos y entregas ---

    def _row_to_notice(self, row: sqlite3.Row) -> Notice:
        return Notice(
            id=int(row["id"]),
            created_at=_parse_iso(row["created_at"]),
            level=row["level"],
            kind=row["kind"],
            title=row["title"],
            body=row["body"],
            url=row["url"],
            data=json.loads(row["data"]),
            html=row["html"],
        )

    def add_notice(
        self,
        *,
        created_at: datetime,
        level: str,
        kind: str,
        title: str,
        body: str,
        url: str | None,
        data: dict,
        html: str | None,
        in_app: bool,
        dedupe_key: str | None,
        expires_at: datetime | None,
        deliveries: list[tuple[str, str, datetime]],
    ) -> int | None:
        with self._lock:
            try:
                with self.transaction():
                    cursor = self._conn.execute(
                        "INSERT INTO notices("
                        " created_at, level, kind, title, body, url, data, html,"
                        " in_app, dedupe_key, expires_at)"
                        " VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            _iso(created_at),
                            level,
                            kind,
                            title,
                            body,
                            url,
                            json.dumps(data, ensure_ascii=False),
                            html,
                            1 if in_app else 0,
                            dedupe_key,
                            _iso(expires_at) if expires_at is not None else None,
                        ),
                    )
                    notice_id = int(cursor.lastrowid)
                    for channel, rhythm, due_at in deliveries:
                        self._conn.execute(
                            "INSERT INTO deliveries("
                            " notice_id, channel, rhythm, due_at, first_due_at)"
                            " VALUES(?, ?, ?, ?, ?)",
                            (notice_id, channel, rhythm, _iso(due_at), _iso(due_at)),
                        )
                    return notice_id
            except sqlite3.IntegrityError:
                return None

    def find_notice_by_dedupe(self, dedupe_key: str) -> int | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM notices WHERE dedupe_key = ?", (dedupe_key,)
            ).fetchone()
            return int(row["id"]) if row is not None else None

    def _row_to_delivery(self, row: sqlite3.Row) -> Delivery:
        notice = Notice(
            id=int(row["id"]),
            created_at=_parse_iso(row["created_at"]),
            level=row["level"],
            kind=row["kind"],
            title=row["title"],
            body=row["body"],
            url=row["url"],
            data=json.loads(row["data"]),
            html=row["html"],
        )
        return Delivery(
            id=int(row["delivery_id"]),
            notice_id=notice.id,
            channel=row["channel"],
            rhythm=row["rhythm"],
            due_at=_parse_iso(row["due_at"]),
            first_due_at=_parse_iso(row["first_due_at"]),
            state=row["state"],
            attempts=int(row["attempts"]),
            notice=notice,
            expires_at=_parse_iso(row["expires_at"]),
        )

    def list_pending_deliveries(self, channel: str | None = None) -> list[Delivery]:
        with self._lock:
            sql = (
                "SELECT d.id AS delivery_id, d.channel, d.rhythm, d.due_at, d.first_due_at,"
                " d.state, d.attempts,"
                " n.id, n.created_at, n.level, n.kind, n.title, n.body,"
                " n.url, n.data, n.html, n.expires_at"
                " FROM deliveries d JOIN notices n ON n.id = d.notice_id"
                " WHERE d.state = 'pending'"
            )
            params: list[Any] = []
            if channel is not None:
                sql += " AND d.channel = ?"
                params.append(channel)
            sql += " ORDER BY d.id"
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_delivery(row) for row in rows]

    def pending_for_channel_level(self, channel: str, level: str) -> list[Delivery]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT d.id AS delivery_id, d.channel, d.rhythm, d.due_at, d.first_due_at,"
                " d.state, d.attempts,"
                " n.id, n.created_at, n.level, n.kind, n.title, n.body,"
                " n.url, n.data, n.html, n.expires_at"
                " FROM deliveries d JOIN notices n ON n.id = d.notice_id"
                " WHERE d.state = 'pending' AND d.channel = ? AND n.level = ?"
                " ORDER BY d.id",
                (channel, level),
            ).fetchall()
            return [self._row_to_delivery(row) for row in rows]

    def earliest_pending_due(
        self, channel: str, rhythm: str, levels: tuple[str, ...]
    ) -> datetime | None:
        with self._lock:
            placeholders = ",".join("?" for _ in levels)
            row = self._conn.execute(
                "SELECT MIN(d.due_at) AS due FROM deliveries d"
                " JOIN notices n ON n.id = d.notice_id"
                " WHERE d.state = 'pending' AND d.channel = ?"
                f" AND d.rhythm = ? AND n.level IN ({placeholders})",
                (channel, rhythm, *levels),
            ).fetchone()
            if row is None or row["due"] is None:
                return None
            return _parse_iso(row["due"])

    def reschedule_delivery(
        self, delivery_id: int, due_at: datetime, rhythm: str | None = None
    ) -> None:
        """Nuevo plazo por decisión del usuario: también reinicia `first_due_at`."""
        with self.transaction():
            self._conn.execute(
                "UPDATE deliveries SET due_at = ?, first_due_at = ?,"
                " rhythm = COALESCE(?, rhythm) WHERE id = ? AND state = 'pending'",
                (_iso(due_at), _iso(due_at), rhythm, delivery_id),
            )

    def update_delivery(
        self,
        delivery_id: int,
        *,
        state: str | None = None,
        due_at: datetime | None = None,
        attempts: int | None = None,
    ) -> bool:
        sets: list[str] = []
        params: list[Any] = []
        if state is not None:
            sets.append("state = ?")
            params.append(state)
        if due_at is not None:
            sets.append("due_at = ?")
            params.append(_iso(due_at))
        if attempts is not None:
            sets.append("attempts = ?")
            params.append(attempts)
        if not sets:
            return False
        params.append(delivery_id)
        with self._lock:
            with self.transaction():
                cursor = self._conn.execute(
                    f"UPDATE deliveries SET {', '.join(sets)}"
                    " WHERE id = ? AND state = 'pending'",
                    params,
                )
                return cursor.rowcount > 0

    def drop_channel_deliveries(self, channel: str) -> int:
        with self._lock:
            with self.transaction():
                cursor = self._conn.execute(
                    "UPDATE deliveries SET state = 'dropped'"
                    " WHERE channel = ? AND state = 'pending'",
                    (channel,),
                )
                return cursor.rowcount

    def drop_deliveries(self, delivery_ids: list[int]) -> None:
        if not delivery_ids:
            return
        with self._lock:
            with self.transaction():
                placeholders = ",".join("?" for _ in delivery_ids)
                self._conn.execute(
                    "UPDATE deliveries SET state = 'dropped'"
                    f" WHERE state = 'pending' AND id IN ({placeholders})",
                    delivery_ids,
                )

    def delivery_state(self, notice_id: int, channel: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT state FROM deliveries WHERE notice_id = ? AND channel = ?",
                (notice_id, channel),
            ).fetchone()
            return row["state"] if row is not None else None

    def add_sent_delivery(self, notice_id: int, channel: str, now: datetime) -> None:
        """Anota que el aviso ya ha salido por `channel`, que hizo de reserva."""
        with self.transaction():
            self._conn.execute(
                "INSERT INTO deliveries("
                " notice_id, channel, rhythm, due_at, first_due_at, state)"
                " VALUES(?, ?, 'now', ?, ?, 'sent')"
                " ON CONFLICT(notice_id, channel) DO UPDATE SET state = 'sent'",
                (notice_id, channel, _iso(now), _iso(now)),
            )

    def purge_notices(self, older_than: datetime) -> int:
        with self._lock:
            with self.transaction():
                cursor = self._conn.execute(
                    "DELETE FROM notices WHERE created_at < ?"
                    " AND NOT EXISTS (SELECT 1 FROM deliveries d"
                    " WHERE d.notice_id = notices.id AND d.state = 'pending')",
                    (_iso(older_than),),
                )
                return cursor.rowcount

    # --- Incidencias ---

    def open_incident(self, key: str, opened_at: datetime) -> bool:
        with self._lock:
            with self.transaction():
                cursor = self._conn.execute(
                    "INSERT OR IGNORE INTO incidents(key, opened_at) VALUES(?, ?)",
                    (key, _iso(opened_at)),
                )
                return cursor.rowcount > 0

    def close_incident(self, key: str) -> datetime | None:
        with self._lock:
            with self.transaction():
                row = self._conn.execute(
                    "SELECT opened_at FROM incidents WHERE key = ?", (key,)
                ).fetchone()
                if row is None:
                    return None
                self._conn.execute("DELETE FROM incidents WHERE key = ?", (key,))
                return _parse_iso(row["opened_at"])

    # --- Campana ---

    def list_in_app_since(self, since: datetime, limit: int = 100) -> list[Notice]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, created_at, level, kind, title, body, url, data, html"
                " FROM notices WHERE in_app = 1 AND created_at >= ?"
                " ORDER BY id DESC LIMIT ?",
                (_iso(since), limit),
            ).fetchall()
            return [self._row_to_notice(row) for row in rows]

    def max_notice_id(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(id), 0) AS max_id FROM notices"
            ).fetchone()
            return int(row["max_id"])

    def count_unread_in_app_since(self, since: datetime, read_id: int) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS total FROM notices"
                " WHERE in_app = 1 AND created_at >= ? AND id > ?",
                (_iso(since), read_id),
            ).fetchone()
            return int(row["total"])

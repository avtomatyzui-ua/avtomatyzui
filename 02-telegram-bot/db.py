"""Зберігання записів у SQLite (вбудована в Python база, окремий сервер не потрібен)."""
import sqlite3
from datetime import datetime
from pathlib import Path


class SlotTaken(Exception):
    """Цей час уже хтось забронював."""


class Database:
    def __init__(self, path: str | Path = "bookings.db"):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        # UNIQUE на часі запису: два клієнти не зможуть зайняти один слот
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS bookings (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id   INTEGER NOT NULL,
                name      TEXT    NOT NULL,
                phone     TEXT    NOT NULL,
                service   TEXT    NOT NULL,
                starts_at TEXT    NOT NULL UNIQUE
            )
        """)
        self.conn.commit()

    def busy_times(self, day: str) -> set[str]:
        """Зайняті години дня 'YYYY-MM-DD' → {'10:00', '14:00', ...}."""
        rows = self.conn.execute(
            "SELECT starts_at FROM bookings WHERE starts_at LIKE ?", (day + "%",))
        return {r["starts_at"][11:16] for r in rows}

    def add(self, user_id: int, name: str, phone: str, service: str, starts_at: datetime) -> int:
        try:
            cur = self.conn.execute(
                "INSERT INTO bookings (user_id, name, phone, service, starts_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, name, phone, service, starts_at.isoformat(timespec="minutes")))
        except sqlite3.IntegrityError:
            raise SlotTaken from None
        self.conn.commit()
        return cur.lastrowid

    def on_day(self, day: str) -> list[sqlite3.Row]:
        """Усі записи дня 'YYYY-MM-DD' за часом — розклад для власника."""
        return self.conn.execute(
            "SELECT * FROM bookings WHERE starts_at LIKE ? ORDER BY starts_at", (day + "%",)).fetchall()

    def upcoming(self, user_id: int, now: datetime) -> list[sqlite3.Row]:
        """Майбутні записи клієнта, найближчі першими."""
        return self.conn.execute(
            "SELECT * FROM bookings WHERE user_id = ? AND starts_at > ? ORDER BY starts_at",
            (user_id, now.isoformat(timespec="minutes"))).fetchall()

    def get(self, booking_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()

    def cancel(self, booking_id: int, user_id: int) -> bool:
        """Скасувати можна лише власний запис."""
        cur = self.conn.execute("DELETE FROM bookings WHERE id = ? AND user_id = ?", (booking_id, user_id))
        self.conn.commit()
        return cur.rowcount == 1

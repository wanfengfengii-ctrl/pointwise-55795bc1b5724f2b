import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class QueuedSheet:
    receipt_id: int
    channel: str
    tray: str
    text: str
    edge: str


@dataclass(frozen=True)
class DeviceReceipt:
    receipt_id: int
    channel: str
    status: str = 'accepted'


def init_queue(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_pending (
            receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel TEXT NOT NULL,
            tray TEXT NOT NULL,
            text TEXT NOT NULL,
            edge TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS press_pending_channel ON press_pending (channel, receipt_id)
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_channels (
            channel TEXT PRIMARY KEY,
            watermark INTEGER NOT NULL
        )
    ''')


def _append(db: sqlite3.Connection, channel: str, tray: str, text: str,
            edge: str) -> DeviceReceipt:
    cursor = db.execute('''
        INSERT INTO press_pending (channel, tray, text, edge) VALUES (?, ?, ?, ?)
    ''', (channel, tray, text, edge))
    receipt_id = cursor.lastrowid
    db.execute('''
        INSERT INTO press_channels (channel, watermark) VALUES (?, ?)
        ON CONFLICT (channel) DO UPDATE SET watermark = excluded.watermark
    ''', (channel, receipt_id))
    return DeviceReceipt(receipt_id, channel)


def enqueue_sheet(db: sqlite3.Connection, channel: str, tray: str, text: str,
                  edge: str) -> DeviceReceipt:
    if db.in_transaction:
        return _append(db, channel, tray, text, edge)
    with db:
        db.execute('BEGIN IMMEDIATE')
        return _append(db, channel, tray, text, edge)


def next_submission(db: sqlite3.Connection, channel: str | None = None) -> QueuedSheet | None:
    if channel is None:
        row = db.execute('SELECT * FROM press_pending ORDER BY receipt_id LIMIT 1').fetchone()
    else:
        row = db.execute('''
            SELECT * FROM press_pending WHERE channel = ? ORDER BY receipt_id LIMIT 1
        ''', (channel,)).fetchone()
    return QueuedSheet(**row) if row is not None else None


def remove_pending(db: sqlite3.Connection, receipt_id: int) -> bool:
    cursor = db.execute('DELETE FROM press_pending WHERE receipt_id = ?', (receipt_id,))
    return cursor.rowcount == 1


def channel_watermark(db: sqlite3.Connection, channel: str) -> int:
    row = db.execute('SELECT watermark FROM press_channels WHERE channel = ?',
                     (channel,)).fetchone()
    return row['watermark'] if row is not None else 0


def has_pending_through(db: sqlite3.Connection, channel: str, through: int) -> bool:
    return db.execute('''
        SELECT 1 FROM press_pending WHERE channel = ? AND receipt_id <= ? LIMIT 1
    ''', (channel, through)).fetchone() is not None

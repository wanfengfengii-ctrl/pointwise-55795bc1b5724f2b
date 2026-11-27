import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class FeedState:
    available: int


def init_feed(db: sqlite3.Connection, initial_stock: int = 0) -> None:
    if type(initial_stock) is not int or not 0 <= initial_stock < 2**63:
        raise ValueError('invalid_stock')
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_feed (
            device INTEGER PRIMARY KEY CHECK (device = 1),
            available INTEGER NOT NULL CHECK (available >= 0)
        )
    ''')
    db.execute('INSERT OR IGNORE INTO press_feed (device, available) VALUES (1, ?)',
               (initial_stock,))


def read_feed(db: sqlite3.Connection) -> FeedState:
    row = db.execute('SELECT available FROM press_feed WHERE device = 1').fetchone()
    return FeedState(row['available'])


def add_stock(db: sqlite3.Connection, sheets: int) -> FeedState:
    if type(sheets) is not int or not 0 < sheets < 2**63:
        raise ValueError('invalid_stock')
    with db:
        db.execute('BEGIN IMMEDIATE')
        available = read_feed(db).available + sheets
        if available >= 2**63:
            raise ValueError('invalid_stock')
        db.execute('UPDATE press_feed SET available = ? WHERE device = 1', (available,))
        return FeedState(available)


def take_sheet(db: sqlite3.Connection) -> bool:
    cursor = db.execute('''
        UPDATE press_feed SET available = available - 1 WHERE device = 1 AND available > 0
    ''')
    return cursor.rowcount == 1

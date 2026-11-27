import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class ReleaseRecord:
    release_id: str
    order_id: str
    edition_id: str
    confirmed_sheets: int


def init_history(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS ordinary_releases (
            id INTEGER PRIMARY KEY,
            order_id TEXT NOT NULL UNIQUE REFERENCES ordinary_orders(order_id),
            edition_id TEXT NOT NULL,
            confirmed_sheets INTEGER NOT NULL CHECK (confirmed_sheets > 0)
        )
    ''')


def store_release(db: sqlite3.Connection, order_id: str, edition_id: str,
                  confirmed_sheets: int) -> ReleaseRecord:
    cursor = db.execute('''
        INSERT INTO ordinary_releases (order_id, edition_id, confirmed_sheets) VALUES (?, ?, ?)
    ''', (order_id, edition_id, confirmed_sheets))
    return ReleaseRecord(f'H{cursor.lastrowid}', order_id, edition_id, confirmed_sheets)


def _record(row: sqlite3.Row) -> ReleaseRecord:
    return ReleaseRecord(f"H{row['id']}", row['order_id'], row['edition_id'], row['confirmed_sheets'])


def find_release_for_order(db: sqlite3.Connection, order_id: str) -> ReleaseRecord | None:
    row = db.execute('SELECT * FROM ordinary_releases WHERE order_id = ?', (order_id,)).fetchone()
    return _record(row) if row is not None else None


def read_release(db: sqlite3.Connection, release_id: str) -> ReleaseRecord:
    row = db.execute('''
        SELECT * FROM ordinary_releases WHERE id = substr(?, 2) AND 'H' || id = ?
    ''', (release_id, release_id)).fetchone()
    if row is None:
        raise KeyError('release_not_found')
    return _record(row)

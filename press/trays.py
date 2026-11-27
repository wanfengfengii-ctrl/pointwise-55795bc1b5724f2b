import sqlite3
from dataclasses import dataclass


PUBLIC_TRAY = 'public'
SIDE_TRAY = 'side'


@dataclass(frozen=True)
class RawPaper:
    paper_id: int
    sequence: int
    tray: str
    text: str
    edge: str


def init_trays(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_landings (
            paper_id INTEGER PRIMARY KEY AUTOINCREMENT,
            tray TEXT NOT NULL CHECK (tray IN ('public', 'side')),
            text TEXT NOT NULL,
            edge TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS press_landings_tray ON press_landings (tray, paper_id)
    ''')


def validate_tray(tray: str) -> str:
    if tray not in (PUBLIC_TRAY, SIDE_TRAY):
        raise ValueError('invalid_tray')
    return tray


def record_landing(db: sqlite3.Connection, tray: str, text: str, edge: str) -> RawPaper:
    cursor = db.execute('INSERT INTO press_landings (tray, text, edge) VALUES (?, ?, ?)',
                        (validate_tray(tray), text, edge))
    paper_id = cursor.lastrowid
    return RawPaper(paper_id, paper_id, tray, text, edge)


def read_tray(db: sqlite3.Connection, tray: str) -> tuple[RawPaper, ...]:
    rows = db.execute('''
        SELECT paper_id, paper_id AS sequence, tray, text, edge FROM press_landings
        WHERE tray = ? ORDER BY paper_id
    ''', (validate_tray(tray),))
    return tuple(RawPaper(**row) for row in rows)

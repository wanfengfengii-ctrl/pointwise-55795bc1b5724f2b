import sqlite3
from dataclasses import dataclass

from press.device import emit_check_sheet
from press.trays import PUBLIC_TRAY


@dataclass(frozen=True)
class SelfcheckRecord:
    check_id: int
    text: str
    status: str
    paper_id: int | None
    tray: str = PUBLIC_TRAY


def init_selfchecks(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS press_checks (
            check_id INTEGER PRIMARY KEY,
            text TEXT NOT NULL,
            status TEXT NOT NULL,
            paper_id INTEGER REFERENCES press_landings(paper_id)
        )
    ''')


def run_selfcheck(db: sqlite3.Connection, text: str = '设备自检') -> SelfcheckRecord:
    if not isinstance(text, str):
        raise ValueError('invalid_paper_text')
    with db:
        db.execute('BEGIN IMMEDIATE')
        paper = emit_check_sheet(db, text)
        status = 'printed' if paper else 'out_of_paper'
        paper_id = paper.paper_id if paper else None
        cursor = db.execute('INSERT INTO press_checks (text, status, paper_id) VALUES (?, ?, ?)',
                            (text, status, paper_id))
        return SelfcheckRecord(cursor.lastrowid, text, status, paper_id)


def read_selfcheck(db: sqlite3.Connection, check_id: int) -> SelfcheckRecord:
    row = db.execute('SELECT check_id, text, status, paper_id FROM press_checks WHERE check_id = ?',
                     (check_id,)).fetchone()
    if row is None:
        raise KeyError('selfcheck_not_found')
    return SelfcheckRecord(**row)

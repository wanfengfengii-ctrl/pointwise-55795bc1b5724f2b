import json
import sqlite3
from dataclasses import asdict, dataclass

from editorial.paragraphs import Paragraph, parse_paragraphs


@dataclass(frozen=True)
class ScriptDraft:
    program_id: str
    draft_id: int
    paragraphs: tuple[Paragraph, ...]


def init_scripts(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS scripts (
            program_id TEXT PRIMARY KEY,
            draft_id INTEGER NOT NULL CHECK (draft_id > 0),
            paragraphs TEXT NOT NULL
        )
    ''')


def save_script(db: sqlite3.Connection, program_id: str, items: object) -> ScriptDraft:
    paragraphs = parse_paragraphs(items)
    encoded = json.dumps([asdict(p) for p in paragraphs])
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''
            INSERT INTO scripts (program_id, draft_id, paragraphs) VALUES (?, 1, ?)
            ON CONFLICT (program_id) DO UPDATE SET
                draft_id = scripts.draft_id + 1,
                paragraphs = excluded.paragraphs
        ''', (program_id, encoded))
        return read_current_draft(db, program_id)


def read_current_draft(db: sqlite3.Connection, program_id: str) -> ScriptDraft:
    row = db.execute('SELECT draft_id, paragraphs FROM scripts WHERE program_id = ?',
                     (program_id,)).fetchone()
    if row is None:
        raise KeyError('script_not_found')
    return ScriptDraft(program_id, row['draft_id'],
                       parse_paragraphs(json.loads(row['paragraphs'])))

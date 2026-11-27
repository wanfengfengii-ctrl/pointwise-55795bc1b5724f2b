import json
import sqlite3
from dataclasses import asdict, dataclass

from editorial.paragraphs import Paragraph, parse_paragraphs


@dataclass(frozen=True)
class TextRevision:
    revision_id: str
    program_id: str
    draft_id: int
    paragraphs: tuple[Paragraph, ...]


def init_revisions(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS text_revisions (
            id INTEGER PRIMARY KEY,
            program_id TEXT NOT NULL REFERENCES scripts(program_id),
            draft_id INTEGER NOT NULL,
            paragraphs TEXT NOT NULL
        )
    ''')


def store_revision(db: sqlite3.Connection, program_id: str, draft_id: int,
                   paragraphs: tuple[Paragraph, ...]) -> TextRevision:
    encoded = json.dumps([asdict(p) for p in paragraphs])
    cursor = db.execute('''
        INSERT INTO text_revisions (program_id, draft_id, paragraphs) VALUES (?, ?, ?)
    ''', (program_id, draft_id, encoded))
    return TextRevision(f'R{cursor.lastrowid}', program_id, draft_id, paragraphs)


def read_revision(db: sqlite3.Connection, revision_id: str) -> TextRevision:
    row = db.execute('''
        SELECT program_id, draft_id, paragraphs FROM text_revisions
        WHERE id = substr(?, 2) AND 'R' || id = ?
    ''', (revision_id, revision_id)).fetchone()
    if row is None:
        raise KeyError('revision_not_found')
    return TextRevision(revision_id, row['program_id'], row['draft_id'],
                        parse_paragraphs(json.loads(row['paragraphs'])))

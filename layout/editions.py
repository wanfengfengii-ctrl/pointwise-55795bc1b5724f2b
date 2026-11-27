import json
import sqlite3
from dataclasses import asdict, dataclass

from editorial.revisions import read_revision
from layout.pagination import Page, paginate
from layout.profiles import PaperProfile, calculate_capacity
from layout.sources import SourceSpan
from layout.wrapping import LocatedLine, wrap_paragraphs


@dataclass(frozen=True)
class Edition:
    edition_id: str
    revision_id: str
    program_id: str
    profile: PaperProfile
    pages: tuple[Page, ...]


def init_editions(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            id INTEGER PRIMARY KEY,
            revision_id TEXT NOT NULL,
            program_id TEXT NOT NULL,
            profile TEXT NOT NULL,
            pages TEXT NOT NULL
        )
    ''')


def sign_edition(db: sqlite3.Connection, revision_id: str, profile: PaperProfile) -> Edition:
    revision = read_revision(db, revision_id)
    capacity = calculate_capacity(profile)
    pages = paginate(wrap_paragraphs(revision.paragraphs, capacity), capacity)
    cursor = db.execute('''
        INSERT INTO editions (revision_id, program_id, profile, pages) VALUES (?, ?, ?, ?)
    ''', (revision_id, revision.program_id, json.dumps(asdict(profile)),
          json.dumps([asdict(page) for page in pages])))
    return Edition(f'V{cursor.lastrowid}', revision_id, revision.program_id, profile, pages)


def _restore_page(saved: dict) -> Page:
    lines = tuple(LocatedLine(line['text'], SourceSpan(**line['source']))
                  for line in saved['lines'])
    return Page(saved['number'], lines)


def read_edition(db: sqlite3.Connection, edition_id: str) -> Edition:
    row = db.execute('''
        SELECT revision_id, program_id, profile, pages FROM editions
        WHERE id = substr(?, 2) AND 'V' || id = ?
    ''', (edition_id, edition_id)).fetchone()
    if row is None:
        raise KeyError('edition_not_found')
    return Edition(edition_id, row['revision_id'], row['program_id'],
                   PaperProfile(**json.loads(row['profile'])),
                   tuple(_restore_page(page) for page in json.loads(row['pages'])))

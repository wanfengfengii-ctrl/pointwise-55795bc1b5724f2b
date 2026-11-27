import sqlite3

from editorial.paragraphs import has_body_text
from editorial.revisions import TextRevision, store_revision
from editorial.scripts import read_current_draft


class StaleDraft(Exception):
    pass


def approve_proof(db: sqlite3.Connection, program_id: str, draft_id: int) -> TextRevision:
    if type(draft_id) is not int or draft_id < 1:
        raise ValueError('invalid_draft_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        draft = read_current_draft(db, program_id)
        if draft.draft_id != draft_id:
            raise StaleDraft('stale_draft')
        if not has_body_text(draft.paragraphs):
            raise ValueError('blank_body')
        return store_revision(db, program_id, draft.draft_id, draft.paragraphs)

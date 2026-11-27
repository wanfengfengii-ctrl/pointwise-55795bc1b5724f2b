import sqlite3

from press.feed import take_sheet
from press.queue import DeviceReceipt, enqueue_sheet, next_submission, remove_pending
from press.trays import PUBLIC_TRAY, RawPaper, record_landing, validate_tray


def submit_sheet(db: sqlite3.Connection, channel: str, text: str,
                 tray: str = PUBLIC_TRAY, edge: str = '') -> DeviceReceipt:
    if not isinstance(channel, str) or not channel.strip():
        raise ValueError('invalid_channel')
    if not isinstance(text, str) or not isinstance(edge, str):
        raise ValueError('invalid_paper_text')
    return enqueue_sheet(db, channel, validate_tray(tray), text, edge)


def step_device(db: sqlite3.Connection, channel: str | None = None) -> str:
    with db:
        db.execute('BEGIN IMMEDIATE')
        pending = next_submission(db, channel)
        if pending is None:
            return 'idle'
        if not take_sheet(db):
            return 'out_of_paper'
        record_landing(db, pending.tray, pending.text, pending.edge)
        remove_pending(db, pending.receipt_id)
        return 'printed'


def _land_check(db: sqlite3.Connection, text: str) -> RawPaper | None:
    if not take_sheet(db):
        return None
    return record_landing(db, PUBLIC_TRAY, text, '')


def emit_check_sheet(db: sqlite3.Connection, text: str) -> RawPaper | None:
    if db.in_transaction:
        return _land_check(db, text)
    with db:
        db.execute('BEGIN IMMEDIATE')
        return _land_check(db, text)

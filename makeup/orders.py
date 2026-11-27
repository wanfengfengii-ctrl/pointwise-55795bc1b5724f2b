"""Make-up printing for one frozen edition on a single press.

A make-up order registers every page position of one frozen edition.  The
press accepts individual sheets on the dedicated side tray; the acceptance
receipt, the delivered text and the sheet count are not evidence of which
physical sheet belongs to which page.  Instead every submission carries a
unique tear-off edge token, and only the actual paper found in the side tray
with that token can verify a page.  Pages whose old submission may still
land stay ``uncertain`` until the channel checkpoint proves the old delivery
can no longer print, and only then is a missing page re-issued.
"""
import json
import sqlite3

from layout.editions import read_edition
from press.channels import ChannelCheckpoint, confirm_channel_clear
from press.device import submit_sheet
from press.trays import SIDE_TRAY, read_tray

MAKEUP_CHANNEL = 'makeup'

PENDING = 'pending'
UNCERTAIN = 'uncertain'
VERIFIED = 'verified'


class MakeupConflict(Exception):
    pass


def init_makeup(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS makeup_orders (
            order_id TEXT PRIMARY KEY,
            edition_id TEXT NOT NULL,
            released INTEGER NOT NULL DEFAULT 0
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS makeup_pages (
            order_id TEXT NOT NULL REFERENCES makeup_orders(order_id),
            page_number INTEGER NOT NULL,
            source_ranges TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending', 'uncertain', 'verified')),
            attempt INTEGER,
            paper_id INTEGER,
            PRIMARY KEY (order_id, page_number)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS makeup_attempts (
            order_id TEXT NOT NULL,
            page_number INTEGER NOT NULL,
            attempt INTEGER NOT NULL,
            edge TEXT NOT NULL UNIQUE,
            receipt_id INTEGER NOT NULL,
            channel TEXT NOT NULL,
            PRIMARY KEY (order_id, page_number, attempt)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS makeup_releases (
            order_id TEXT PRIMARY KEY,
            edition_id TEXT NOT NULL,
            pages TEXT NOT NULL
        )
    ''')


def _ranges_json(page) -> str:
    return json.dumps([{'paragraph_id': span.paragraph_id, 'start': span.start, 'end': span.end}
                       for span in page.source_ranges])


def _order_row(db: sqlite3.Connection, order_id: str) -> sqlite3.Row:
    row = db.execute('SELECT order_id, edition_id, released FROM makeup_orders WHERE order_id = ?',
                     (order_id,)).fetchone()
    if row is None:
        raise KeyError('makeup_not_found')
    return row


def _page_rows(db: sqlite3.Connection, order_id: str) -> list[sqlite3.Row]:
    return db.execute('''
        SELECT page_number, source_ranges, status, attempt, paper_id FROM makeup_pages
        WHERE order_id = ? ORDER BY page_number
    ''', (order_id,)).fetchall()


def _page_view(row: sqlite3.Row) -> dict:
    return {
        'page_number': row['page_number'],
        'source_ranges': json.loads(row['source_ranges']),
        'status': row['status'],
        'paper_id': row['paper_id'],
    }


def _view(db: sqlite3.Connection, order_id: str) -> dict:
    order = _order_row(db, order_id)
    return {
        'order_id': order['order_id'],
        'edition_id': order['edition_id'],
        'pages': [_page_view(row) for row in _page_rows(db, order_id)],
    }


def register_makeup(db: sqlite3.Connection, order_id: str, edition_id: str) -> dict:
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT edition_id FROM makeup_orders WHERE order_id = ?',
                         (order_id,)).fetchone()
        if row is not None:
            if row['edition_id'] != edition_id:
                raise MakeupConflict('makeup_conflict')
            return _view(db, order_id)
        edition = read_edition(db, edition_id)
        db.execute('INSERT INTO makeup_orders (order_id, edition_id) VALUES (?, ?)',
                   (order_id, edition_id))
        for page in edition.pages:
            db.execute('''
                INSERT INTO makeup_pages (order_id, page_number, source_ranges, status)
                VALUES (?, ?, ?, ?)
            ''', (order_id, page.number, _ranges_json(page), PENDING))
        return _view(db, order_id)


def _attempt_row(db: sqlite3.Connection, order_id: str, page_number: int,
                 attempt: int) -> sqlite3.Row:
    return db.execute('''
        SELECT edge, receipt_id, channel FROM makeup_attempts
        WHERE order_id = ? AND page_number = ? AND attempt = ?
    ''', (order_id, page_number, attempt)).fetchone()


def _submit_page(db: sqlite3.Connection, order_id: str, page_number: int,
                 print_text: str) -> None:
    row = db.execute('''
        SELECT COALESCE(MAX(attempt), 0) AS last FROM makeup_attempts
        WHERE order_id = ? AND page_number = ?
    ''', (order_id, page_number)).fetchone()
    attempt = row['last'] + 1
    # Reserve the attempt row first so its id seeds a globally unique tear-off
    # edge; two same-text pages can then never share an identifying edge.
    cursor = db.execute('''
        INSERT INTO makeup_attempts (order_id, page_number, attempt, edge, receipt_id, channel)
        VALUES (?, ?, ?, '', 0, ?)
    ''', (order_id, page_number, attempt, MAKEUP_CHANNEL))
    edge = f'makeup-up-{cursor.lastrowid}'
    db.execute('UPDATE makeup_attempts SET edge = ? WHERE rowid = ?', (edge, cursor.lastrowid))
    receipt = submit_sheet(db, MAKEUP_CHANNEL, print_text, SIDE_TRAY, edge)
    db.execute('UPDATE makeup_attempts SET receipt_id = ? WHERE rowid = ?',
               (receipt.receipt_id, cursor.lastrowid))
    db.execute('''
        UPDATE makeup_pages SET status = ?, attempt = ?, paper_id = NULL
        WHERE order_id = ? AND page_number = ?
    ''', (UNCERTAIN, attempt, order_id, page_number))


def _paper_for_edge(db: sqlite3.Connection, order_id: str, edge: str,
                    page_number: int) -> int | None:
    used = db.execute('''
        SELECT paper_id FROM makeup_pages
        WHERE order_id = ? AND status = ? AND page_number <> ? AND paper_id IS NOT NULL
    ''', (order_id, VERIFIED, page_number)).fetchall()
    used_ids = {r['paper_id'] for r in used}
    for paper in read_tray(db, SIDE_TRAY):
        if paper.edge == edge and paper.paper_id not in used_ids:
            return paper.paper_id
    return None


def _advance_page(db: sqlite3.Connection, order_id: str, row: sqlite3.Row) -> str:
    """Resolve one non-verified page; return 'verified', 'blocked' or 'submitted'."""
    page_number = row['page_number']
    if row['status'] == PENDING:
        edition = read_edition(db, _order_row(db, order_id)['edition_id'])
        page = edition.pages[page_number - 1]
        _submit_page(db, order_id, page_number, page.print_text)
        return 'submitted'
    # UNCERTAIN: wait until the old delivery can no longer land.
    attempt = _attempt_row(db, order_id, page_number, row['attempt'])
    checkpoint = ChannelCheckpoint(attempt['channel'], attempt['receipt_id'])
    if not confirm_channel_clear(db, checkpoint):
        return 'blocked'
    paper_id = _paper_for_edge(db, order_id, attempt['edge'], page_number)
    if paper_id is not None:
        db.execute('''
            UPDATE makeup_pages SET status = ?, paper_id = ?
            WHERE order_id = ? AND page_number = ?
        ''', (VERIFIED, paper_id, order_id, page_number))
        return 'verified'
    # Confirmed the old delivery will not land and left no paper: re-issue one sheet.
    edition = read_edition(db, _order_row(db, order_id)['edition_id'])
    page = edition.pages[page_number - 1]
    _submit_page(db, order_id, page_number, page.print_text)
    return 'submitted'


def advance_makeup(db: sqlite3.Connection, order_id: str) -> dict:
    with db:
        db.execute('BEGIN IMMEDIATE')
        order = _order_row(db, order_id)
        if order['released']:
            return _view(db, order_id)
        for row in _page_rows(db, order_id):
            if row['status'] == VERIFIED:
                continue
            outcome = _advance_page(db, order_id, row)
            if outcome in ('blocked', 'submitted'):
                break
        return _view(db, order_id)


def get_makeup(db: sqlite3.Connection, order_id: str) -> dict:
    return _view(db, order_id)


def _page_evidence_ok(db: sqlite3.Connection, order_id: str, row: sqlite3.Row,
                      used: set[int], tray_edges: dict[int, str]) -> bool:
    if row['status'] != VERIFIED or row['paper_id'] is None:
        return False
    if row['paper_id'] in used:
        return False
    attempt = _attempt_row(db, order_id, row['page_number'], row['attempt'])
    if attempt is None:
        return False
    return tray_edges.get(row['paper_id']) == attempt['edge']


def release_makeup(db: sqlite3.Connection, order_id: str) -> tuple[bool, dict]:
    """Return ``(complete, payload)``; when complete the payload is frozen."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        order = _order_row(db, order_id)
        stored = db.execute('SELECT edition_id, pages FROM makeup_releases WHERE order_id = ?',
                            (order_id,)).fetchone()
        if stored is not None:
            return True, {'order_id': order_id, 'edition_id': stored['edition_id'],
                          'pages': json.loads(stored['pages'])}
        tray_edges = {paper.paper_id: paper.edge for paper in read_tray(db, SIDE_TRAY)}
        rows = _page_rows(db, order_id)
        used: set[int] = set()
        missing = []
        pages = []
        for row in rows:
            if not _page_evidence_ok(db, order_id, row, used, tray_edges):
                missing.append(row['page_number'])
                continue
            used.add(row['paper_id'])
            pages.append({
                'page_number': row['page_number'],
                'paper_id': row['paper_id'],
                'source_ranges': json.loads(row['source_ranges']),
            })
        if missing:
            payload = _view(db, order_id)
            payload['missing_pages'] = missing
            return False, payload
        db.execute('INSERT INTO makeup_releases (order_id, edition_id, pages) VALUES (?, ?, ?)',
                   (order_id, order['edition_id'], json.dumps(pages)))
        db.execute('UPDATE makeup_orders SET released = 1 WHERE order_id = ?', (order_id,))
        return True, {'order_id': order_id, 'edition_id': order['edition_id'], 'pages': pages}

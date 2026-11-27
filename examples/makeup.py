"""Same-text make-up delivery, shown against the real press.

Every scenario prepares one frozen two-page edition whose two pages carry
identical text but distinct source ranges.  A make-up order registers all
page positions on the dedicated side tray; only tray paper found via its
tear-off edge verifies a page.  Ordinary self-checks keep printing to the
public tray, and the two-page order only ever re-issues the page that is
actually missing.
"""
import json
import sqlite3
from contextlib import closing
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.ordinary_day import equal
from tests.support import Fixture

TEXT = '开场'
PARAGRAPHS = [{'id': 'p1', 'text': TEXT}, {'id': 'p2', 'text': TEXT}]
PROFILE = {'width': 40, 'height': 20, 'char_width': 20, 'line_height': 20}
ORDER_ID = 'desk-copy'


def request(desk, path, body=None, expected_status=200):
    status, value = desk.request(path, body)
    if status != expected_status:
        raise RuntimeError(f'{path}: HTTP {status}, {value}')
    return value


def attempt_count(database, page_number):
    with closing(sqlite3.connect(database)) as db:
        row = db.execute('SELECT COUNT(*) FROM makeup_attempts WHERE order_id = ? AND page_number = ?',
                         (ORDER_ID, page_number)).fetchone()
        return row[0]


def latest_receipt(database, page_number):
    with closing(sqlite3.connect(database)) as db:
        row = db.execute('''SELECT receipt_id FROM makeup_attempts
                            WHERE order_id = ? AND page_number = ?
                            ORDER BY attempt DESC LIMIT 1''', (ORDER_ID, page_number)).fetchone()
        return row[0]


def frozen_edition(desk):
    draft = request(desk, '/script', {'program_id': 'matinee', 'paragraphs': PARAGRAPHS})
    proof = request(desk, '/proof', {'program_id': 'matinee', 'draft_id': draft['draft_id']})
    edition = request(desk, '/edition', {'revision_id': proof['revision_id'], 'profile': PROFILE})
    equal([page['print_text'] for page in edition['pages']], [TEXT, TEXT])
    equal([page['source_ranges'] for page in edition['pages']],
          [[{'paragraph_id': 'p1', 'start': 0, 'end': 2}],
           [{'paragraph_id': 'p2', 'start': 0, 'end': 2}]])
    return edition


def drive(desk, expected_page):
    """Advance and step until ``expected_page`` is verified; return the state."""
    for _ in range(30):
        state = request(desk, f'/makeup/{ORDER_ID}/advance', {})
        if state['pages'][expected_page - 1]['status'] == 'verified':
            return state
        equal(request(desk, '/press/step', {'channel': 'makeup'})['status'], 'printed')
    raise AssertionError('makeup did not converge')


def delivery(desk, database):
    state = request(desk, f'/makeup/{ORDER_ID}')
    release = request(desk, f'/makeup/{ORDER_ID}/release', {})
    side = request(desk, '/press/trays/side')['papers']
    return state, release, side


def normal_two_page(root):
    database = root / 'normal.sqlite3'
    with closing(Fixture(database, initial_stock=4)) as desk:
        edition = frozen_edition(desk)
        request(desk, '/makeup', {'order_id': ORDER_ID, 'edition_id': edition['edition_id']})
        state = drive(desk, 2)
        equal([page['status'] for page in state['pages']], ['verified', 'verified'])
        equal([page['source_ranges'] for page in state['pages']],
              [page['source_ranges'] for page in edition['pages']])
        state, release, side = delivery(desk, database)
        equal([page['page_number'] for page in release['pages']], [1, 2])
        equal(len({page['paper_id'] for page in release['pages']}), 2)
        equal([paper['text'] for paper in side], [TEXT, TEXT])
        # Reopen the same database and re-pull the frozen first handover.
        desk.close()
        with closing(Fixture(database)) as again:
            equal(request(again, f'/makeup/{ORDER_ID}'), state)
            equal(request(again, f'/makeup/{ORDER_ID}/release', {}), release)
    return {'edition_id': edition['edition_id'], 'release': release,
            'paper_ids': [page['paper_id'] for page in release['pages']],
            'source_ranges': [page['source_ranges'] for page in release['pages']]}


def lost_reply_then_selfcheck(root):
    database = root / 'lost.sqlite3'
    with closing(Fixture(database, initial_stock=4)) as desk:
        edition = frozen_edition(desk)
        request(desk, '/makeup', {'order_id': ORDER_ID, 'edition_id': edition['edition_id']})
        held = desk.hold_response(
            lambda status, data: isinstance(data, dict)
            and data.get('pages') and data['pages'][0].get('status') == 'uncertain')
        equal(request(desk, '/press/step', {'channel': 'makeup'})['status'], 'printed')
        paper_one, = request(desk, '/press/trays/side')['papers']
        equal(paper_one['text'], TEXT)
        held.release.set()
        try:
            held.reply.result(timeout=3)
        except RemoteDisconnected:
            pass
        else:
            raise AssertionError('The advance reply should have been lost')
        check = request(desk, '/selfcheck', {'text': TEXT})
        equal(check['status'], 'printed')
        equal([paper['paper_id'] for paper in request(desk, '/press/trays/public')['papers']],
              [check['paper_id']])
        # Continuing reclaims page 1 from the printed side-tray paper (no reprint)
        # and only submits page 2.
        reclaimed = request(desk, f'/makeup/{ORDER_ID}/advance', {})
        equal(reclaimed['pages'][0]['status'], 'verified')
        equal(reclaimed['pages'][0]['paper_id'], paper_one['paper_id'])
        equal(reclaimed['pages'][1]['status'], 'uncertain')
        equal(attempt_count(database, 1), 1)
        missing = request(desk, f'/makeup/{ORDER_ID}/release', {}, expected_status=409)
        equal(missing['missing_pages'], [2])
        # Only page 2 is still issued and printed; page 1 keeps its first paper.
        state = drive(desk, 2)
        equal([page['status'] for page in state['pages']], ['verified', 'verified'])
        equal(attempt_count(database, 1), 1)
        _, release, side = delivery(desk, database)
        equal(release['pages'][0]['paper_id'], paper_one['paper_id'])
        equal({page['paper_id'] for page in release['pages']} & {check['paper_id']}, set())
        equal(len(side), 2)
    return {'paper_ids': [page['paper_id'] for page in release['pages']],
            'selfcheck_paper_id': check['paper_id'], 'reprinted_pages': [2]}


def old_delivery_pending(root):
    database = root / 'late.sqlite3'
    with closing(Fixture(database, initial_stock=5)) as desk:
        edition = frozen_edition(desk)
        request(desk, '/makeup', {'order_id': ORDER_ID, 'edition_id': edition['edition_id']})
        first = request(desk, f'/makeup/{ORDER_ID}/advance', {})
        equal(first['pages'][0]['status'], 'uncertain')
        receipt = latest_receipt(database, 1)
        equal(request(desk, f'/press/channels/makeup/{receipt}')['clear'], False)
        for _ in range(3):
            equal(request(desk, f'/makeup/{ORDER_ID}/advance', {})['pages'][0]['status'], 'uncertain')
        equal(attempt_count(database, 1), 1)
        check = request(desk, '/selfcheck', {'text': '自检照常'})
        equal(check['status'], 'printed')
        equal(request(desk, '/press/trays/side')['papers'], [])
        # The old delivery lands late and is reclaimed rather than replaced.
        equal(request(desk, '/press/step', {'channel': 'makeup'})['status'], 'printed')
        reclaimed = request(desk, f'/makeup/{ORDER_ID}/advance', {})
        equal(reclaimed['pages'][0]['status'], 'verified')
        equal(attempt_count(database, 1), 1)
        paper, = request(desk, '/press/trays/side')['papers']
        equal(reclaimed['pages'][0]['paper_id'], paper['paper_id'])
    return {'paper_id': paper['paper_id'], 'attempts': 1, 'selfcheck_paper_id': check['paper_id']}


def old_delivery_discarded(root):
    database = root / 'dropped.sqlite3'
    with closing(Fixture(database, initial_stock=5)) as desk:
        edition = frozen_edition(desk)
        request(desk, '/makeup', {'order_id': ORDER_ID, 'edition_id': edition['edition_id']})
        request(desk, f'/makeup/{ORDER_ID}/advance', {})
        receipt = latest_receipt(database, 1)
        equal(request(desk, f'/press/channels/makeup/{receipt}')['clear'], False)
        equal(desk.discard(receipt), True)
        equal(request(desk, '/press/step', {'channel': 'makeup'})['status'], 'idle')
        equal(request(desk, f'/press/channels/makeup/{receipt}')['clear'], True)
        equal(attempt_count(database, 1), 1)
        # Now, and only now, one fresh sheet is issued for the missing page.
        resubmitted = request(desk, f'/makeup/{ORDER_ID}/advance', {})
        equal(resubmitted['pages'][0]['status'], 'uncertain')
        equal(attempt_count(database, 1), 2)
        equal(request(desk, '/press/step', {'channel': 'makeup'})['status'], 'printed')
        verified = request(desk, f'/makeup/{ORDER_ID}/advance', {})
        equal(verified['pages'][0]['status'], 'verified')
        side = request(desk, '/press/trays/side')['papers']
        equal(len(side), 1)
        equal(verified['pages'][0]['paper_id'], side[0]['paper_id'])
    return {'paper_id': verified['pages'][0]['paper_id'], 'attempts': 2, 'sheets_landed': 1}


def run():
    with TemporaryDirectory() as work:
        root = Path(work)
        two_page = normal_two_page(root)
        lost = lost_reply_then_selfcheck(root)
        late = old_delivery_pending(root)
        dropped = old_delivery_discarded(root)
        equal(lost['reprinted_pages'], [2])
        equal(late['attempts'], 1)
        equal(dropped['attempts'], 2)
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'makeup.same_text_delivery',
        'input': {'paragraphs': PARAGRAPHS, 'profile': PROFILE},
        'expected': {'pages': 2, 'distinct_paper_ids': True, 'reprinted_pages': [2]},
        'actual': {'normal': two_page, 'lost_reply': lost, 'late': late, 'dropped': dropped},
        'code_paths': ['makeup/orders.py', 'press/channels.py', 'press/trays.py', 'press/device.py'],
        'oracle': 'Actual side-tray paper with tear-off edge verifies each frozen page; only the '
                  'excluded missing page is re-issued',
    }, ensure_ascii=False, sort_keys=True))
    return {'normal': two_page, 'lost_reply': lost, 'late': late, 'dropped': dropped,
            'release': two_page['release']}


if __name__ == '__main__':
    run()

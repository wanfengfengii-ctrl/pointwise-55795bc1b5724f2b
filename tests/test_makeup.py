import contextlib
import io
import json
from http.client import RemoteDisconnected

from tests.support import ServiceCase

TEXT = '开场'
PROFILE = {'width': 40, 'height': 20, 'char_width': 20, 'line_height': 20}
PARAGRAPHS = [{'id': 'p1', 'text': TEXT}, {'id': 'p2', 'text': TEXT}]


class MakeupTests(ServiceCase):
    def _edition(self):
        revision = self.proof(self.script(PARAGRAPHS))
        return self.call('/edition', {'revision_id': revision['revision_id'], 'profile': PROFILE})

    def _complete(self, order_id='desk-copy'):
        """Advance and step until every page is verified; return the state."""
        for _ in range(20):
            state = self.advance(order_id)
            if all(page['status'] == 'verified' for page in state['pages']):
                return state
            self.assertEqual(self.step('makeup'), 'printed')
        self.fail('makeup did not converge')

    def test_same_text_pages_distinct_paper(self):
        edition = self._edition()
        self.assertEqual([p['print_text'] for p in edition['pages']], [TEXT, TEXT])
        self.assertEqual([p['source_ranges'] for p in edition['pages']], [
            [{'paragraph_id': 'p1', 'start': 0, 'end': 2}],
            [{'paragraph_id': 'p2', 'start': 0, 'end': 2}],
        ])
        self.stock(4)
        registered = self.makeup(edition)
        self.assertEqual([p['status'] for p in registered['pages']], ['pending', 'pending'])
        self.assertEqual([p['source_ranges'] for p in registered['pages']],
                         [p['source_ranges'] for p in edition['pages']])
        state = self._complete()
        self.assertEqual([p['status'] for p in state['pages']], ['verified', 'verified'])
        first, second = state['pages']
        self.assertIsNotNone(first['paper_id'])
        self.assertIsNotNone(second['paper_id'])
        self.assertNotEqual(first['paper_id'], second['paper_id'])
        self.assertEqual([p['source_ranges'] for p in state['pages']],
                         [p['source_ranges'] for p in edition['pages']])
        release = self.call('/makeup/desk-copy/release', {})
        self.assertEqual(release['order_id'], 'desk-copy')
        self.assertEqual(release['edition_id'], edition['edition_id'])
        self.assertEqual([(p['page_number'], p['paper_id']) for p in release['pages']],
                         [(1, first['paper_id']), (2, second['paper_id'])])
        self.assertEqual([p['source_ranges'] for p in release['pages']],
                         [p['source_ranges'] for p in edition['pages']])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'makeup.same_text_two_pages',
            'input': {'paragraphs': PARAGRAPHS, 'edition_pages': len(edition['pages'])},
            'expected': {'paper_ids_distinct': True, 'page_order': [1, 2]},
            'actual': {'paper_ids': [first['paper_id'], second['paper_id']],
                       'page_order': [p['page_number'] for p in release['pages']]},
            'code_paths': ['makeup/orders.py', 'press/trays.py', 'layout/sources.py'],
            'oracle': 'Two identical texts stay distinct by tray paper id and frozen source range',
        }, ensure_ascii=False))

    def test_release_reload_and_query_no_side_effect(self):
        edition = self._edition()
        self.stock(4)
        self.makeup(edition)
        state = self._complete()
        release = self.call('/makeup/desk-copy/release', {})
        papers_before = self.tray('side')
        attempts_before = [self.attempt_count(1), self.attempt_count(2)]
        # Query does not change records, submit, or advance the device.
        self.assertEqual(self.makeup_state(), state)
        self.assertEqual(self.tray('side'), papers_before)
        self.assertEqual([self.attempt_count(1), self.attempt_count(2)], attempts_before)
        self.assertEqual(self.step(), 'idle')
        self.restart()
        self.assertEqual(self.makeup_state(), state)
        self.assertEqual(self.call('/makeup/desk-copy/release', {}), release)

    def test_register_conflict_and_unknown(self):
        edition = self._edition()
        self.makeup(edition)
        other_revision = self.proof(self.script([{'id': 'p1', 'text': TEXT}]))
        other = self.call('/edition', {'revision_id': other_revision['revision_id'], 'profile': PROFILE})
        self.assertEqual(self.call('/makeup', {'order_id': 'desk-copy', 'edition_id': other['edition_id']}, 409),
                         {'error': 'makeup_conflict'})
        self.assertEqual(self.call('/makeup', {'order_id': 'desk-copy', 'edition_id': edition['edition_id']}),
                         self.makeup_state())
        self.assertEqual(self.call('/makeup', {'order_id': 'x', 'edition_id': 'V999'}, 404),
                         {'error': 'edition_not_found'})
        self.assertEqual(self.call('/makeup/missing', status=404), {'error': 'makeup_not_found'})
        self.assertEqual(self.call('/makeup/missing/advance', {}, 404), {'error': 'makeup_not_found'})
        self.assertEqual(self.call('/makeup/missing/release', {}, 404), {'error': 'makeup_not_found'})

    def test_first_print_reply_lost_then_selfcheck(self):
        edition = self._edition()
        self.stock(3)
        self.makeup(edition)
        # Advance submits page 1; hold the reply after the server committed.
        held = self.press.hold_response(
            lambda status, data: isinstance(data, dict)
            and data.get('pages') and data['pages'][0].get('status') == 'uncertain')
        self.assertFalse(held.reply.done())
        # The actual device prints page 1 through another connection.
        self.assertEqual(self.step('makeup'), 'printed')
        paper_one, = self.tray('side')
        self.assertEqual(paper_one['text'], TEXT)
        # Drop the original connection: the advance reply is lost.
        held.release.set()
        with self.assertRaises(RemoteDisconnected):
            held.reply.result(timeout=3)
        self.assertEqual(self.makeup_state()['pages'][0]['status'], 'uncertain')
        # An identical self-check paper goes to the public tray, not to this page.
        check = self.call('/selfcheck', {'text': TEXT})
        self.assertEqual(check['status'], 'printed')
        self.assertEqual([p['paper_id'] for p in self.tray('public')], [check['paper_id']])
        self.assertNotEqual(paper_one['paper_id'], check['paper_id'])
        # Continuing verifies page 1 (no reprint) and submits page 2.
        after = self.advance()
        self.assertEqual([p['status'] for p in after['pages']], ['verified', 'uncertain'])
        self.assertEqual(after['pages'][0]['paper_id'], paper_one['paper_id'])
        self.assertEqual(self.attempt_count(1), 1)
        self.assertEqual(self.call('/makeup/desk-copy/release', {}, 409)['missing_pages'], [2])
        # Only page 2 still needs one printed sheet.
        self.assertEqual(self.step('makeup'), 'printed')
        final = self.advance()
        self.assertEqual([p['status'] for p in final['pages']], ['verified', 'verified'])
        release = self.call('/makeup/desk-copy/release', {})
        self.assertEqual([p['page_number'] for p in release['pages']], [1, 2])
        self.assertEqual(release['pages'][0]['paper_id'], paper_one['paper_id'])
        self.assertNotEqual(release['pages'][0]['paper_id'], check['paper_id'])
        self.assertNotEqual(release['pages'][1]['paper_id'], check['paper_id'])

    def test_old_delivery_pending_no_new_submission(self):
        edition = self._edition()
        self.stock(5)
        self.makeup(edition)
        # First advance submits page 1. Do not step: its old delivery is pending.
        first = self.advance()
        self.assertEqual(first['pages'][0]['status'], 'uncertain')
        receipt = self.latest_receipt(1)
        self.assertEqual(self.call(f'/press/channels/makeup/{receipt}')['clear'], False)
        # Advancing again cannot exclude the old delivery: no new page-1 submission.
        for _ in range(3):
            repeated = self.advance()
            self.assertEqual(repeated['pages'][0]['status'], 'uncertain')
        self.assertEqual(self.attempt_count(1), 1)
        # Ordinary self-check still prints into the public tray.
        check = self.call('/selfcheck', {'text': '自检照常'})
        self.assertEqual(check['status'], 'printed')
        self.assertEqual([p['paper_id'] for p in self.tray('public')], [check['paper_id']])
        self.assertEqual(self.tray('side'), [])
        self.assertEqual(self.attempt_count(1), 1)
        # The old delivery lands late: the page is reclaimed, not re-issued.
        self.assertEqual(self.step('makeup'), 'printed')
        reclaimed = self.advance()
        self.assertEqual(reclaimed['pages'][0]['status'], 'verified')
        self.assertEqual(self.attempt_count(1), 1)
        paper, = self.tray('side')
        self.assertEqual(reclaimed['pages'][0]['paper_id'], paper['paper_id'])

    def test_old_delivery_discarded_reissue_one(self):
        edition = self._edition()
        self.stock(5)
        self.makeup(edition)
        first = self.advance()
        self.assertEqual(first['pages'][0]['status'], 'uncertain')
        receipt = self.latest_receipt(1)
        self.assertEqual(self.call(f'/press/channels/makeup/{receipt}')['clear'], False)
        # Discard the old delivery before it lands.
        self.assertTrue(self.press.discard(receipt))
        self.assertFalse(self.press.discard(receipt))
        self.assertEqual(self.step('makeup'), 'idle')
        self.assertTrue(self.call(f'/press/channels/makeup/{receipt}')['clear'])
        # Only now may a fresh sheet be issued for the missing page.
        resubmitted = self.advance()
        self.assertEqual(resubmitted['pages'][0]['status'], 'uncertain')
        self.assertEqual(self.attempt_count(1), 2)
        self.assertEqual(self.step('makeup'), 'printed')
        verified = self.advance()
        self.assertEqual(verified['pages'][0]['status'], 'verified')
        # Exactly the one replacement sheet landed for page 1.
        side = self.tray('side')
        self.assertEqual(len(side), 1)
        self.assertEqual(side[0]['text'], TEXT)
        self.assertEqual(verified['pages'][0]['paper_id'], side[0]['paper_id'])

    def test_missing_pages_and_short_release(self):
        edition = self._edition()
        self.stock(5)
        self.makeup(edition)
        state = self.advance()
        self.assertEqual(state['pages'][0]['status'], 'uncertain')
        # Page 2 not submitted yet, page 1 uncertain: both are missing in order.
        self.assertEqual(self.call('/makeup/desk-copy/release', {}, 409)['missing_pages'], [1, 2])
        self.step('makeup')
        self.advance()  # verify page 1, submit page 2
        self.assertEqual(self.call('/makeup/desk-copy/release', {}, 409)['missing_pages'], [2])
        self.step('makeup')
        self.advance()
        release = self.call('/makeup/desk-copy/release', {})
        self.assertEqual(len(release['pages']), 2)


class MakeupExampleTests(ServiceCase):
    def test_makeup_example_runs(self):
        from examples import makeup
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            result = makeup.run()
        text = buffer.getvalue()
        self.assertIn('POINTWISE_SCENARIO', text)
        self.assertEqual(len(result['release']['pages']), 2)
        self.assertNotEqual(result['release']['pages'][0]['paper_id'],
                            result['release']['pages'][1]['paper_id'])

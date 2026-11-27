from tests.support import DAY_PROFILE, ServiceCase


class ProduceTests(ServiceCase):
    def test_normal_batch(self):
        self.stock(5)
        check = self.call('/selfcheck', {})
        self.assertEqual(check['status'], 'printed')
        order = self.issue(self.make_edition(), copies=2)
        self.assertEqual(order['expected_sheets'], 4)
        self.assertEqual([self.step() for _ in range(4)], ['printed'] * 4)
        self.assertEqual(self.step(), 'idle')
        papers = self.tray()
        self.assertEqual(papers[0]['paper_id'], check['paper_id'])
        self.assertEqual([p['text'] for p in papers], ['设备自检', '开场\n中场', '谢幕', '开场\n中场', '谢幕'])
        self.assertEqual(self.call('/press/feed')['available'], 0)
        self.assertEqual(self.call('/order/desk-1'), order)

    def test_normal_batch_sheet_order(self):
        edition = self.make_edition([{'id': 'a', 'text': 'A'}, {'id': 'b', 'text': 'B'}],
                                    {**DAY_PROFILE, 'height': 20})
        self.stock(5)
        self.call('/selfcheck', {})
        order = self.issue(edition, copies=2)
        accepted = order['acceptances']
        self.assertEqual([(a['copy_number'], a['page_number']) for a in accepted],
                         [(1, 1), (1, 2), (2, 1), (2, 2)])
        receipts = [a['receipt_id'] for a in accepted]
        self.assertEqual(receipts, sorted(set(receipts)))
        self.assertEqual([self.step() for _ in accepted], ['printed'] * 4)
        self.assertEqual([p['text'] for p in self.tray()[1:]], ['A', 'B', 'A', 'B'])

    def test_normal_batch_selfcheck_public(self):
        self.stock(2)
        self.call('/press/submissions', {'channel': 'side-test', 'tray': 'side', 'text': '侧盘试纸'})
        self.assertEqual(self.step(), 'printed')
        side_before = self.tray('side')
        self.assertEqual(len(side_before), 1)
        check = self.call('/selfcheck', {'text': '独立自检'})
        paper, = self.tray()
        self.assertEqual((paper['paper_id'], paper['text'], paper['tray']),
                         (check['paper_id'], '独立自检', 'public'))
        self.assertEqual(self.tray('side'), side_before)
        self.assertEqual(self.call(f"/selfcheck/{check['check_id']}"), check)

    def test_normal_batch_selfcheck_retry(self):
        failed = self.call('/selfcheck', {}, 409)
        self.assertEqual((failed['status'], failed['paper_id']), ('out_of_paper', None))
        self.assertEqual(self.tray(), [])
        self.stock(1)
        printed = self.call('/selfcheck', {})
        self.assertEqual(printed['status'], 'printed')
        self.assertNotEqual(printed['check_id'], failed['check_id'])
        self.assertEqual([p['paper_id'] for p in self.tray()], [printed['paper_id']])
        self.assertEqual(self.call(f"/selfcheck/{failed['check_id']}"), failed)

    def test_paper_out(self):
        self.stock(1)
        order = self.issue(self.make_edition())
        self.assertEqual(len(order['acceptances']), 2)
        self.assertEqual([self.step(), self.step()], ['printed', 'out_of_paper'])
        self.assertEqual([p['text'] for p in self.tray()], ['开场\n中场'])
        self.assertEqual(self.stock(1), 1)
        self.assertEqual([self.step(), self.step()], ['printed', 'idle'])
        self.assertEqual([p['text'] for p in self.tray()], ['开场\n中场', '谢幕'])

    def test_paper_out_accepted_only(self):
        self.stock(1)
        order = self.issue(self.make_edition())
        self.assertEqual((order['status'], len(order['acceptances'])), ('accepted', 2))
        self.assertEqual(self.tray(), [])
        self.assertEqual(self.call('/press/feed')['available'], 1)
        self.assertEqual(self.step(), 'printed')
        self.assertEqual(len(self.tray()), 1)
        self.assertEqual(self.call('/press/feed')['available'], 0)

    def test_paper_out_resume_reopen(self):
        self.stock(1)
        self.issue(self.make_edition())
        self.assertEqual([self.step(), self.step()], ['printed', 'out_of_paper'])
        original, = self.tray()
        self.restart()
        self.assertEqual(self.tray(), [original])
        self.assertEqual(self.call('/press/feed')['available'], 0)
        self.stock(1)
        self.assertEqual([self.step(), self.step()], ['printed', 'idle'])
        first, second = self.tray()
        self.assertEqual(first, original)
        self.assertEqual((first['text'], second['text']), ('开场\n中场', '谢幕'))
        self.assertGreater(second['sequence'], first['sequence'])

    def test_order_conflict(self):
        edition = self.make_edition()
        original = self.issue(edition)
        payload = {'order_id': 'desk-1', 'edition_id': edition['edition_id'], 'copies': 2}
        self.assertEqual(self.call('/print', payload, 409), {'error': 'order_conflict'})
        self.assertEqual(self.call('/order/desk-1'), original)
        self.stock(5)
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])

    def test_order_conflict_same_payload(self):
        edition = self.make_edition()
        original = self.issue(edition)
        self.restart()
        self.assertEqual(self.issue(edition), original)
        self.stock(3)
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])
        self.assertEqual([p['text'] for p in self.tray()], ['开场\n中场', '谢幕'])

    def test_order_conflict_invalid_input(self):
        edition = self.make_edition()
        payload = {'order_id': 'desk-1', 'edition_id': edition['edition_id'], 'copies': 0}
        for invalid in (0, -1, 1.5, '2', True):
            with self.subTest(copies=invalid):
                self.assertEqual(self.call('/print', {**payload, 'copies': invalid}, 400),
                                 {'error': 'invalid_copies'})
        self.assertEqual(self.call('/print', {**payload, 'edition_id': 'V999', 'copies': 1}, 404),
                         {'error': 'edition_not_found'})
        self.assertEqual(self.call('/order/desk-1', status=404), {'error': 'order_not_found'})
        self.assertEqual(self.call('/press/channels/ordinary')['through'], 0)
        self.assertEqual(self.step(), 'idle')

    def test_order_conflict_old_edition(self):
        old = self.make_edition()
        original = self.issue(old)
        new = self.make_edition([{'id': 'p1', 'text': '迟场'}])
        self.assertNotEqual(old['edition_id'], new['edition_id'])
        changed = {'order_id': 'desk-1', 'edition_id': new['edition_id'], 'copies': 1}
        self.assertEqual(self.call('/print', changed, 409), {'error': 'order_conflict'})
        self.assertEqual(self.call('/order/desk-1'), original)
        self.stock(2)
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])
        self.assertEqual([p['text'] for p in self.tray()], ['开场\n中场', '谢幕'])

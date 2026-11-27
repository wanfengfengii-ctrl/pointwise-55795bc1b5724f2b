from tests.support import ServiceCase


class HandoverTests(ServiceCase):
    def _printed_order(self):
        order = self.issue(self.make_edition())
        self.stock(2)
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])
        self.assertEqual(len(self.tray()), 2)
        return order

    def test_short_count(self):
        order = self.issue(self.make_edition())
        self.stock(1)
        self.assertEqual(self.step(), 'printed')
        short = self.call('/order/desk-1/count', {'counted': len(self.tray())})
        self.assertEqual(short, {'expected_sheets': 2, 'counted': 1, 'difference': 1, 'status': 'short'})
        self.assertEqual(self.call('/order/desk-1/release', {}, 409), short)
        self.stock(1)
        self.assertEqual(self.step(), 'printed')
        ready = self.call('/order/desk-1/count', {'counted': len(self.tray())})
        self.assertEqual((ready['difference'], ready['status']), (0, 'ready'))
        record = self.call('/order/desk-1/release', {})
        self.assertEqual((record['order_id'], record['edition_id'], record['confirmed_sheets']),
                         ('desk-1', order['edition_id'], 2))

    def test_short_count_missing_count(self):
        self._printed_order()
        self.assertEqual(self.call('/order/desk-1/release', {}, 409), {
            'expected_sheets': 2, 'counted': None, 'difference': None, 'status': 'not_counted',
        })
        self.assertEqual(self.call('/release/H1', status=404), {'error': 'release_not_found'})

    def test_short_count_overcount(self):
        self._printed_order()
        over = self.call('/order/desk-1/count', {'counted': 3})
        self.assertEqual((over['difference'], over['status']), (-1, 'over'))
        self.assertEqual(self.call('/order/desk-1/release', {}, 409), over)
        self.assertEqual(self.call('/release/H1', status=404), {'error': 'release_not_found'})
        self.call('/order/desk-1/count', {'counted': 2})
        self.assertEqual(self.call('/order/desk-1/release', {})['confirmed_sheets'], 2)

    def test_short_count_bad_count(self):
        self._printed_order()
        original = self.call('/order/desk-1/count', {'counted': 1})
        for invalid in (-1, 1.5, '1', True):
            with self.subTest(counted=invalid):
                self.assertEqual(self.call('/order/desk-1/count', {'counted': invalid}, 400),
                                 {'error': 'invalid_count'})
        self.assertEqual(self.call('/order/missing/count', {'counted': 2}, 404), {'error': 'order_not_found'})
        self.assertEqual(self.call('/order/desk-1/release', {}, 409), original)

    def test_release_reload(self):
        original = self._printed_order()
        self.call('/order/desk-1/count', {'counted': 2})
        release = self.call('/order/desk-1/release', {})
        self.restart()
        new = self.make_edition([{'id': 'p1', 'text': '新节目'}])
        self.assertNotEqual(new['edition_id'], original['edition_id'])
        self.assertEqual(self.call(f"/release/{release['release_id']}"), release)
        self.assertEqual((release['order_id'], release['edition_id'], release['confirmed_sheets']),
                         (original['order_id'], original['edition_id'], 2))
        self.assertEqual(self.call('/order/desk-1'), original)

    def test_release_reload_repeat_release(self):
        self._printed_order()
        self.call('/order/desk-1/count', {'counted': 2})
        record = self.call('/order/desk-1/release', {})
        self.assertEqual(self.call('/order/desk-1/release', {}), record)
        self.assertEqual(self.call('/order/desk-1/count', {'counted': 3}, 409), {'error': 'already_released'})
        self.restart()
        self.assertEqual(self.call('/order/desk-1/release', {}), record)

    def test_release_reload_unknown_release(self):
        self.assertEqual(self.call('/release/H999', status=404), {'error': 'release_not_found'})
        self.assertEqual(self.call('/order/unknown/release', {}, 404), {'error': 'order_not_found'})

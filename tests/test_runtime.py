from dispatch.service import initialize_service
from tests.support import ServiceCase


class RuntimeTests(ServiceCase):
    def test_release_reload_repeat_initialization(self):
        edition = self.make_edition()
        order = self.issue(edition)
        self.assertEqual(self.stock(3), 3)
        self.assertEqual([self.step(), self.step()], ['printed', 'printed'])
        self.call('/order/desk-1/count', {'counted': 2})
        release = self.call('/order/desk-1/release', {})
        self.issue(edition, order_id='desk-2')
        pending = self.call('/order/desk-2/count', {'counted': 0})
        self.assertEqual((pending['status'], pending['difference']), ('short', 2))
        self.assertEqual(self.stock(4), 5)
        self.assertEqual(self.call('/press/stock', {'sheets': -1}, 400), {'error': 'invalid_stock'})
        papers = self.tray()
        self._close_press()
        initialize_service(self.database, initial_stock=80)
        initialize_service(self.database, initial_stock=90)
        self.restart(initial_stock=100)
        self.assertEqual(self.call('/press/feed'), {'available': 5})
        self.assertEqual(self.tray(), papers)
        self.assertEqual(self.call('/order/desk-1'), order)
        self.assertEqual(self.call(f"/release/{release['release_id']}"), release)
        self.assertEqual(self.call('/order/desk-2/release', {}, 409), pending)
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])
        self.assertEqual([p['text'] for p in self.tray()], ['开场\n中场', '谢幕', '开场\n中场', '谢幕'])

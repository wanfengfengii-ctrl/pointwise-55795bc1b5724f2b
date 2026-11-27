from http.client import RemoteDisconnected

from tests.support import ServiceCase


class DeviceTests(ServiceCase):
    def test_paper_out_tray_and_edge(self):
        self.stock(2)
        request = {'channel': 'test', 'tray': 'side', 'text': '正文', 'edge': '可撕边条'}
        self.assertEqual(self.call('/press/submissions', {**request, 'tray': 'invalid'}, 400),
                         {'error': 'invalid_tray'})
        self.assertEqual(self.call('/press/channels/test')['through'], 0)
        accepted = self.call('/press/submissions', request)
        self.call('/press/submissions', {'channel': 'test', 'text': '公共试纸'})
        self.assertEqual(accepted['status'], 'accepted')
        self.assertEqual(self.tray('side'), [])
        self.assertEqual(self.tray(), [])
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])
        side, = self.tray('side')
        common, = self.tray()
        self.assertEqual((side['text'], side['edge'], side['tray']), ('正文', '可撕边条', 'side'))
        self.assertLess(side['sequence'], common['sequence'])
        self.assertNotEqual(side['paper_id'], common['paper_id'])

    def _checkpoint_path(self, channel):
        checkpoint = self.call(f'/press/channels/{channel}')
        return f"/press/channels/{channel}/{checkpoint['through']}"

    def test_paper_out_channel_clear(self):
        self.stock(6)
        for channel, settles_by_printing in [('late', True), ('discarded', False)]:
            with self.subTest(channel=channel):
                accepted = self.call('/press/submissions', {'channel': channel, 'text': channel})
                old_checkpoint = self._checkpoint_path(channel)
                self.assertFalse(self.call(old_checkpoint)['clear'])
                before = self.tray()
                check = self.call('/selfcheck', {'text': '自检照常'})
                self.assertEqual([p['paper_id'] for p in self.tray()[len(before):]], [check['paper_id']])
                self.assertFalse(self.call(old_checkpoint)['clear'])
                self.restart()
                self.assertFalse(self.call(old_checkpoint)['clear'])
                if settles_by_printing:
                    self.assertEqual(self.step(channel), 'printed')
                else:
                    self.assertTrue(self.press.discard(accepted['receipt_id']))
                    self.assertFalse(self.press.discard(accepted['receipt_id']))
                self.assertEqual(self.step(channel), 'idle')
                self.assertTrue(self.call(old_checkpoint)['clear'])
                self.call('/press/submissions', {'channel': channel, 'text': '新任务'})
                self.assertTrue(self.call(old_checkpoint)['clear'])
                self.assertFalse(self.call(self._checkpoint_path(channel))['clear'])
                expected = ['自检照常', channel] if settles_by_printing else ['自检照常']
                self.assertEqual([p['text'] for p in self.tray()[len(before):]], expected)

    def test_paper_out_response_gap(self):
        self.stock(2)
        hold = self.press.hold_submission_reply({'channel': 'gap', 'text': 'X', 'edge': '试纸边条'})
        checkpoint = self._checkpoint_path('gap')
        self.assertFalse(self.call(checkpoint)['clear'])
        self.assertFalse(hold.reply.done())
        self.assertEqual(self.tray(), [])
        self.assertEqual(self.step('gap'), 'printed')
        self.assertFalse(hold.reply.done())
        paper, = self.tray()
        self.assertEqual((paper['text'], paper['edge']), ('X', '试纸边条'))
        self.restart()
        with self.assertRaises(RemoteDisconnected):
            hold.reply.result(timeout=3)
        self.assertEqual(self.tray(), [paper])
        self.assertTrue(self.call(checkpoint)['clear'])
        self.assertEqual(self.step('gap'), 'idle')
        self.assertEqual(self.call('/press/feed')['available'], 1)

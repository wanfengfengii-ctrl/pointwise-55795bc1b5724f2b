import json
import threading
import unittest
from concurrent.futures import Future
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from dispatch.service import ProgramBookletHandler, connect_database, create_server
from press.queue import DeviceReceipt, remove_pending


DAY_PARAGRAPHS = [{'id': 'p1', 'text': '开场'}, {'id': 'p2', 'text': '中场'}, {'id': 'p3', 'text': '谢幕'}]
DAY_PROFILE = {'width': 60, 'height': 40, 'char_width': 20, 'line_height': 20}


class HeldSubmission:
    def __init__(self, channel):
        self.channel = channel
        self.receipt = None
        self.arrived = threading.Event()
        self.disconnect = threading.Event()
        self.reply = Future()
        self._lock = threading.Lock()

    def claim(self, receipt):
        with self._lock:
            if self.receipt is not None or receipt.channel != self.channel:
                return False
            self.receipt = receipt
            self.arrived.set()
            return True


class ReplyGateHandler(ProgramBookletHandler):
    def send_json(self, status, data):
        hold = self.server.held_submission
        if hold is not None and isinstance(data, DeviceReceipt) and hold.claim(data):
            hold.disconnect.wait(timeout=10)
            self.close_connection = True
            return
        super().send_json(status, data)


class Fixture:
    def __init__(self, database, initial_stock=0):
        self.database = database
        self.server = create_server(database, initial_stock=initial_stock, handler=ReplyGateHandler)
        self.server.held_submission = None
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def request(self, path, body=None):
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as client:
            if body is None:
                client.request('GET', path)
            else:
                client.request('POST', path, json.dumps(body).encode(), {'Content-Type': 'application/json'})
            with client.getresponse() as response:
                return response.status, json.load(response)

    def hold_submission_reply(self, payload):
        hold = HeldSubmission(payload['channel'])
        self.server.held_submission = hold

        def send():
            try:
                result = self.request('/press/submissions', payload)
            except Exception as error:
                hold.reply.set_exception(error)
            else:
                hold.reply.set_result(result)

        threading.Thread(target=send, daemon=True).start()
        if not hold.arrived.wait(timeout=3):
            raise AssertionError('Submission did not reach the response boundary')
        return hold

    def discard(self, receipt_id):
        with closing(connect_database(self.database)) as db:
            return remove_pending(db, receipt_id)

    def close(self):
        if self.server.held_submission is not None:
            self.server.held_submission.disconnect.set()
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        if self.thread.is_alive():
            raise AssertionError('HTTP fixture did not stop')


class ServiceCase(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.database = Path(work.name) / 'booklets.sqlite3'
        self.press = Fixture(self.database)
        self.addCleanup(self._close_press)

    def _close_press(self):
        if self.press is not None:
            self.press.close()
            self.press = None

    def restart(self, initial_stock=0):
        self._close_press()
        self.press = Fixture(self.database, initial_stock)

    def call(self, path, body=None, status=200):
        actual_status, value = self.press.request(path, body)
        self.assertEqual(actual_status, status, (path, value))
        return value

    def script(self, paragraphs=DAY_PARAGRAPHS, program_id='matinee'):
        return self.call('/script', {'program_id': program_id, 'paragraphs': paragraphs})

    def proof(self, draft):
        return self.call('/proof', {'program_id': draft['program_id'], 'draft_id': draft['draft_id']})

    def make_edition(self, paragraphs=DAY_PARAGRAPHS, profile=DAY_PROFILE):
        revision = self.proof(self.script(paragraphs))
        return self.call('/edition', {'revision_id': revision['revision_id'], 'profile': profile})

    def issue(self, edition, copies=1, order_id='desk-1'):
        return self.call('/print', {'order_id': order_id, 'edition_id': edition['edition_id'], 'copies': copies})

    def tray(self, name='public'):
        return self.call(f'/press/trays/{name}')['papers']

    def step(self, channel=None):
        payload = {} if channel is None else {'channel': channel}
        return self.call('/press/step', payload)['status']

    def stock(self, sheets):
        return self.call('/press/stock', {'sheets': sheets})['available']

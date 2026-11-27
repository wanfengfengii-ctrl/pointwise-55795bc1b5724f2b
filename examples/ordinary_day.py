import json
import threading
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from dispatch.service import create_server


@contextmanager
def desk(database):
    with create_server(database) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def request(port, path, body=None, expected_status=200):
    with closing(HTTPConnection('127.0.0.1', port, timeout=5)) as client:
        if body is None:
            client.request('GET', path)
        else:
            client.request('POST', path, json.dumps(body), {'Content-Type': 'application/json'})
        with client.getresponse() as response:
            result = json.load(response)
            if response.status != expected_status:
                raise RuntimeError(f'{path}: HTTP {response.status}, {result}')
            return result


def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f'Expected {expected!r}, got {actual!r}')


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual,
             code_paths, oracle):
    equal(actual, expected)
    equal(downstream_actual, downstream_expected)
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, ensure_ascii=False))


def main():
    sample = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    order_id = sample['order_id']
    order_path = f'/order/{order_id}'
    with TemporaryDirectory() as work:
        database = Path(work) / 'ordinary-day.sqlite3'
        with desk(database) as port:
            draft = request(port, '/script', {'program_id': sample['program_id'],
                                               'paragraphs': sample['paragraphs']})
            revision = request(port, '/proof', {'program_id': draft['program_id'], 'draft_id': draft['draft_id']})
            edition = request(port, '/edition', {'revision_id': revision['revision_id'], 'profile': sample['profile']})
            request(port, '/press/stock', {'sheets': sample['stock']})
            check = request(port, '/selfcheck', {'text': sample['selfcheck_text']})
            order = request(port, '/print', {'order_id': order_id, 'edition_id': edition['edition_id'],
                                             'copies': sample['copies']})
            for _ in range(order['expected_sheets']):
                equal(request(port, '/press/step', {})['status'], 'printed')
            equal(request(port, '/press/step', {})['status'], 'idle')
            papers = request(port, '/press/trays/public')['papers']
            equal(papers[0]['paper_id'], check['paper_id'])
            scenario('normal_batch', sample,
                     {'page_texts': ['开场\n中场', '谢幕'], 'sheet_count': 4, 'accepted_pages': [1, 2, 1, 2]},
                     {'page_texts': [p['print_text'] for p in edition['pages']],
                      'sheet_count': order['expected_sheets'],
                      'accepted_pages': [r['page_number'] for r in order['acceptances']]},
                     ['设备自检', '开场\n中场', '谢幕', '开场\n中场', '谢幕'], [paper['text'] for paper in papers],
                     ['layout/pagination.py', 'dispatch/sheets.py', 'dispatch/intake.py', 'press/device.py'],
                     'Hand-group three one-line paragraphs in pairs, repeat the two pages twice and prepend one check sheet')
            count = request(port, order_path + '/count', {'counted': 3})
            waiting = request(port, order_path + '/release', {}, expected_status=409)
            equal(count, {'expected_sheets': 4, 'counted': 3, 'difference': 1, 'status': 'short'})
            equal(waiting, count)
            request(port, order_path + '/count', {'counted': len(papers) - 1})
            release = request(port, order_path + '/release', {})
            equal(release, {'release_id': 'H1', 'order_id': order_id, 'edition_id': edition['edition_id'],
                            'confirmed_sheets': 4})
        with desk(database) as port:
            historical = request(port, f"/release/{release['release_id']}")
            repeated = request(port, order_path + '/release', {})
            scenario('release_reload', {'order_id': order_id, 'counted': 4, 'edition_id': edition['edition_id']},
                     release, historical, release, repeated,
                     ['delivery/release.py', 'delivery/history.py', 'dispatch/service.py'],
                     'Compare both reopened entry points with the checked first handover snapshot')


if __name__ == '__main__':
    main()

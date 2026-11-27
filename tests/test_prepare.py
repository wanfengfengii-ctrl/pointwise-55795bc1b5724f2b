import json

from tests.support import DAY_PROFILE, ServiceCase


class PrepareTests(ServiceCase):
    def test_layout_split(self):
        edition = self.make_edition()
        self.assertEqual([(p['number'], p['print_text']) for p in edition['pages']],
                         [(1, '开场\n中场'), (2, '谢幕')])
        self.assertEqual([p['source_ranges'] for p in edition['pages']], [
            [{'paragraph_id': 'p1', 'start': 0, 'end': 2}, {'paragraph_id': 'p2', 'start': 0, 'end': 2}],
            [{'paragraph_id': 'p3', 'start': 0, 'end': 2}],
        ])
        self.assertEqual(self.call(f"/edition/{edition['edition_id']}"), edition)

    def test_layout_split_offsets(self):
        text = 'ABCD\nEF'
        edition = self.make_edition([{'id': 'p1', 'text': text}])
        expected = [['ABC', 'p1', 0, 3], ['D', 'p1', 3, 4], ['EF', 'p1', 5, 7]]
        lines = [line for page in edition['pages'] for line in page['lines']]
        actual = [[line['text'], line['source']['paragraph_id'],
                   line['source']['start'], line['source']['end']] for line in lines]
        self.assertEqual(actual, expected)
        for printed, _, start, end in actual:
            self.assertEqual(text[start:end], printed)
        self.assertEqual(len(edition['pages']), 2)
        self.stock(2)
        order = self.issue(edition)
        self.assertEqual(order['expected_sheets'], 2)
        self.assertEqual([self.step(), self.step(), self.step()], ['printed', 'printed', 'idle'])
        paper_texts = [p['text'] for p in self.tray()]
        self.assertEqual(paper_texts, ['ABC\nD', 'EF'])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'layout_split.offsets', 'input': {'paragraph': text, 'profile': DAY_PROFILE},
            'expected': expected, 'actual': actual,
            'downstream_expected': ['ABC\nD', 'EF'], 'downstream_actual': paper_texts,
            'code_paths': ['layout/wrapping.py', 'layout/sources.py', 'layout/pagination.py',
                           'dispatch/sheets.py', 'press/device.py'],
            'oracle': 'Hand-indexed code points at three columns and two rows, then read actual public-tray paper',
        }, ensure_ascii=False))

    def test_explicit_blank_lines_crlf_and_codepoints(self):
        text = '甲😀乙\r\n\r\n丁\n'
        profile = {**DAY_PROFILE, 'width': 40}
        edition = self.make_edition([{'id': 'p1', 'text': text}], profile)
        self.assertEqual([p['print_text'] for p in edition['pages']], ['甲😀\n乙', '\n丁', ''])
        ranges = [(s['start'], s['end']) for p in edition['pages'] for s in p['source_ranges']]
        self.assertEqual(ranges, [(0, 2), (2, 3), (5, 5), (7, 8), (9, 9)])

    def test_old_proof(self):
        original = self.script([{'id': 'p1', 'text': '开场'}])
        revision = self.proof(original)
        edition = self.call('/edition', {'revision_id': revision['revision_id'], 'profile': DAY_PROFILE})
        current = self.script([{'id': 'p1', 'text': '加演'}])
        self.assertGreater(current['draft_id'], original['draft_id'])
        rejected = self.call('/proof', {'program_id': 'matinee', 'draft_id': original['draft_id']}, 409)
        self.assertEqual(rejected, {'error': 'stale_draft'})
        self.assertEqual(self.call(f"/proof/{revision['revision_id']}"), revision)
        self.assertEqual(self.call(f"/edition/{edition['edition_id']}"), edition)
        replay = self.call('/edition', {'revision_id': revision['revision_id'], 'profile': DAY_PROFILE})
        self.assertEqual(replay['pages'][0]['print_text'], '开场')

    def test_old_proof_duplicate_paragraph(self):
        current = self.script()
        payload = {'program_id': 'matinee', 'paragraphs': [
            {'id': 'p1', 'text': '甲'}, {'id': 'p1', 'text': '乙'},
        ]}
        self.assertEqual(self.call('/script', payload, 400), {'error': 'duplicate_paragraph'})
        self.assertEqual(self.call('/script/matinee'), current)
        self.assertEqual(self.proof(current)['paragraphs'], current['paragraphs'])

    def test_old_proof_blank_body(self):
        title = {'id': 'heading', 'text': '今晚节目', 'kind': 'title'}
        for body in ([], [{'id': 'p1', 'text': '\u3000\r\n  '} ]):
            with self.subTest(body=body):
                draft = self.script([title, *body])
                result = self.call('/proof', {'program_id': 'matinee', 'draft_id': draft['draft_id']}, 400)
                self.assertEqual(result, {'error': 'blank_body'})
        edition = self.make_edition([title, {'id': 'p1', 'text': '开场'}], {**DAY_PROFILE, 'width': 100})
        self.assertEqual(edition['pages'][0]['print_text'], '今晚节目\n开场')
        self.assertEqual(edition['pages'][0]['source_ranges'][0]['paragraph_id'], 'heading')

    def test_bad_profile(self):
        revision = self.proof(self.script())
        payload = {'revision_id': revision['revision_id'], 'profile': {**DAY_PROFILE, 'height': 10}}
        self.assertEqual(self.call('/edition', payload, 400), {'error': 'no_page_capacity'})
        self.assertEqual(self.call('/edition/V1', status=404), {'error': 'edition_not_found'})
        payload['profile'] = DAY_PROFILE
        self.assertEqual(len(self.call('/edition', payload)['pages']), 2)
        payload['revision_id'] = 'R999'
        self.assertEqual(self.call('/edition', payload, 404), {'error': 'revision_not_found'})

    def test_bad_profile_zero_columns(self):
        revision = self.proof(self.script([{'id': 'p1', 'text': '字'}]))
        payload = {'revision_id': revision['revision_id'], 'profile': {
            'width': 5, 'height': 40, 'char_width': 10, 'line_height': 20,
        }}
        self.assertEqual(self.call('/edition', payload, 400), {'error': 'no_page_capacity'})
        self.assertEqual(self.call('/edition/V1', status=404), {'error': 'edition_not_found'})
        payload['profile']['width'] = 10
        page, = self.call('/edition', payload)['pages']
        self.assertEqual(page['print_text'], '字')
        self.assertEqual(page['source_ranges'], [{'paragraph_id': 'p1', 'start': 0, 'end': 1}])

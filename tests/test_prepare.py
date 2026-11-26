from urllib.parse import urlencode

from demo import initialize_samples
from guide.source.catalog import RecordingCatalog
from guide.source.register import RecordingConflict, ingest
from tests.support import GuideHTTPTest, scenario


class PrepareTests(GuideHTTPTest):
    def test_source_and_cut(self):
        revision = self.ordinary_cut()
        self.assertEqual(revision['duration'], 4)
        self.assertEqual([(span['guide_start'], span['guide_end'], span['recording_id'],
                           span['source_start'], span['source_end']) for span in revision['timeline']],
                         [(0, 2, 'R-B', 1, 3), (2, 4, 'R-A', 0, 2)])
        page = self.audition('河岸', revision['id'])
        actual = [(int(row['data-guide-second']), row['data-recording'], int(row['data-source-second']), row['text'])
                  for row in page.rows]
        expected = [(0, 'R-B', 1, '船'), (1, 'R-B', 2, '岸'), (2, 'R-A', 0, '桥'), (3, 'R-A', 1, '风')]
        self.assertEqual(actual, expected)
        self.assertEqual([row['data-accession'] for row in page.rows], ['B-01', 'B-01', 'A-01', 'A-01'])
        audition_text = [row['text'] for row in page.rows]
        self.assertEqual(audition_text, ['船', '岸', '桥', '风'])
        scenario('prepare_ok', {'pieces': [['R-B', 1, 3], ['R-A', 0, 2]]}, expected, actual,
                 ['船', '岸', '桥', '风'], audition_text,
                 ['guide/edit/timeline.py', 'guide/audition/page.py'], '按片段次序逐秒列出两个源区间')

    def test_repeat_ingest(self):
        first = self.intake('R-X', '来件', 2, {'1': '末', '0': '首'})
        again = self.intake('R-X', '来件', 2, {'0': '首', '1': '末'})
        self.assertEqual(again, first)
        self.assertEqual(self.expect(200, 'GET', '/recordings'), {'recording_ids': ['R-X']})
        with self.db() as connection:
            recording = RecordingCatalog(connection).get('R-X')
        self.assertEqual([(line.second, line.text) for line in recording.subtitles], [(0, '首'), (1, '末')])

    def test_blank_second_and_literal_text(self):
        self.intake('R', 'A & B', 3, {'0': '<岸>&', '2': '桥'})
        cut = self.cut('岸 & 桥', [{'recording_id': 'R', 'pieces': [[0, 3]]}])
        page = self.audition('岸 & 桥', cut['id'])
        self.assertEqual([row['text'] for row in page.rows], ['<岸>&', '', '桥'])
        self.assertEqual([row['data-source-second'] for row in page.rows], ['0', '1', '2'])
        self.assertTrue(all(row['data-accession'] == 'A & B' for row in page.rows))
        self.assertEqual(page.forms['issue-form'].fields['guide'], '岸 & 桥')

    def test_outside_transcript(self):
        self.intake('越界', '坏件', 2, {'0': '有效也不能单存', '2': '越界'}, status=400)
        self.assertEqual(self.expect(200, 'GET', '/recordings'), {'recording_ids': []})
        with self.db() as connection:
            self.assertIsNone(RecordingCatalog(connection).get('越界'))
            self.assertEqual(connection.execute('SELECT count(*) FROM recording_subtitles').fetchone()[0], 0)

    def test_content_conflict(self):
        self.intake('R-X', 'X-01', 2, {'0': '原字'})
        for accession, duration, text in [('X-02', 2, '原字'), ('X-01', 3, '原字'), ('X-01', 2, '更改')]:
            with self.subTest(accession=accession, duration=duration, text=text):
                self.intake('R-X', accession, duration, {'0': text}, status=409)
        revision = self.cut('原件', [{'recording_id': 'R-X', 'pieces': [[0, 2]]}])
        page = self.audition('原件', revision['id'])
        self.assertEqual([(row['data-accession'], row['text']) for row in page.rows], [('X-01', '原字'), ('X-01', '')])

    def test_overlapping_pieces(self):
        revision = self.ordinary_cut()
        kept_id = revision['occurrences'][1]['id']
        before = self.revisions('河岸')
        for pieces in ([[0, 2], [1, 3]], [[0, 2], [3, 4], [1, 3]]):
            with self.subTest(pieces=pieces):
                self.cut('河岸', [{'occurrence_id': kept_id, 'pieces': pieces}], base=revision['id'], status=400)
                self.assertEqual(self.revisions('河岸'), before)
        self.cut('河岸', [{'recording_id': '缺件', 'pieces': [[0, 1]]}], base=revision['id'], status=400)
        self.assertEqual(self.revisions('河岸'), before)
        self.assertEqual([row['text'] for row in self.audition('河岸', revision['id']).rows], ['船', '岸', '桥', '风'])

    def test_piece_order(self):
        self.intake('R', 'A', 4, {'0': '桥', '3': '灯'})
        revision = self.cut('逆序', [{'recording_id': 'R', 'pieces': [[3, 4], [0, 1]]}])
        page = self.audition('逆序', revision['id'])
        self.assertEqual([(row['data-source-second'], row['text']) for row in page.rows], [('3', '灯'), ('0', '桥')])

    def test_copy_identity(self):
        first = self.ordinary_cut()
        original = first['occurrences'][0]['id']
        second = self.cut('河岸', [{'occurrence_id': original}, {'copy_of': original}], base=first['id'])
        kept, copied = second['occurrences']
        self.assertEqual(kept['id'], original)
        self.assertNotEqual(copied['id'], original)
        self.assertEqual(copied['copied_from'], original)
        self.assertEqual(copied['pieces'], kept['pieces'])
        self.assertEqual([row['text'] for row in self.audition('河岸', second['id']).rows], ['船', '岸', '船', '岸'])
        self.assertEqual([row['data-occurrence'] for row in self.audition('河岸', first['id']).rows][:2], [str(original)] * 2)
        self.cut('河岸', [{'occurrence_id': original}, {'occurrence_id': original}], base=first['id'], status=400)
        self.assertEqual(self.revisions('河岸')['current'], second['id'])

    def test_foreign_audition_revision(self):
        revision = self.ordinary_cut()
        self.cut('别处', [{'recording_id': 'R-B', 'pieces': [[1, 2]]}])
        path = '/audition?' + urlencode({'guide': '别处', 'revision': revision['id']})
        self.expect(404, 'GET', path)
        with self.db() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM audition_pages').fetchone()[0], 0)

    def test_initialize_again(self):
        with self.db() as connection:
            first = initialize_samples(connection)
        left, right = first.occurrences
        edited = self.cut(first.guide_id, [{'occurrence_id': right.id}, {'occurrence_id': left.id}], base=first.id)
        before = self.revisions(first.guide_id)
        recordings = self.expect(200, 'GET', '/recordings')
        with self.db() as connection:
            result = initialize_samples(connection)
        self.assertEqual(result.id, edited['id'])
        self.assertEqual(self.revisions(first.guide_id), before)
        self.assertEqual(before, {'current': edited['id'], 'revisions': [first.id, edited['id']]})
        self.assertEqual(self.expect(200, 'GET', '/recordings'), recordings)
        self.assertEqual(recordings, {'recording_ids': ['R-A', 'R-B']})
        self.assertEqual([row['text'] for row in self.audition(first.guide_id, edited['id']).rows], ['桥', '风', '船', '岸'])
        self.assertEqual([row['text'] for row in self.audition(first.guide_id, first.id).rows], ['船', '岸', '桥', '风'])

    def test_initialize_conflicting_sample_is_atomic(self):
        with self.db() as connection:
            ingest(connection, 'R-B', '其他来件', 2, {0: '原字'})
            with self.assertRaises(RecordingConflict):
                initialize_samples(connection)
            catalog = RecordingCatalog(connection)
            self.assertEqual(catalog.ids(), ['R-B'])
            self.assertEqual(catalog.get('R-B').subtitles[0].text, '原字')
        self.expect(404, 'GET', '/revisions?' + urlencode({'guide': '河岸口述史'}))

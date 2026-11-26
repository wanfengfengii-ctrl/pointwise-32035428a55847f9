from urllib.parse import urlencode

from tests.support import GuideDocument, GuideHTTPTest, scenario


class AuditionTests(GuideHTTPTest):
    def test_mark_and_worklist(self):
        revision = self.ordinary_cut()
        occurrence_id = revision['occurrences'][0]['id']
        page = self.audition('河岸', revision['id'])
        receipt = GuideDocument(self.submit(page, 1, 2)).receipt
        self.assertEqual(receipt['data-page'], page.forms['mark-form'].fields['page_id'])
        self.assertEqual(receipt['data-revision'], str(revision['id']))
        rows = self.worklist('河岸').rows
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['data-mark'], receipt['data-mark'])
        self.assertEqual(row['data-page'], receipt['data-page'])
        self.assertEqual(row['data-revision'], receipt['data-revision'])
        self.assertEqual([row['data-start'], row['data-end']], ['1', '2'])
        actual = [int(row['data-occurrence']), row['data-recording'], int(row['data-source-second']),
                  row['data-accession'], row['text']]
        expected = [occurrence_id, 'R-B', 2, 'B-01', '岸']
        self.assertEqual(actual, expected)
        with self.db() as connection:
            fact = connection.execute('SELECT occurrence_id, recording_id, start, end FROM review_coverage').fetchone()
        self.assertEqual(fact, (occurrence_id, 'R-B', 2, 3))
        scenario('mark_ok', {'selection': [1, 2], 'revision': revision['id']}, [occurrence_id, 'R-B', 2, 3],
                 fact, expected, actual, ['guide/audition/forms.py', 'guide/review/ledger.py', 'guide/review/worklist.py'],
                 'R-B 片段从源秒 1 开始，导览秒 1 对应源秒 2')

    def test_outside_selection(self):
        revision = self.ordinary_cut()
        page = self.audition('河岸', revision['id'])
        self.submit(page, 0, 1)
        before = self.worklist('河岸').rows
        self.assertEqual(len(before), 1)
        rejected = self.submit(page, 3, 5, status=400)
        self.assertIn('未登记待核', rejected)
        self.assertEqual(self.worklist('河岸').rows, before)
        self.submit(page, 3, 4)
        rows = self.worklist('河岸').rows
        self.assertEqual([row['text'] for row in rows], ['船', '风'])
        self.assertEqual(rows[0], before[0])

    def test_empty_negatives_and_unknown_page(self):
        revision = self.ordinary_cut()
        page = self.audition('河岸', revision['id'])
        for start, end, context in ((2, 2, None), (-1, 1, None), (3, 2, None),
                                    (0, 1, 99999), ('0.5', 1, None)):
            with self.subTest(start=start, end=end, context=context):
                self.submit(page, start, end, page_id=context, status=400)
        self.assertEqual(self.worklist('河岸').rows, [])
        with self.db() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM review_marks').fetchone()[0], 0)

    def test_retained_provenance(self):
        revision = self.ordinary_cut()
        page = self.audition('河岸', revision['id'])
        self.submit(page, 1, 2)
        original = self.worklist('河岸').rows
        self.assertEqual([row['text'] for row in original], ['岸'])
        left, right = [occurrence['id'] for occurrence in revision['occurrences']]
        updated = self.cut('河岸', [{'occurrence_id': left, 'pieces': [[1, 2]]},
                                   {'occurrence_id': right}], base=revision['id'])
        self.assertEqual([row['text'] for row in self.audition('河岸', updated['id']).rows], ['船', '桥', '风'])
        self.assertEqual(self.worklist('河岸').rows, original)

    def test_worklist_empty_or_unknown(self):
        self.ordinary_cut()
        body = self.expect(200, 'GET', '/worklist?' + urlencode({'guide': '河岸'}))
        self.assertIn('暂无待核登记', body)
        self.assertEqual(GuideDocument(body).rows, [])
        self.expect(404, 'GET', '/worklist?' + urlencode({'guide': '未知导览'}))

    def test_selection_crosses_join(self):
        revision = self.ordinary_cut()
        page = self.audition('河岸', revision['id'])
        self.submit(page, 1, 3)
        rows = self.worklist('河岸').rows
        owner_ids = [str(occurrence['id']) for occurrence in revision['occurrences']]
        self.assertEqual([(row['data-occurrence'], row['data-source-second'], row['text']) for row in rows],
                         [(owner_ids[0], '2', '岸'), (owner_ids[1], '0', '桥')])
        self.assertEqual(len({row['data-mark'] for row in rows}), 1)

    def test_retained_page_after_occurrence_removal(self):
        revision = self.ordinary_cut()
        page = self.audition('河岸', revision['id'])
        removed, retained = [occurrence['id'] for occurrence in revision['occurrences']]
        replacement = self.cut('河岸', [{'occurrence_id': retained}, {'recording_id': 'R-B', 'pieces': [[1, 3]]}],
                               base=revision['id'])
        self.restart()
        self.submit(page, 1, 2)
        rows = self.worklist('河岸').rows
        self.assertEqual([(row['data-occurrence'], row['data-revision'], row['text']) for row in rows],
                         [(str(removed), str(revision['id']), '岸')])
        publication = self.publish('河岸', replacement['id'])
        self.assertEqual([row['text'] for row in self.visitor(publication['issue']).rows], ['桥', '风', '船', '岸'])

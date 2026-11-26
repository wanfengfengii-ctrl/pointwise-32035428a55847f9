from tests.support import GuideDocument, GuideHTTPTest, scenario


class ReleaseTests(GuideHTTPTest):
    def test_publish_marked_text(self):
        revision = self.ordinary_cut()
        page = self.audition('河岸', revision['id'])
        self.submit(page, 1, 2)
        form = page.forms['issue-form']
        visitor = GuideDocument(self.expect(200, form.method, form.action, form=form.fields))
        issue_id = int(visitor.publication['data-issue'])
        self.assertEqual(visitor.publication['data-revision'], str(revision['id']))
        subtitles = [(int(row['data-guide-second']), row['text']) for row in visitor.rows]
        expected = [(0, '船'), (1, '待核'), (2, '桥'), (3, '风')]
        self.assertEqual(subtitles, expected)
        saved = self.visitor(issue_id)
        self.assertEqual(saved.rows, visitor.rows)
        checked = [row['text'] for row in self.worklist('河岸').rows]
        self.assertEqual(checked, ['岸'])
        scenario('publish_ok', {'selection': [1, 2], 'revision': revision['id'], 'issue': issue_id}, ['岸'], checked,
                 expected, subtitles, ['guide/review/worklist.py', 'guide/release/subtitles.py', 'guide/release/archive.py'],
                 '四秒原字为船、岸、桥、风，已选中的第二秒单独替换')

    def test_same_source_distinct_occurrences(self):
        self.intake('R', 'A', 1, {'0': '同一秒'})
        first = self.cut('重复讲述', [{'recording_id': 'R', 'pieces': [[0, 1]]}])
        original = first['occurrences'][0]['id']
        second = self.cut('重复讲述', [{'occurrence_id': original}, {'copy_of': original}], base=first['id'])
        self.submit(self.audition('重复讲述', second['id']), 1, 2)
        issue = self.publish('重复讲述', second['id'])
        self.assertEqual([row['text'] for row in self.visitor(issue['issue']).rows], ['同一秒', '待核'])

    def test_foreign_revision(self):
        revision = self.ordinary_cut()
        issued = self.publish('河岸', revision['id'])
        previous = self.visitor(issued['issue']).rows
        foreign = self.cut('另一展件', [{'recording_id': 'R-A', 'pieces': [[0, 1]]}])
        self.publish('河岸', foreign['id'], status=404)
        with self.db() as connection:
            ids = connection.execute('SELECT id FROM releases ORDER BY id').fetchall()
        self.assertEqual(ids, [(issued['issue'],)])
        self.assertEqual(self.visitor(issued['issue']).rows, previous)

    def test_archive_rollback(self):
        revision = self.ordinary_cut()
        first = self.publish('河岸', revision['id'])
        before = self.visitor(first['issue']).rows
        with self.db() as connection:
            connection.execute('''CREATE TRIGGER reject_second_subtitle BEFORE INSERT ON release_subtitles
                WHEN NEW.second = 1 BEGIN SELECT RAISE(ABORT, 'exhibit test storage rejection'); END''')
        self.publish('河岸', revision['id'], status=500)
        with self.db() as connection:
            self.assertEqual(connection.execute('SELECT id FROM releases ORDER BY id').fetchall(), [(first['issue'],)])
            self.assertEqual(connection.execute('SELECT count(*) FROM release_subtitles').fetchone()[0], 4)
            connection.execute('DROP TRIGGER reject_second_subtitle')
        self.expect(404, 'GET', f"/visitor?issue={first['issue'] + 1}")
        self.assertEqual(self.visitor(first['issue']).rows, before)
        retried = self.publish('河岸', revision['id'])
        self.assertNotEqual(first['issue'], retried['issue'])
        self.assertEqual(self.visitor(retried['issue']).rows, before)

    def test_prior_issue(self):
        revision = self.ordinary_cut()
        first = self.publish('河岸', revision['id'])
        first_path = f"/visitor?issue={first['issue']}"
        before = self.expect(200, 'GET', first_path)
        self.submit(self.audition('河岸', revision['id']), 1, 2)
        later_same_cut = self.publish('河岸', revision['id'])
        left, right = [item['id'] for item in revision['occurrences']]
        edited = self.cut('河岸', [{'occurrence_id': right}, {'occurrence_id': left}], base=revision['id'])
        final = self.publish('河岸', edited['id'])
        self.restart()
        self.assertEqual(self.expect(200, 'GET', first_path), before)
        first_page = self.visitor(first['issue'])
        second_page = self.visitor(later_same_cut['issue'])
        final_page = self.visitor(final['issue'])
        self.assertEqual([row['text'] for row in first_page.rows], ['船', '岸', '桥', '风'])
        self.assertEqual([row['text'] for row in second_page.rows], ['船', '待核', '桥', '风'])
        self.assertEqual([row['text'] for row in final_page.rows], ['桥', '风', '船', '待核'])
        self.assertEqual(first_page.publication['data-revision'], str(revision['id']))
        self.assertEqual(second_page.publication['data-revision'], str(revision['id']))
        self.assertEqual(final_page.publication['data-revision'], str(edited['id']))
        self.expect(404, 'GET', f"/visitor?issue={final['issue'] + 1}")

    def test_restored_piece_retains_its_mark(self):
        revision = self.ordinary_cut()
        left, right = [item['id'] for item in revision['occurrences']]
        self.submit(self.audition('河岸', revision['id']), 1, 2)
        short = self.cut('河岸', [{'occurrence_id': left, 'pieces': [[1, 2]]}, {'occurrence_id': right}],
                         base=revision['id'])
        short_issue = self.publish('河岸', short['id'])
        restored = self.cut('河岸', [{'occurrence_id': left, 'pieces': [[1, 2], [2, 3]]}, {'occurrence_id': right}],
                            base=short['id'])
        restored_issue = self.publish('河岸', restored['id'])
        self.assertEqual([row['text'] for row in self.visitor(short_issue['issue']).rows], ['船', '桥', '风'])
        self.assertEqual([row['text'] for row in self.visitor(restored_issue['issue']).rows], ['船', '待核', '桥', '风'])

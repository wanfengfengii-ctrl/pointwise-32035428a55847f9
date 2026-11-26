"""合稿内容级三方处置：删除碰上改片、双方改片不同、独立新增与无冲突合稿。"""
from guide.audition.page import open_audition
from guide.merge.content import (
    AUTO_DELETE, AUTO_KEEP, CONFLICT_BOTH_CHANGE, CONFLICT_DELETE_CHANGE, SIDE_DELETE, SIDE_LEFT, SIDE_RIGHT,
)
from guide.merge.workbench import MergeConflict, freeze_merge, open_merge, update_dispositions
from tests.support import GuideHTTPTest


class ContentMergeTests(GuideHTTPTest):
    def _trio(self):
        self.intake('R-A', 'A-01', 4, {'0': '桥', '1': '风', '2': '灯', '3': '塔'})
        self.intake('R-B', 'B-01', 2, {'0': '船', '1': '岸'})
        base = self.cut('合稿展件', [
            {'recording_id': 'R-A', 'pieces': [[0, 2]]},
            {'recording_id': 'R-A', 'pieces': [[2, 3]]},
            {'recording_id': 'R-B', 'pieces': [[0, 2]]},
        ])
        return base

    def test_delete_against_change_requires_choice(self):
        base = self._trio()
        first, second, third = [item['id'] for item in base['occurrences']]
        # 左稿删除 first；右稿把 first 裁短。
        left = self.cut('合稿展件', [
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        right = self.cut('合稿展件', [
            {'occurrence_id': first, 'pieces': [[1, 2]]},
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            entry = next(item for item in preview.entries if item.occurrence_id == first)
            self.assertEqual(entry.state, CONFLICT_DELETE_CHANGE)
            # 未选侧不能冻结，当前稿不变。
            with self.assertRaises(MergeConflict):
                freeze_merge(connection, preview.session.id)
            before = connection.execute('SELECT count(*) FROM guide_revisions').fetchone()[0]
            # 选删除侧：引用移出合稿。
            decided = update_dispositions(connection, preview.session.id, {first: SIDE_DELETE}, [])
            frozen = freeze_merge(connection, decided.session.id)
            self.assertEqual([item.id for item in frozen.occurrences], [second, third])
            self.assertEqual(connection.execute('SELECT count(*) FROM guide_revisions').fetchone()[0], before + 1)

    def test_delete_against_change_choose_kept_side(self):
        base = self._trio()
        first, second, third = [item['id'] for item in base['occurrences']]
        left = self.cut('合稿展件', [
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        right = self.cut('合稿展件', [
            {'occurrence_id': first, 'pieces': [[1, 2]]},
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            decided = update_dispositions(connection, preview.session.id, {first: SIDE_RIGHT}, [])
            frozen = freeze_merge(connection, decided.session.id)
            kept = frozen.occurrences[0]
            self.assertEqual(kept.id, first)
            self.assertEqual([(piece.start, piece.end) for piece in kept.pieces], [(1, 2)])
            page = open_audition(connection, '合稿展件', frozen.id)
            self.assertEqual([row.text for row in page.rows], ['风', '灯', '船', '岸'])

    def test_both_change_differently_requires_choice(self):
        base = self._trio()
        first, second, third = [item['id'] for item in base['occurrences']]
        left = self.cut('合稿展件', [
            {'occurrence_id': first, 'pieces': [[1, 2]]},
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        right = self.cut('合稿展件', [
            {'occurrence_id': first, 'pieces': [[0, 1]]},
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            entry = next(item for item in preview.entries if item.occurrence_id == first)
            self.assertEqual(entry.state, CONFLICT_BOTH_CHANGE)
            for side, pieces in ((SIDE_LEFT, [(1, 2)]), (SIDE_RIGHT, [(0, 1)])):
                with self.subTest(side=side):
                    fresh = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
                    decided = update_dispositions(connection, fresh.session.id, {first: side}, [])
                    frozen = freeze_merge(connection, decided.session.id)
                    self.assertEqual([(p.start, p.end) for p in frozen.occurrences[0].pieces], pieces)
            # 非法选侧被拒。
            with self.assertRaises(MergeConflict):
                update_dispositions(connection, preview.session.id, {first: SIDE_DELETE}, [])

    def test_independent_additions_both_kept_even_when_identical(self):
        base = self._trio()
        # 两支各自新增同一录音同一片段，身份独立，都要保留。
        left = self.cut('合稿展件', [
            *[{'occurrence_id': item['id']} for item in base['occurrences']],
            {'recording_id': 'R-B', 'pieces': [[0, 1]]}], base=base['id'])
        right = self.cut('合稿展件', [
            *[{'occurrence_id': item['id']} for item in base['occurrences']],
            {'recording_id': 'R-B', 'pieces': [[0, 1]]}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            additions = [entry for entry in preview.entries if entry.origin in ('left', 'right')]
            self.assertEqual(len(additions), 2)
            self.assertEqual({entry.state for entry in additions}, {AUTO_KEEP})
            frozen = freeze_merge(connection, preview.session.id)
            self.assertEqual(len(frozen.occurrences), 5)
            self.assertEqual(len({item.id for item in frozen.occurrences}), 5)

    def test_one_sided_change_merges_without_conflict(self):
        base = self._trio()
        first, second, third = [item['id'] for item in base['occurrences']]
        # 左稿只裁短 first；右稿原封不动。文档要求可与原左稿无冲突合稿。
        left = self.cut('合稿展件', [
            {'occurrence_id': first, 'pieces': [[1, 2]]},
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        right = self.cut('合稿展件', [
            {'occurrence_id': first}, {'occurrence_id': second},
            {'occurrence_id': third}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            self.assertFalse(preview.has_conflict)
            self.assertTrue(preview.can_freeze)
            frozen = freeze_merge(connection, preview.session.id)
            self.assertEqual([(p.start, p.end) for p in frozen.occurrences[0].pieces], [(1, 2)])
            # 沿用原引用身份与录音。
            self.assertEqual(frozen.occurrences[0].id, first)
            self.assertEqual(frozen.occurrences[0].recording_id, 'R-A')

    def test_one_sided_delete_of_unchanged_is_auto_delete(self):
        base = self._trio()
        first, second, third = [item['id'] for item in base['occurrences']]
        left = self.cut('合稿展件', [
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        right = self.cut('合稿展件', [
            {'occurrence_id': first}, {'occurrence_id': second},
            {'occurrence_id': third}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            entry = next(item for item in preview.entries if item.occurrence_id == first)
            self.assertEqual(entry.state, AUTO_DELETE)
            frozen = freeze_merge(connection, preview.session.id)
            self.assertEqual([item.id for item in frozen.occurrences], [second, third])

    def test_empty_piece_list_stays_an_occurrence(self):
        base = self._trio()
        first, second, third = [item['id'] for item in base['occurrences']]
        left = self.cut('合稿展件', [
            {'occurrence_id': first, 'pieces': []},
            {'occurrence_id': second}, {'occurrence_id': third}], base=base['id'])
        right = self.cut('合稿展件', [
            {'occurrence_id': first}, {'occurrence_id': second},
            {'occurrence_id': third}], base=base['id'])
        with self.db() as connection:
            preview = open_merge(connection, '合稿展件', base['id'], left['id'], right['id'])
            frozen = freeze_merge(connection, preview.session.id)
            empty = frozen.occurrences[0]
            self.assertEqual(empty.id, first)
            self.assertEqual(empty.pieces, ())
            self.assertEqual(frozen.duration, 3)

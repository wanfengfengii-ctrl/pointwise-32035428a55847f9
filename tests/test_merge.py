"""合稿工作台的浏览器端到端业务核验。"""
import json
from urllib.parse import urlencode

from guide.audition.page import open_audition
from guide.audition.forms import mark
from guide.release.publish import issue
from guide.release.reader import read
from merge_fixture import seed
from tests.support import GuideDocument, GuideHTTPTest, scenario


class _WorkbenchDocument(GuideDocument):
    def __init__(self, html):
        self.requirement_rows = []
        self.selects = {}
        self.session = None
        self.final_order = None
        self.order_error = False
        super().__init__(html)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'p' and 'data-session' in attrs:
            self.session = int(attrs['data-session'])
        if tag == 'p' and 'data-final-order' in attrs:
            self.final_order = [int(part) for part in attrs['data-final-order'].split('、') if part]
        if tag == 'p' and 'data-order-error' in attrs:
            self.order_error = True
        if tag == 'tr' and 'data-before' in attrs:
            self.requirement_rows.append(attrs)
        if tag == 'select':
            self._select_name = attrs['name']
        if tag == 'option' and getattr(self, '_select_name', None) is not None:
            value = attrs.get('value', '')
            if value:
                self.selects.setdefault(self._select_name, []).append(value)
        super().handle_starttag(tag, attributes)

    def handle_endtag(self, tag):
        if tag == 'select':
            self._select_name = None
        super().handle_endtag(tag)


class MergeWorkbenchTests(GuideHTTPTest):
    def _seed_fixture(self):
        with self.db() as connection:
            sample = json.loads(open('samples/merge_cuts.json', encoding='utf-8').read())
            info = seed(connection, sample)
        self.guide = info['guide']
        self.base_id, self.left_id, self.right_id = info['base'], info['left'], info['right']
        self.occurrences = info['occurrences']
        return info

    def _open_preview(self):
        status, body = self.request('POST', '/merge/preview', form={
            'guide': self.guide, 'base_revision': self.base_id,
            'left_revision': self.left_id, 'right_revision': self.right_id})
        self.assertEqual(status, 200, body)
        return _WorkbenchDocument(body)

    def _decision(self, session_id, fields):
        form = {'session_id': str(session_id), **fields}
        status, body = self.request('POST', '/merge/decision', form=form)
        self.assertEqual(status, 200, body)
        return _WorkbenchDocument(body)

    def _freeze(self, session_id, status=200):
        code, body = self.request('POST', '/merge/freeze', form={'session_id': str(session_id)})
        self.assertEqual(code, status, body)
        return code, body

    def test_three_way_cycle_freeze_and_audition(self):
        info = self._seed_fixture()
        P, Q, R, S, T = (self.occurrences[key] for key in 'PQRST')
        # 先从左稿发行，再把左稿试听 [5,6) 的「街」登记为待核。
        with self.db() as connection:
            left_issue = issue(connection, self.guide, self.left_id)
            page = open_audition(connection, self.guide, self.left_id)
            mark(connection, {'page_id': str(page.context.id), 'start': '5', 'end': '6'})
        preview = self._open_preview()
        self.assertEqual(preview.session, 1)
        # 顺序环的三条要求与各自出处。
        cyclic = {int(row['data-before']): int(row['data-after'])
                  for row in preview.requirement_rows if row['data-cyclic'] == 'true'}
        self.assertEqual(cyclic, {Q: P, P: R, R: Q})
        sources = {(int(row['data-before']), int(row['data-after'])): row['data-sources']
                   for row in preview.requirement_rows}
        self.assertEqual(sources[(Q, P)], 'left')
        self.assertEqual(sources[(R, Q)], 'right')
        self.assertEqual(sources[(P, R)], 'base,left,right')
        self.assertTrue(preview.order_error)
        self.assertIn('merge-freeze-form', preview.forms)
        # 未确认环处置无法冻结。
        self._freeze(preview.session, 400)
        before = self.revisions(self.guide)
        # 放弃 R 在 Q 前（环上要求），环外要求保持生效。
        decided = self._decision(preview.session, {f'drop_{R}_{Q}': '1'})
        self.assertEqual(decided.final_order, [Q, P, R, S, T])
        code, audition_html = self._freeze(decided.session, 200)
        self.assertIn('试听核对', audition_html)
        merge_revision = self.revisions(self.guide)['current']
        self.assertNotEqual(merge_revision, before['current'])
        self.assertEqual(self.revisions(self.guide)['revisions'],
                         before['revisions'] + [merge_revision])
        # 合稿试听原字与新发行（待核沿用原引用 S 的登记）。
        audition = self.audition(self.guide, merge_revision)
        self.assertEqual([row['text'] for row in audition.rows],
                         ['船', '岸', '风', '灯', '街', '门'])
        merged_issue = self.publish(self.guide, merge_revision)
        self.assertEqual([row['text'] for row in self.visitor(merged_issue['issue']).rows],
                         ['船', '岸', '风', '灯', '待核', '门'])
        # 旧发布号仍领取修改前发行的左稿。
        self.assertEqual([row['text'] for row in self.visitor(left_issue.id).rows],
                         ['船', '岸', '桥', '风', '灯', '街'])
        # 三稿出处可按合稿号查回。
        status, provenance = self.request(
            'GET', '/merge/provenance?' + urlencode({'guide': self.guide, 'revision': merge_revision}))
        self.assertEqual(status, 200)
        for revision in (self.base_id, self.left_id, self.right_id):
            self.assertIn(f'>{revision}<', provenance)
        scenario('merge_cycle_ok', {'dropped': [R, Q]}, [Q, P, R, S, T], decided.final_order,
                 ['船', '岸', '风', '灯', '待核', '门'],
                 [row['text'] for row in self.visitor(merged_issue['issue']).rows],
                 ['guide/merge/ordering.py', 'guide/merge/workbench.py', 'guide/release/subtitles.py'],
                 '放弃 R 在 Q 前后，环外要求把 S、T 固定在三项之后')

    def test_alternative_cycle_edge(self):
        self._seed_fixture()
        P, Q, R, S, T = (self.occurrences[key] for key in 'PQRST')
        preview = self._open_preview()
        decided = self._decision(preview.session, {f'drop_{P}_{R}': '1'})
        self.assertEqual(decided.final_order, [R, Q, P, S, T])
        self._freeze(decided.session, 200)
        merge_revision = self.revisions(self.guide)['current']
        self.assertEqual([row['text'] for row in self.audition(self.guide, merge_revision).rows],
                         ['灯', '船', '岸', '风', '街', '门'])

    def test_out_of_cycle_requirement_cannot_be_dropped(self):
        self._seed_fixture()
        P, Q, R, S, T = (self.occurrences[key] for key in 'PQRST')
        preview = self._open_preview()
        before = self.revisions(self.guide)
        for edge in ((R, S), (Q, S), (P, T)):
            with self.subTest(edge=edge):
                status, body = self.request('POST', '/merge/decision', form={
                    'session_id': str(preview.session), f'drop_{edge[0]}_{edge[1]}': '1'})
                self.assertEqual(status, 400, body)
                self.assertIn('不在顺序环上', body)
        # 处置被拒，当前稿与修订列表不变。
        self.assertEqual(self.revisions(self.guide), before)

    def test_wrong_trio_is_rejected(self):
        self._seed_fixture()
        # 两份子稿相同。
        status, body = self.request('POST', '/merge/preview', form={
            'guide': self.guide, 'base_revision': self.base_id,
            'left_revision': self.left_id, 'right_revision': self.left_id})
        self.assertEqual(status, 400, body)
        # 子稿不是所选底稿的直接子稿（拿合稿链外的修订冒充）。
        other = self.cut('另一展件', [{'recording_id': 'M-A', 'pieces': [[0, 1]]}])
        status, body = self.request('POST', '/merge/preview', form={
            'guide': self.guide, 'base_revision': self.base_id,
            'left_revision': self.left_id, 'right_revision': other['id']})
        self.assertEqual(status, 404, body)
        # 不属于该导览的底稿。
        status, body = self.request('POST', '/merge/preview', form={
            'guide': '另一展件', 'base_revision': self.base_id,
            'left_revision': self.left_id, 'right_revision': self.right_id})
        self.assertEqual(status, 404, body)

    def test_unknown_session_and_frozen_session(self):
        self._seed_fixture()
        for path in ('/merge/decision', '/merge/freeze'):
            status, body = self.request('POST', path, form={'session_id': '99999'})
            self.assertEqual(status, 404, body)
        preview = self._open_preview()
        P, Q, R = (self.occurrences[key] for key in 'PQR')
        decided = self._decision(preview.session, {f'drop_{R}_{Q}': '1'})
        self.request('POST', '/merge/freeze', form={'session_id': str(decided.session)})
        status, body = self.request('POST', '/merge/decision', form={
            'session_id': str(decided.session), f'drop_{Q}_{P}': '1'})
        self.assertEqual(status, 400, body)
        self.assertIn('已冻结', body)

    def test_preview_does_not_change_revisions(self):
        self._seed_fixture()
        before = self.revisions(self.guide)
        self._open_preview()
        self._open_preview()
        self.assertEqual(self.revisions(self.guide), before)

    def test_content_conflict_side_choice_over_http(self):
        # 不经 fixture：左删 P、右裁短 P，构成删除碰上改片，浏览器表单选右稿后冻结。
        self.intake('R-A', 'A-01', 3, {'0': '桥', '1': '风', '2': '灯'})
        base = self.cut('冲突展件', [{'recording_id': 'R-A', 'pieces': [[0, 2]]}])
        P = base['occurrences'][0]['id']
        left = self.cut('冲突展件', [], base=base['id'])
        right = self.cut('冲突展件', [{'occurrence_id': P, 'pieces': [[1, 2]]}], base=base['id'])
        status, body = self.request('POST', '/merge/preview', form={
            'guide': '冲突展件', 'base_revision': base['id'],
            'left_revision': left['id'], 'right_revision': right['id']})
        self.assertEqual(status, 200, body)
        document = _WorkbenchDocument(body)
        self.assertEqual(document.selects, {f'content_{P}': ['right', 'delete']})
        # 未选侧时冻结被拒。
        code, rejected = self.request('POST', '/merge/freeze',
                                      form={'session_id': str(document.session)})
        self.assertEqual(code, 400, rejected)
        # 选右稿裁短版，重新计算后可冻结。
        code, decided_html = self.request('POST', '/merge/decision', form={
            'session_id': str(document.session), f'content_{P}': 'right'})
        self.assertEqual(code, 200, decided_html)
        decided = _WorkbenchDocument(decided_html)
        self.assertEqual(decided.final_order, [P])
        self._freeze(decided.session, 200)
        merge_revision = self.revisions('冲突展件')['current']
        self.assertEqual([row['text'] for row in self.audition('冲突展件', merge_revision).rows], ['风'])
        # 同一会话改选删除侧：新建会话验证删除分支。
        status, body = self.request('POST', '/merge/preview', form={
            'guide': '冲突展件', 'base_revision': base['id'],
            'left_revision': left['id'], 'right_revision': right['id']})
        second = _WorkbenchDocument(body)
        code, decided_html = self.request('POST', '/merge/decision', form={
            'session_id': str(second.session), f'content_{P}': 'delete'})
        self.assertEqual(code, 200, decided_html)
        self._freeze(_WorkbenchDocument(decided_html).session, 200)
        empty_revision = self.revisions('冲突展件')['current']
        self.assertEqual(self.audition('冲突展件', empty_revision).rows, [])

    def test_provenance_unknown_for_ordinary_revision(self):
        self._seed_fixture()
        status, _ = self.request(
            'GET', '/merge/provenance?' + urlencode({'guide': self.guide, 'revision': self.left_id}))
        self.assertEqual(status, 404)

    def test_provenance_and_issue_survive_restart(self):
        self._seed_fixture()
        P, Q, R = (self.occurrences[key] for key in 'PQR')
        preview = self._open_preview()
        decided = self._decision(preview.session, {f'drop_{R}_{Q}': '1'})
        self._freeze(decided.session, 200)
        merge_revision = self.revisions(self.guide)['current']
        merged_issue = self.publish(self.guide, merge_revision)
        self.restart()
        status, provenance = self.request(
            'GET', '/merge/provenance?' + urlencode({'guide': self.guide, 'revision': merge_revision}))
        self.assertEqual(status, 200)
        for revision in (self.base_id, self.left_id, self.right_id, merge_revision):
            self.assertIn(str(revision), provenance)
        self.assertEqual([row['text'] for row in self.visitor(merged_issue['issue']).rows],
                         ['船', '岸', '风', '灯', '街', '门'])
        # 重开后仍可按合稿号打开试听并沿用原发行入口。
        audition = self.audition(self.guide, merge_revision)
        self.assertEqual([row['text'] for row in audition.rows], ['船', '岸', '风', '灯', '街', '门'])

    def test_stale_disposition_rejected_on_freeze(self):
        self._seed_fixture()
        preview = self._open_preview()
        # 伪造一个指向不存在要求的放弃项，冻结与更新都应拒绝且修订列表不变。
        before = self.revisions(self.guide)
        status, body = self.request('POST', '/merge/decision', form={
            'session_id': str(preview.session), 'drop_99999_88888': '1'})
        self.assertEqual(status, 400, body)
        self.assertEqual(self.revisions(self.guide), before)
        status, body = self.request('POST', '/merge/freeze',
                                    form={'session_id': str(preview.session)})
        self.assertEqual(status, 400, body)
        self.assertEqual(self.revisions(self.guide), before)

    def test_ordinary_entry_no_conflict_merge(self):
        # 文档要求：用既有剪辑入口从底稿另开只裁短 P 的子稿，与原左稿无冲突合稿。
        # 该子稿只保留 P（Q、R 被移出且左稿未改它们，按规则自动采用删除），
        # 因此合稿无冲突地保留：裁短的 P 与左稿新增的 S。
        self._seed_fixture()
        P = self.occurrences['P']
        trimmed = self.cut(self.guide, [{'occurrence_id': P, 'pieces': [[1, 2]]}], base=self.base_id)
        status, body = self.request('POST', '/merge/preview', form={
            'guide': self.guide, 'base_revision': self.base_id,
            'left_revision': self.left_id, 'right_revision': trimmed['id']})
        self.assertEqual(status, 200, body)
        document = _WorkbenchDocument(body)
        self.assertFalse(document.order_error)
        self.assertIsNotNone(document.final_order)
        self._freeze(document.session, 200)
        merge_revision = self.revisions(self.guide)['current']
        self.assertEqual([row['text'] for row in self.audition(self.guide, merge_revision).rows],
                         ['风', '街'])

    def test_reorder_plus_trim_merge_without_conflict(self):
        # 左稿挪动 P/Q/R 段落并新增 S；右稿保留全部三项只裁短 P。两类改动相容，无冲突。
        self._seed_fixture()
        P, Q, R = (self.occurrences[key] for key in 'PQR')
        trimmed = self.cut(self.guide, [
            {'occurrence_id': P, 'pieces': [[1, 2]]},
            {'occurrence_id': Q}, {'occurrence_id': R}], base=self.base_id)
        status, body = self.request('POST', '/merge/preview', form={
            'guide': self.guide, 'base_revision': self.base_id,
            'left_revision': self.left_id, 'right_revision': trimmed['id']})
        self.assertEqual(status, 200, body)
        document = _WorkbenchDocument(body)
        self.assertFalse(document.order_error)
        self._freeze(document.session, 200)
        merge_revision = self.revisions(self.guide)['current']
        # 左稿次序 Q、P、R 生效，P 取右稿裁短版，S 追加在后。
        self.assertEqual([row['text'] for row in self.audition(self.guide, merge_revision).rows],
                         ['船', '岸', '风', '灯', '街'])

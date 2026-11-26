import argparse
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from guide.audition.forms import mark
from guide.audition.http import initialize_database, serve
from guide.audition.page import open_audition
from guide.edit.repository import RevisionStore
from guide.edit.revision import read_revision, revise
from guide.merge.workbench import MergeConflict, freeze_merge, merge_provenance, open_merge, update_dispositions
from guide.release.publish import issue
from guide.release.reader import read
from guide.review.worklist import worklist
from guide.source.catalog import connect_database, write_transaction
from guide.source.register import ingest
from merge_fixture import seed

SAMPLE_FILE = Path(__file__).resolve().parent / 'samples' / 'guide.json'
MERGE_SAMPLE_FILE = Path(__file__).resolve().parent / 'samples' / 'merge_cuts.json'


def initialize_samples(connection):
    sample = json.loads(SAMPLE_FILE.read_text(encoding='utf-8'))
    initialize_database(connection)
    with write_transaction(connection):
        for recording in sample['recordings']:
            ingest(connection, **recording)
        guide_id = sample['guide']
        current = RevisionStore(connection).current_id(guide_id)
        if current is None:
            revision = revise(connection, guide_id, None, sample['occurrences'])
        else:
            revision = read_revision(connection, guide_id, current)
    return revision


def run_demo():
    with TemporaryDirectory(prefix='oral-history-demo-') as directory:
        database = Path(directory) / 'guide.sqlite3'
        with closing(connect_database(database)) as connection:
            revision = initialize_samples(connection)
            page = open_audition(connection, revision.guide_id, revision.id)
            mark(connection, {'page_id': str(page.context.id), 'start': '1', 'end': '2'})
            entries = worklist(connection, revision.guide_id)
            issued = issue(connection, revision.guide_id, revision.id)
            audition = [row.text for row in page.rows]
            evidence = [[item.coverage.recording_id, line.second, line.text]
                        for item in entries for line in item.subtitles]
        with closing(connect_database(database)) as connection:
            archived = read(connection, issued.id)
        visitor = [line.text for line in archived.subtitles]
        expected = {'audition': ['船', '岸', '桥', '风'], 'worklist': [['R-B', 2, '岸']]}
        expected_visitor = ['船', '待核', '桥', '风']
        actual = {'audition': audition, 'worklist': evidence}
        if actual != expected or visitor != expected_visitor or archived != issued:
            raise RuntimeError(f'样例核对失败：{actual!r}，访客稿 {visitor!r}')
        print(f'{revision.guide_id}，修订 {revision.id}，发布 {issued.id}')
        for line in archived.subtitles:
            print(f'{line.second} 秒  {line.text}')
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'publish_ok',
            'input': {'fixture': 'samples/guide.json', 'selection': [1, 2]},
            'expected': expected,
            'actual': actual,
            'downstream_expected': expected_visitor,
            'downstream_actual': visitor,
            'code_paths': ['guide/audition/selection.py', 'guide/review/worklist.py',
                           'guide/release/publish.py', 'guide/release/reader.py'],
            'oracle': '手算 R-B 的源秒 1、2 与 R-A 的源秒 0、1，只替换试听秒 1',
        }, ensure_ascii=False))


def run_merge_demo():
    """用隔离临时库演示三稿从顺序环冲突处置到试听、发行与原号领稿的全过程。"""
    sample = json.loads(MERGE_SAMPLE_FILE.read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='oral-history-merge-') as directory:
        database = Path(directory) / 'merge.sqlite3'
        with closing(connect_database(database)) as connection:
            initialize_database(connection)
            info = seed(connection, sample)
            guide = info['guide']
            labels = info['occurrences']
            P, Q, R, S, T = (labels[key] for key in 'PQRST')
            print(f'{guide}：底稿 {info["base"]}、左稿 {info["left"]}、右稿 {info["right"]}')
            print('引用号 P、Q、R、S、T =', json.dumps(labels, ensure_ascii=False))
            # 先从左稿发行一份访客稿，再把左稿试听 [5,6) 的「街」登记为待核。
            left_issue = issue(connection, guide, info['left'])
            left_page = open_audition(connection, guide, info['left'])
            mark(connection, {'page_id': str(left_page.context.id), 'start': '5', 'end': '6'})
            print(f'左稿先发行，发布号 {left_issue.id}：'
                  f'{[line.text for line in read(connection, left_issue.id).subtitles]}')

            preview = open_merge(connection, guide, info['base'], info['left'], info['right'])
            cycle = sorted(
                (requirement.before, requirement.after, requirement.sources)
                for requirement in preview.requirements if requirement.key in preview.cyclic_keys
            )
            print('顺序环上的先后要求（含出处）：')
            for before, after, sources in cycle:
                print(f'  引用 {before} 在引用 {after} 前，出处：{"、".join(sources)}')
            try:
                freeze_merge(connection, preview.session.id)
            except MergeConflict as error:
                print(f'未确认环处置时冻结被拒：{error}')

            # 第一种处置：只放弃 R 在 Q 前；环外要求继续生效，S、T 在三项之后。
            decided = update_dispositions(connection, preview.session.id, {}, [(R, Q)])
            print('确认放弃 R 在 Q 前后的合稿次序（引用号）：', list(decided.order))
            frozen = freeze_merge(connection, decided.session.id)
            audition = open_audition(connection, guide, frozen.id)
            audition_text = [row.text for row in audition.rows]
            print(f'合稿修订 {frozen.id} 试听原字：{audition_text}')
            provenance = merge_provenance(connection, guide, frozen.id)
            print('三稿出处：', json.dumps(provenance, ensure_ascii=False))
            merged_issue = issue(connection, guide, frozen.id)
            merged_visitor = [line.text for line in read(connection, merged_issue.id).subtitles]
            left_visitor = [line.text for line in read(connection, left_issue.id).subtitles]
            print(f'合稿新发行，发布号 {merged_issue.id}：{merged_visitor}')
            print(f'旧发布号 {left_issue.id} 仍领取原左稿：{left_visitor}')
            expected_audition = ['船', '岸', '风', '灯', '街', '门']
            expected_merged = ['船', '岸', '风', '灯', '待核', '门']
            if audition_text != expected_audition or merged_visitor != expected_merged:
                raise RuntimeError(
                    f'合稿演示核对失败：试听 {audition_text!r}，新发行 {merged_visitor!r}')
            if left_visitor != ['船', '岸', '桥', '风', '灯', '街']:
                raise RuntimeError(f'旧发布号内容被改动：{left_visitor!r}')

        # 重开连接，按发布号与合稿号查回，验证冻结与存档不随连接结束而失效。
        with closing(connect_database(database)) as connection:
            reopened = read(connection, merged_issue.id)
            provenance_after = merge_provenance(connection, guide, frozen.id)
            if [line.text for line in reopened.subtitles] != expected_merged:
                raise RuntimeError('重开后合稿发布内容不一致')
            if provenance_after['base'] != info['base'] or provenance_after['left'] != info['left'] \
                    or provenance_after['right'] != info['right']:
                raise RuntimeError('重开后三稿出处不一致')
            print('重开连接后，合稿发布与三稿出处均可按号查回。')
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'merge_cycle_resolution',
            'input': {'fixture': 'samples/merge_cuts.json', 'dropped_requirement': [R, Q]},
            'expected': {'order': [Q, P, R, S, T], 'audition': expected_audition,
                         'merged_issue': expected_merged},
            'actual': {'order': list(decided.order), 'audition': audition_text,
                       'merged_issue': merged_visitor},
            'code_paths': ['guide/merge/content.py', 'guide/merge/ordering.py',
                           'guide/merge/workbench.py', 'guide/merge/page.py',
                           'guide/release/subtitles.py', 'guide/release/reader.py'],
            'oracle': '放弃环上 R 在 Q 前后，环外要求固定 S、T；S 的待核登记按原引用身份生效，旧发布号不变',
        }, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description='口述史展导览字幕工作台')
    commands = parser.add_subparsers(dest='command', required=True)
    initialize = commands.add_parser('init', help='登记有限的样例来件和剪辑')
    initialize.add_argument('--db', type=Path, default=Path('guide.sqlite3'))
    server = commands.add_parser('serve', help='启动本机浏览器入口')
    server.add_argument('--db', type=Path, default=Path('guide.sqlite3'))
    server.add_argument('--port', type=int, default=8765)
    commands.add_parser('demo', help='用独立临时库演示核对、发行和查稿')
    commands.add_parser('merge-demo', help='用独立临时库演示三稿合稿冲突处置、试听与领稿')
    args = parser.parse_args()
    if args.command == 'init':
        with closing(connect_database(args.db)) as connection:
            revision = initialize_samples(connection)
        print(f'{revision.guide_id} · 当前修订 {revision.id}')
    elif args.command == 'serve':
        serve(args.db, args.port)
    elif args.command == 'merge-demo':
        run_merge_demo()
    else:
        run_demo()
        run_merge_demo()


if __name__ == '__main__':
    main()

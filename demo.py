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
from guide.release.publish import issue
from guide.release.reader import read
from guide.review.worklist import worklist
from guide.source.catalog import connect_database, write_transaction
from guide.source.register import ingest

SAMPLE_FILE = Path(__file__).resolve().parent / 'samples' / 'guide.json'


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


def main():
    parser = argparse.ArgumentParser(description='口述史展导览字幕工作台')
    commands = parser.add_subparsers(dest='command', required=True)
    initialize = commands.add_parser('init', help='登记有限的样例来件和剪辑')
    initialize.add_argument('--db', type=Path, default=Path('guide.sqlite3'))
    server = commands.add_parser('serve', help='启动本机浏览器入口')
    server.add_argument('--db', type=Path, default=Path('guide.sqlite3'))
    server.add_argument('--port', type=int, default=8765)
    commands.add_parser('demo', help='用独立临时库演示核对、发行和查稿')
    args = parser.parse_args()
    if args.command == 'init':
        with closing(connect_database(args.db)) as connection:
            revision = initialize_samples(connection)
        print(f'{revision.guide_id} · 当前修订 {revision.id}')
    elif args.command == 'serve':
        serve(args.db, args.port)
    else:
        run_demo()


if __name__ == '__main__':
    main()

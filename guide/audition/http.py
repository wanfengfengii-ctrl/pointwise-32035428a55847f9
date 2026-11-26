import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from guide.audition.forms import mark, render_mark_result
from guide.audition.page import open_audition, render_audition
from guide.audition.selection import InvalidSelection
from guide.audition.session import AuditionSessions
from guide.edit.repository import RevisionStore
from guide.edit.revision import GuideNotFound, RevisionNotFound, revise
from guide.edit.validate import InvalidCut
from guide.merge.page import render_merge_entry, render_provenance, render_workbench
from guide.merge.session import MergeSessions
from guide.merge.workbench import (
    MergeConflict, MergeSessionNotFound, freeze_merge, merge_provenance, open_merge, preview_merge,
    update_dispositions,
)
from guide.merge.ordering import OrderCycleError
from guide.release.archive import ReleaseArchive
from guide.release.presentation import render_visitor_guide
from guide.release.publish import issue
from guide.release.reader import IssueNotFound, read
from guide.review.ledger import MarkLedger
from guide.review.presentation import render_worklist
from guide.review.worklist import worklist
from guide.source.catalog import RecordingCatalog, connect_database, write_transaction
from guide.source.register import RecordingConflict, ingest
from guide.source.validate import InvalidRecording

STYLE_FILE = Path(__file__).resolve().parents[2] / 'static' / 'guide.css'
FORM_TYPE = 'application/x-www-form-urlencoded'


class BadRequest(ValueError):
    pass


def initialize_database(connection):
    with write_transaction(connection):
        for owner in (RecordingCatalog, RevisionStore, AuditionSessions, MarkLedger, ReleaseArchive,
                      MergeSessions):
            owner(connection).create_schema()


def _fields(encoded):
    try:
        pairs = parse_qsl(encoded, keep_blank_values=True, strict_parsing=True, errors='strict')
    except ValueError as error:
        raise BadRequest('参数编码无效') from error
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise BadRequest('同名参数不能重复提交')
    return fields


def _require(fields, *keys):
    if not isinstance(fields, dict) or set(fields) != set(keys):
        raise BadRequest('提交须包含这些字段：' + '、'.join(keys))
    return [fields[key] for key in keys]


def _identifier(raw):
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or len(raw) > 19:
        raise BadRequest('编号须为正整数')
    result = int(raw)
    if not 0 < result < 2**63:
        raise BadRequest('编号须为有效的正整数')
    return result


def _home(connection):
    links = []
    for guide_id, revision_id in RevisionStore(connection).current_guides():
        audition = escape(urlencode({'guide': guide_id, 'revision': revision_id}))
        review = escape(urlencode({'guide': guide_id}))
        links.append(f'<li><a href="/audition?{audition}">{escape(guide_id)} · 试听修订 {revision_id}</a>'
                     f' <a href="/worklist?{review}">核对清单</a></li>')
    guides = '<ul>' + ''.join(links) + '</ul>' if links else '<p>尚未建立导览剪辑。</p>'
    return (
        '<h1>口述史展导览字幕</h1>' + guides
        + render_merge_entry(RevisionStore(connection).current_guides())
        + '<form action="/visitor" method="get"><label>发布号 '
        '<input type="number" name="issue" min="1" step="1" required></label>'
        '<button type="submit">查访客稿</button></form>'
    )


class GuideRequestHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, database, **kwargs):
        self.database = database
        super().__init__(*args, **kwargs)

    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)

    def _dispatch(self, route):
        try:
            url = urlsplit(self.path)
        except ValueError:
            self._json(400, {'error': '请求地址无效'})
            return
        wants_html = url.path in {'/', '/audition', '/marks', '/worklist', '/visitor',
                                  '/merge/preview', '/merge/decision', '/merge/freeze',
                                  '/merge/provenance'}
        wants_html = wants_html or (url.path == '/issues' and self.headers.get_content_type() == FORM_TYPE)
        try:
            with closing(connect_database(self.database)) as connection:
                route(connection, url.path, _fields(url.query))
        except (GuideNotFound, RevisionNotFound, IssueNotFound, MergeSessionNotFound) as error:
            self._error(404, str(error), wants_html)
        except RecordingConflict as error:
            self._error(409, str(error), wants_html)
        except InvalidSelection as error:
            self._html(400, '未登记待核', render_mark_result(error=str(error)))
        except (InvalidRecording, InvalidCut, BadRequest, json.JSONDecodeError,
                UnicodeDecodeError, MergeConflict, OrderCycleError) as error:
            self._error(400, str(error), wants_html)
        except sqlite3.Error:
            self._error(500, '存储操作未完成', wants_html)

    def _get(self, connection, path, query):
        if path == '/':
            self._html(200, '口述史展导览字幕', _home(connection))
        elif path == '/style.css':
            self._send(200, 'text/css; charset=utf-8', STYLE_FILE.read_bytes())
        elif path == '/recordings':
            self._json(200, {'recording_ids': RecordingCatalog(connection).ids()})
        elif path == '/revisions':
            guide_id, = _require(query, 'guide')
            store = RevisionStore(connection)
            with write_transaction(connection):
                head = store.current_id(guide_id)
                if head is None:
                    raise GuideNotFound('未找到导览')
                ids = store.ids(guide_id)
            self._json(200, {'current': head, 'revisions': ids})
        elif path == '/audition':
            guide_id, revision = _require(query, 'guide', 'revision')
            self._html(200, '试听核对', render_audition(open_audition(connection, guide_id, _identifier(revision))))
        elif path == '/worklist':
            guide_id, = _require(query, 'guide')
            self._html(200, '待核清单', render_worklist(guide_id, worklist(connection, guide_id)))
        elif path == '/visitor':
            number, = _require(query, 'issue')
            self._html(200, '展厅访客字幕', render_visitor_guide(read(connection, _identifier(number))))
        elif path == '/merge/provenance':
            guide_id, revision = _require(query, 'guide', 'revision')
            provenance = merge_provenance(connection, guide_id, _identifier(revision))
            if provenance is None:
                raise RevisionNotFound('该修订不是冻结合稿，查不到三稿出处')
            self._html(200, '合稿三稿出处', render_provenance(guide_id, provenance))
        else:
            self._json(404, {'error': '未找到请求入口'})

    def _post(self, connection, path, query):
        if query:
            raise BadRequest('提交参数须位于请求正文')
        if path == '/recordings':
            arguments = _require(self._json_body(), 'recording_id', 'accession', 'duration', 'subtitles')
            recording = ingest(connection, *arguments)
            self._json(200, {'recording_id': recording.id, 'accession': recording.accession, 'duration': recording.duration})
        elif path == '/revisions':
            arguments = _require(self._json_body(), 'guide', 'base_revision', 'occurrences')
            self._json(201, asdict(revise(connection, *arguments)))
        elif path == '/marks':
            record = mark(connection, self._form_body())
            self._html(201, '已登记待核', render_mark_result(record))
        elif path == '/issues':
            self._publish(connection)
        elif path in ('/merge/preview', '/merge/decision', '/merge/freeze'):
            self._merge(connection, path)
        else:
            self._json(404, {'error': '未找到请求入口'})

    def _merge(self, connection, path):
        form = self._form_body()
        if path == '/merge/preview':
            guide_id, base, left, right = _require(form, 'guide', 'base_revision',
                                                    'left_revision', 'right_revision')
            preview = open_merge(connection, guide_id, _identifier(base), _identifier(left), _identifier(right))
            self._html(200, '合稿预览', render_workbench(preview))
            return
        session_id = form.get('session_id')
        if not isinstance(session_id, str):
            raise BadRequest('缺少合稿审阅会话号')
        session = _identifier(session_id)
        if path == '/merge/freeze':
            if set(form) != {'session_id'}:
                raise BadRequest('冻结只受理审阅会话号')
            frozen = freeze_merge(connection, session)
            target = '/audition?' + urlencode({'guide': frozen.guide_id, 'revision': frozen.id})
            self._send(303, 'text/plain; charset=utf-8', b'', location=target)
            return
        resolutions, dropped = self._merge_dispositions(form)
        preview = update_dispositions(connection, session, resolutions, dropped)
        self._html(200, '合稿预览', render_workbench(preview))

    def _merge_dispositions(self, form):
        # 同一页面上的选侧单选框与环要求复选框各按前缀区分，会话号单独提取。
        resolutions = {}
        dropped = []
        for key, value in form.items():
            if key == 'session_id':
                continue
            if key.startswith('content_'):
                occurrence = _identifier(key.removeprefix('content_'))
                if value == '':
                    continue
                resolutions[occurrence] = value
            elif key.startswith('drop_'):
                if value != '1':
                    raise BadRequest('放弃要求的复选框取值无效')
                parts = key.removeprefix('drop_').split('_')
                if len(parts) != 2:
                    raise BadRequest('先后要求字段无效')
                dropped.append((_identifier(parts[0]), _identifier(parts[1])))
            else:
                raise BadRequest(f'未知合稿字段：{key}')
        return resolutions, dropped

    def _publish(self, connection):
        if self.headers.get_content_type() == FORM_TYPE:
            guide_id, revision = _require(self._form_body(), 'guide', 'revision')
            publication = issue(connection, guide_id, _identifier(revision))
            self._send(303, 'text/plain; charset=utf-8', b'', location=f'/visitor?issue={publication.id}')
            return
        guide_id, revision = _require(self._json_body(), 'guide', 'revision')
        publication = issue(connection, guide_id, revision)
        self._json(201, {'issue': publication.id, 'guide': publication.guide_id, 'revision': publication.revision_id})

    def _body(self, content_type):
        if self.headers.get_content_type() != content_type:
            raise BadRequest(f'请求正文须使用 {content_type}')
        try:
            length = int(self.headers.get('Content-Length', ''))
        except ValueError as error:
            raise BadRequest('需要有效的正文长度') from error
        if length < 0:
            raise BadRequest('正文长度不能为负数')
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise BadRequest('请求正文不完整')
        return raw.decode('utf-8')

    def _json_body(self):
        return json.loads(self._body('application/json'))

    def _form_body(self):
        return _fields(self._body(FORM_TYPE))

    def _error(self, status, message, wants_html):
        if wants_html:
            self._html(status, '请求未完成', f'<h1>请求未完成</h1><p role="alert">{escape(message)}</p>')
        else:
            self._json(status, {'error': message})

    def _html(self, status, title, content):
        body = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>{escape(title)}</title><link rel="stylesheet" href="/style.css"></head>'
                '<body><nav><a href="/">口述史展</a></nav>'
                f'<main>{content}</main></body></html>')
        self._send(status, 'text/html; charset=utf-8', body.encode('utf-8'))

    def _json(self, status, document):
        self._send(status, 'application/json; charset=utf-8', json.dumps(document, ensure_ascii=False).encode('utf-8'))

    def _send(self, status, content_type, body, *, location=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if location is not None:
            self.send_header('Location', location)
        self.end_headers()
        self.wfile.write(body)


def make_server(database, port=0):
    with closing(connect_database(database)) as connection:
        initialize_database(connection)
    handler = partial(GuideRequestHandler, database=database)
    return ThreadingHTTPServer(('127.0.0.1', port), handler)


def serve(database, port=8765):
    with make_server(database, port) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return

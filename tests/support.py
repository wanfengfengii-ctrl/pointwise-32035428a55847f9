import json
import unittest
from contextlib import closing
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from guide.audition.http import make_server
from guide.source.catalog import connect_database


@dataclass
class BrowserForm:
    action: str
    method: str
    fields: dict[str, str] = field(default_factory=dict)


class GuideDocument(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.forms = {}
        self.rows = []
        self.receipt = None
        self.publication = None
        self._form = None
        self._row = None
        self._text = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'form' and 'id' in attrs:
            self._form = BrowserForm(attrs['action'], attrs['method'].upper())
            self.forms[attrs['id']] = self._form
        elif tag == 'input' and self._form is not None and 'name' in attrs and 'disabled' not in attrs:
            self._form.fields[attrs['name']] = attrs.get('value', '')
        elif tag == 'tr' and any(name.startswith('data-') for name in attrs):
            self._row = attrs
            self.rows.append(attrs)
        elif tag == 'td' and self._row is not None and attrs.get('class') == 'text':
            self._text = []
        elif tag == 'section' and 'data-mark' in attrs:
            self.receipt = attrs
        elif tag == 'h1' and 'data-issue' in attrs:
            self.publication = attrs

    def handle_endtag(self, tag):
        if tag == 'form':
            self._form = None
        elif tag == 'tr':
            self._row = None
        elif tag == 'td' and self._text is not None:
            self._row['text'] = ''.join(self._text)
            self._text = None

    def handle_data(self, text):
        if self._text is not None:
            self._text.append(text)


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id,
        'input': inputs,
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': code_paths,
        'oracle': oracle,
    }, ensure_ascii=False))


class GuideHTTPTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='oral-history-test-')
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / 'guide.sqlite3'
        self.server = None
        self.start_server()
        self.addCleanup(self.stop_server)

    def start_server(self):
        self.server = make_server(self.database)
        self.base_url = f'http://127.0.0.1:{self.server.server_port}'
        self.server_thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self.server_thread.start()

    def stop_server(self):
        if self.server is None:
            return
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=5)
        self.assertFalse(self.server_thread.is_alive(), '测试 HTTP 服务未退出')
        self.server = None

    def restart(self):
        self.stop_server()
        self.start_server()

    def db(self):
        return closing(connect_database(self.database))

    def request(self, method, path, *, document=None, form=None):
        data = None
        headers = {}
        if document is not None:
            data = json.dumps(document, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        if form is not None:
            data = urlencode(form).encode('ascii')
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        request = Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            body = response.read().decode('utf-8')
            if response.headers.get_content_type() == 'application/json':
                body = json.loads(body)
            return response.status, body

    def expect(self, status, method, path, **parameters):
        actual, body = self.request(method, path, **parameters)
        self.assertEqual(actual, status, body)
        return body

    def intake(self, recording_id, accession, duration, subtitles, status=200):
        return self.expect(status, 'POST', '/recordings', document={
            'recording_id': recording_id, 'accession': accession, 'duration': duration, 'subtitles': subtitles,
        })

    def cut(self, guide_id, occurrences, base=None, status=201):
        return self.expect(status, 'POST', '/revisions', document={
            'guide': guide_id, 'base_revision': base, 'occurrences': occurrences,
        })

    def ordinary_cut(self):
        self.intake('R-A', 'A-01', 4, {'0': '桥', '1': '风', '3': '灯'})
        self.intake('R-B', 'B-01', 3, {'0': '渡', '1': '船', '2': '岸'})
        return self.cut('河岸', [{'recording_id': 'R-B', 'pieces': [[1, 3]]},
                               {'recording_id': 'R-A', 'pieces': [[0, 2]]}])

    def audition(self, guide_id, revision_id):
        query = urlencode({'guide': guide_id, 'revision': revision_id})
        return GuideDocument(self.expect(200, 'GET', '/audition?' + query))

    def submit(self, page, start, end, *, status=201, page_id=None):
        form = page.forms['mark-form']
        fields = dict(form.fields)
        self.assertEqual(set(fields), {'page_id', 'start', 'end'})
        fields.update(start=str(start), end=str(end))
        if page_id is not None:
            fields['page_id'] = str(page_id)
        return self.expect(status, form.method, form.action, form=fields)

    def worklist(self, guide_id):
        path = '/worklist?' + urlencode({'guide': guide_id})
        return GuideDocument(self.expect(200, 'GET', path))

    def revisions(self, guide_id):
        return self.expect(200, 'GET', '/revisions?' + urlencode({'guide': guide_id}))

    def publish(self, guide_id, revision_id, status=201):
        return self.expect(status, 'POST', '/issues', document={'guide': guide_id, 'revision': revision_id})

    def visitor(self, issue_id):
        body = self.expect(200, 'GET', f'/visitor?issue={issue_id}')
        return GuideDocument(body)

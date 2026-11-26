from dataclasses import dataclass
from html import escape
from urllib.parse import urlencode

from guide.audition.forms import render_mark_form
from guide.audition.session import AuditionSessions, PageContext
from guide.edit.revision import read_revision
from guide.source.catalog import RecordingCatalog
from guide.source.transcript import slice_transcript


@dataclass(frozen=True)
class AuditionSecond:
    second: int
    occurrence_id: int
    recording_id: str
    accession: str
    source_second: int
    text: str


@dataclass(frozen=True)
class AuditionPage:
    context: PageContext
    duration: int
    rows: tuple[AuditionSecond, ...]


def open_audition(connection, guide_id, revision_id):
    revision = read_revision(connection, guide_id, revision_id)
    catalog = RecordingCatalog(connection)
    recordings = {}
    rows = []
    for span in revision.timeline:
        if span.recording_id not in recordings:
            recordings[span.recording_id] = catalog.get(span.recording_id)
        recording = recordings[span.recording_id]
        for offset, line in enumerate(slice_transcript(recording, span.source_start, span.source_end)):
            rows.append(AuditionSecond(span.guide_start + offset, span.occurrence_id, span.recording_id,
                                       recording.accession, line.second, line.text))
    context = AuditionSessions(connection).open(guide_id, revision_id)
    return AuditionPage(context, revision.duration, tuple(rows))


def render_audition(page):
    context = page.context
    guide = escape(context.guide_id)
    worklist_query = escape(urlencode({'guide': context.guide_id}))
    rows = ''.join(_render_second(row) for row in page.rows)
    if not rows:
        rows = '<tr><td colspan="4">这份剪辑没有可试听片段。</td></tr>'
    return (
        f'<h1>{guide} · 试听核对</h1><p>剪辑修订 {context.revision_id} · {page.duration} 秒</p>'
        '<table><caption>试听字幕与出处</caption><thead><tr>'
        '<th scope="col">导览秒</th><th scope="col">原字幕</th><th scope="col">来源</th><th scope="col">引用</th>'
        f'</tr></thead><tbody>{rows}</tbody></table>'
        f'{render_mark_form(context, page.duration)}'
        f'<p><a href="/worklist?{worklist_query}">查看核对清单</a></p>'
        '<form id="issue-form" action="/issues" method="post">'
        f'<input type="hidden" name="guide" value="{guide}">'
        f'<input type="hidden" name="revision" value="{context.revision_id}">'
        '<button type="submit">发行这份剪辑</button></form>'
    )


def _render_second(row):
    recording = escape(row.recording_id)
    accession = escape(row.accession)
    return (
        f'<tr data-guide-second="{row.second}" data-occurrence="{row.occurrence_id}"'
        f' data-recording="{recording}" data-accession="{accession}" data-source-second="{row.source_second}">'
        f'<td>{row.second}</td><td class="text">{escape(row.text)}</td>'
        f'<td>{recording} · {accession} · {row.source_second} 秒</td><td>{row.occurrence_id}</td></tr>'
    )

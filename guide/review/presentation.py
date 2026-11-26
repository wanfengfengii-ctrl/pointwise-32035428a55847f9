from html import escape

from guide.review.worklist import WorklistItem


def render_worklist(guide_id, items: tuple[WorklistItem, ...]):
    heading = f'<h1>{escape(guide_id)} · 待核清单</h1>'
    if not items:
        return heading + '<p>暂无待核登记。</p>'
    rows = ''.join(_render_source_second(item, line) for item in items for line in item.subtitles)
    return (
        heading + '<table><caption>正式登记与原录音出处</caption><thead><tr>'
        '<th scope="col">登记</th><th scope="col">试听选区</th><th scope="col">原录音</th>'
        '<th scope="col">原字幕</th></tr></thead>'
        f'<tbody>{rows}</tbody></table>'
    )


def _render_source_second(item, line):
    coverage = item.coverage
    recording = escape(coverage.recording_id)
    accession = escape(item.accession)
    return (
        f'<tr data-mark="{item.mark_id}" data-page="{item.page_id}" data-revision="{item.revision_id}"'
        f' data-start="{item.selection_start}" data-end="{item.selection_end}"'
        f' data-occurrence="{coverage.occurrence_id}" data-recording="{recording}"'
        f' data-accession="{accession}" data-source-second="{line.second}">'
        f'<td>{item.mark_id}</td><td>修订 {item.revision_id} · [{item.selection_start}, {item.selection_end})</td>'
        f'<td>{recording} · {accession} · 引用 {coverage.occurrence_id} · {line.second} 秒</td>'
        f'<td class="text">{escape(line.text)}</td></tr>'
    )

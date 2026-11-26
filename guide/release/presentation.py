from html import escape

from guide.release.archive import PublishedGuide


def render_visitor_guide(publication: PublishedGuide):
    rows = ''.join(
        f'<tr data-guide-second="{line.second}"><th scope="row">{line.second}</th>'
        f'<td class="text">{escape(line.text)}</td></tr>'
        for line in publication.subtitles
    )
    if not rows:
        rows = '<tr><td colspan="2">本次发行无字幕。</td></tr>'
    return (
        f'<h1 data-issue="{publication.id}" data-revision="{publication.revision_id}">'
        f'{escape(publication.guide_id)} · 访客字幕</h1>'
        f'<p>发布号 {publication.id} · 剪辑修订 {publication.revision_id}</p>'
        '<table><caption>展厅导览稿</caption><thead><tr><th scope="col">导览秒</th>'
        f'<th scope="col">字幕</th></tr></thead><tbody>{rows}</tbody></table>'
    )

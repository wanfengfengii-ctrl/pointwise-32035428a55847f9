"""合稿工作台的浏览器页面。"""
from html import escape
from urllib.parse import urlencode

from guide.merge.content import (
    CONFLICT_DELETE_CHANGE, SIDE_DELETE, SIDE_LEFT, SIDE_RIGHT,
)
from guide.merge.workbench import STATE_LABELS, MergePreview

SOURCE_LABELS = {'base': '底稿', 'left': '左稿', 'right': '右稿'}


def _pieces_text(pieces):
    if pieces is None:
        return '—（移出本稿）'
    if not pieces:
        return '空片段（保留身份不播放）'
    return '、'.join(f'[{piece.start},{piece.end})' for piece in pieces)


def _render_content_row(entry):
    state_label = STATE_LABELS[entry.state]
    cells = (
        f'<td>{entry.occurrence_id}</td>'
        f'<td>{escape(_pieces_text(entry.base_pieces))}</td>'
        f'<td>{escape(_pieces_text(entry.left_pieces))}</td>'
        f'<td>{escape(_pieces_text(entry.right_pieces))}</td>'
        f'<td data-state="{escape(entry.state)}">{escape(state_label)}</td>'
    )
    if not entry.needs_resolution:
        return f'<tr data-occurrence="{entry.occurrence_id}" data-state="{escape(entry.state)}">{cells}<td></td></tr>'
    field = ['<select name="content_%d" required>' % entry.occurrence_id,
             '<option value=""%s>请选择处置</option>' % (' selected' if not entry.resolution else '')]
    options = []
    if entry.state == CONFLICT_DELETE_CHANGE:
        if entry.left_pieces is not None:
            options.append((SIDE_LEFT, f'采用左稿：{_pieces_text(entry.left_pieces)}'))
        if entry.right_pieces is not None:
            options.append((SIDE_RIGHT, f'采用右稿：{_pieces_text(entry.right_pieces)}'))
        options.append((SIDE_DELETE, '采用删除，移出合稿'))
    else:
        options = [(SIDE_LEFT, f'采用左稿：{_pieces_text(entry.left_pieces)}'),
                   (SIDE_RIGHT, f'采用右稿：{_pieces_text(entry.right_pieces)}')]
    for value, label in options:
        selected = ' selected' if entry.resolution == value else ''
        field.append(f'<option value="{value}"{selected}>{escape(label)}</option>')
    field.append('</select>')
    action = '<td class="choice">' + ''.join(field) + '</td>'
    return f'<tr data-occurrence="{entry.occurrence_id}" data-state="{escape(entry.state)}" ' \
           f'data-resolution="{escape(entry.resolution or "")}">{cells}{action}</tr>'


def _render_requirement(requirement, preview):
    sources = '、'.join(SOURCE_LABELS[source] for source in requirement.sources)
    on_cycle = requirement.key in preview.cyclic_keys
    dropped = requirement.key in set(preview.session.dropped_edges)
    status = '已放弃' if dropped else ('顺序环上，可放弃' if on_cycle else '环外要求，继续生效')
    checkbox = ''
    if on_cycle:
        checkbox = (f'<label><input type="checkbox" name="drop_{requirement.before}_{requirement.after}" '
                    f'value="1"{" checked" if dropped else ""}>确认放弃这条要求</label>')
    return (
        f'<tr data-before="{requirement.before}" data-after="{requirement.after}" '
        f'data-sources="{escape(",".join(requirement.sources))}" data-cyclic="{str(on_cycle).lower()}" '
        f'data-dropped="{str(dropped).lower()}">'
        f'<td>引用 {requirement.before} 在引用 {requirement.after} 前</td>'
        f'<td>{escape(sources)}</td><td>{escape(status)}</td><td>{checkbox}</td></tr>'
    )


def render_workbench(preview: MergePreview):
    session = preview.session
    heading = (
        f'<h1>合稿工作台 · {escape(preview.guide_id)}</h1>'
        f'<p data-session="{session.id}">审阅会话 {session.id}：底稿 {session.base_revision}、'
        f'左稿 {session.left_revision}、右稿 {session.right_revision}。'
        '预览不会改动当前稿与冻结修订列表。</p>'
    )
    content_rows = ''.join(_render_content_row(entry) for entry in preview.entries)
    content_table = (
        '<table><caption>引用片段三方对照与冲突选侧</caption><thead><tr>'
        '<th scope="col">原引用号</th><th scope="col">底稿片段</th><th scope="col">左稿片段</th>'
        '<th scope="col">右稿片段</th><th scope="col">合并判定</th><th scope="col">编辑处置</th>'
        f'</tr></thead><tbody>{content_rows}</tbody></table>'
    )
    requirement_rows = ''.join(_render_requirement(item, preview) for item in preview.requirements)
    if not requirement_rows:
        requirement_rows = '<tr><td colspan="4">留存引用之间没有先后要求，按引用号排序。</td></tr>'
    order_table = (
        '<table><caption>先后要求与顺序环处置（出处可追溯到稿号）</caption><thead><tr>'
        '<th scope="col">先后要求</th><th scope="col">出处</th><th scope="col">状态</th>'
        f'<th scope="col">逐条确认</th></tr></thead><tbody>{requirement_rows}</tbody></table>'
    )
    if preview.order is not None:
        order_text = '、'.join(str(identifier) for identifier in preview.order)
        order_block = f'<p data-final-order="{escape(order_text)}">合稿播放次序：{escape(order_text)}</p>'
    else:
        order_block = (f'<p role="alert" data-order-error>{escape(preview.order_error or "先后要求仍成环")}，'
                       '请在下方逐条确认放弃环上要求。</p>')
    alerts = []
    if preview.has_conflict or not preview.content_complete:
        alerts.append('<p role="alert">仍有引用冲突未选侧，未确认前无法冻结。</p>')
    if preview.order is None:
        alerts.append('<p role="alert">顺序环未处理完，未确认前无法冻结。</p>')
    disabled = '' if preview.can_freeze else ' disabled'
    forms = (
        '<form id="merge-decision-form" action="/merge/decision" method="post">'
        f'<input type="hidden" name="session_id" value="{session.id}">'
        '<button type="submit">重新计算合稿预览</button></form>'
        '<form id="merge-freeze-form" action="/merge/freeze" method="post">'
        f'<input type="hidden" name="session_id" value="{session.id}">'
        f'<button type="submit"{disabled}>冻结合稿并打开试听</button></form>'
    )
    provenance_query = escape(urlencode({'guide': preview.guide_id, 'revision': session.base_revision}))
    nav = f'<p><a href="/worklist?{provenance_query}">查看本导览核对清单</a></p>'
    return heading + content_table + order_table + order_block + ''.join(alerts) + forms + nav


def render_merge_entry(guides):
    options = ''.join(
        f'<option value="{escape(guide_id)}">{escape(guide_id)}（当前修订 {revision_id}）</option>'
        for guide_id, revision_id in guides
    )
    if not options:
        options = '<option value="">尚无导览</option>'
    return (
        '<section id="merge-entry"><h2>导览双稿合并</h2>'
        '<form id="merge-open-form" action="/merge/preview" method="post">'
        f'<label>导览 <select name="guide" required>{options}</select></label>'
        '<label>底稿修订 <input type="number" name="base_revision" min="1" step="1" required></label>'
        '<label>左稿修订 <input type="number" name="left_revision" min="1" step="1" required></label>'
        '<label>右稿修订 <input type="number" name="right_revision" min="1" step="1" required></label>'
        '<button type="submit">打开合稿预览</button></form></section>'
    )


def render_provenance(guide_id, provenance):
    return (
        f'<h1 data-merge-revision="{provenance["merge_revision"]}">{escape(guide_id)} · 合稿三稿出处</h1>'
        '<table><caption>冻结合稿的来源修订</caption><tbody>'
        f'<tr><th scope="row">合稿修订</th><td>{provenance["merge_revision"]}</td></tr>'
        f'<tr><th scope="row">底稿</th><td>{provenance["base"]}</td></tr>'
        f'<tr><th scope="row">左稿</th><td>{provenance["left"]}</td></tr>'
        f'<tr><th scope="row">右稿</th><td>{provenance["right"]}</td></tr>'
        f'<tr><th scope="row">审阅会话</th><td>{provenance["session"]}</td></tr>'
        '</tbody></table>'
    )

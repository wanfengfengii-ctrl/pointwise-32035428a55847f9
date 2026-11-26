import re
from html import escape
from urllib.parse import urlencode

from guide.audition.selection import InvalidSelection, Selection, locate_selection
from guide.audition.session import AuditionSessions, PageContext
from guide.edit.revision import read_revision
from guide.review.register import register_mark


def render_mark_form(context: PageContext, duration: int):
    defaults = ' value="0"' if duration else ''
    end_default = ' value="1"' if duration else ''
    disabled = '' if duration else ' disabled'
    return (
        '<form id="mark-form" action="/marks" method="post">'
        f'<input type="hidden" name="page_id" value="{context.id}">'
        f'<label>开始秒 <input type="number" name="start" min="0" max="{max(0, duration - 1)}"'
        f' step="1"{defaults} required></label>'
        f'<label>结束秒（不含） <input type="number" name="end" min="1" max="{duration}"'
        f' step="1"{end_default} required></label>'
        f'<button type="submit"{disabled}>登记待核</button></form>'
    )


def _form_integer(form, key):
    value = form[key]
    if not isinstance(value, str) or re.fullmatch(r'-?[0-9]+', value) is None:
        raise InvalidSelection('页号及区间须为整数')
    try:
        return int(value)
    except ValueError as error:
        raise InvalidSelection('提交的整数超出支持范围') from error


def mark(connection, form):
    if set(form) != {'page_id', 'start', 'end'}:
        raise InvalidSelection('提交须包含试听页号、开始秒和结束秒')
    page_id = _form_integer(form, 'page_id')
    context = AuditionSessions(connection).get(page_id) if 0 < page_id < 2**63 else None
    if context is None:
        raise InvalidSelection('无法找到这张试听页')
    selection = Selection(_form_integer(form, 'start'), _form_integer(form, 'end'))
    revision = read_revision(connection, context.guide_id, context.revision_id)
    coverage = locate_selection(revision.timeline, selection)
    return register_mark(connection, guide_id=context.guide_id, page_id=context.id, revision_id=revision.id,
                         start=selection.start, end=selection.end, coverage=coverage)


def render_mark_result(record=None, *, error=None):
    if error is not None:
        return f'<h1>未登记待核</h1><p role="alert">{escape(error)}</p>'
    query = escape(urlencode({'guide': record.guide_id}))
    return (
        f'<section data-mark="{record.id}" data-page="{record.page_id}" data-revision="{record.revision_id}">'
        '<h1>已登记待核</h1>'
        f'<p>登记号 {record.id}，试听秒 [{record.start}, {record.end})。</p>'
        f'<a href="/worklist?{query}">打开核对清单</a></section>'
    )

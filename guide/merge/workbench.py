"""合稿工作台服务：预览、处置更新与冻结合稿。

每次操作都从三份冻结修订重新推导，确保确认只对审阅时的同一组稿和相应处置生效；
预览期间不写入任何剪辑修订，当前稿与冻结修订列表保持原样。
"""
from dataclasses import dataclass

from guide.edit.repository import RevisionStore
from guide.edit.revision import read_revision
from guide.edit.validate import validate_cut
from guide.merge.content import (
    AUTO_BASE, AUTO_DELETE, AUTO_KEEP, CONFLICT_BOTH_CHANGE, CONFLICT_DELETE_CHANGE,
    MergeConflict, _allowed_sides, apply_content_resolutions, build_content_entries,
    retained_occurrences,
)
from guide.merge.ordering import (
    OrderCycleError, cyclic_edges, derive_requirements, topological_order,
    validate_dropped_requirements,
)
from guide.merge.session import MergeSession, MergeSessions, read_provenance
from guide.source.catalog import RecordingCatalog, write_transaction

STATE_LABELS = {
    AUTO_KEEP: '自动合入单侧改动',
    AUTO_BASE: '沿用底稿片段',
    AUTO_DELETE: '自动采用删除',
    CONFLICT_DELETE_CHANGE: '删除碰上改片段，须选侧',
    CONFLICT_BOTH_CHANGE: '两侧改为不同片段，须选侧',
}


class MergeSessionNotFound(LookupError):
    pass


def _with_saved_resolutions(entries, saved):
    """把会话内已保存的选侧贴回对应冲突条目；未知或失效的旧处置忽略，留待编辑重新确认。"""
    from guide.merge.content import ContentEntry
    updated = []
    for entry in entries:
        side = saved.get(entry.occurrence_id)
        if entry.needs_resolution and side is not None and side in _allowed_sides(entry):
            updated.append(ContentEntry(entry.occurrence_id, entry.base_pieces, entry.left_pieces,
                                        entry.right_pieces, entry.state, side, entry.origin))
        else:
            updated.append(entry)
    return tuple(updated)


@dataclass(frozen=True)
class MergePreview:
    session: MergeSession
    guide_id: str
    entries: tuple
    requirements: tuple
    cyclic_keys: frozenset
    retained_ids: tuple
    order: tuple | None
    merged_pieces: dict
    order_error: str | None = None
    content_complete: bool = True

    @property
    def has_conflict(self):
        return any(entry.needs_resolution and entry.resolution is None for entry in self.entries)

    @property
    def can_freeze(self):
        return self.content_complete and not self.has_conflict and self.order is not None


def _load_trio(connection, guide_id, base_id, left_id, right_id):
    base = read_revision(connection, guide_id, base_id)
    left = read_revision(connection, guide_id, left_id)
    right = read_revision(connection, guide_id, right_id)
    return base, left, right


def open_merge(connection, guide_id, base_id, left_id, right_id):
    """打开合稿预览并落一张仅含三稿身份的审阅会话；不改动当前稿与修订列表。"""
    base, left, right = _load_trio(connection, guide_id, base_id, left_id, right_id)
    # 构造时即校验三稿关系，不合法直接拒绝且不建会话。
    build_content_entries(base, left, right)
    with write_transaction(connection):
        session = MergeSessions(connection).open(guide_id, base_id, left_id, right_id)
    return preview_merge(connection, session.id)


def preview_merge(connection, session_id):
    session = MergeSessions(connection).get(session_id)
    if session is None:
        raise MergeSessionNotFound('未找到这份合稿审阅')
    base, left, right = _load_trio(
        connection, session.guide_id, session.base_revision, session.left_revision, session.right_revision
    )
    raw_entries = build_content_entries(base, left, right)
    entries = _with_saved_resolutions(raw_entries, session.content_resolutions)
    merged = retained_occurrences(entries, base, left, right)
    retained_ids = tuple(item.id for item in merged)
    requirements = derive_requirements(base, left, right, retained_ids)
    cyclic = cyclic_edges(requirements)
    order_error = None
    order = None
    try:
        dropped = validate_dropped_requirements(requirements, session.dropped_edges)
        order = tuple(topological_order(requirements, retained_ids, dropped))
    except OrderCycleError as error:
        order_error = str(error)
    merged_pieces = {item.id: item.pieces for item in merged}
    content_complete = all(not entry.needs_resolution or entry.resolution is not None for entry in entries)
    return MergePreview(session, session.guide_id, entries, requirements, frozenset(cyclic),
                        retained_ids, order, merged_pieces, order_error, content_complete)


def update_dispositions(connection, session_id, content_resolutions, dropped_edges):
    """保存编辑对冲突引用和环上先后要求的处置，再重新推导预览。"""
    sessions = MergeSessions(connection)
    session = sessions.get(session_id)
    if session is None:
        raise MergeSessionNotFound('未找到这份合稿审阅')
    if session.frozen_revision is not None:
        raise MergeConflict('这份审阅已冻结合稿，不能再改动处置')
    base, left, right = _load_trio(
        connection, session.guide_id, session.base_revision, session.left_revision, session.right_revision
    )
    raw_entries = build_content_entries(base, left, right)
    pending = {entry.occurrence_id for entry in raw_entries if entry.needs_resolution}
    if set(content_resolutions) != pending:
        raise MergeConflict('请对每一处冲突引用明确选侧，且处置不得指向范围外引用')
    entries = apply_content_resolutions(raw_entries, content_resolutions)
    merged = retained_occurrences(entries, base, left, right)
    requirements = derive_requirements(base, left, right, tuple(item.id for item in merged))
    # 环外或不在环上的放弃要求一律拒绝，当前稿和处置列表不变。
    validate_dropped_requirements(requirements, tuple(dropped_edges))
    normalized_edges = tuple(sorted(set(dropped_edges)))
    with write_transaction(connection):
        sessions.save_dispositions(session_id, dict(content_resolutions), normalized_edges)
    return preview_merge(connection, session_id)


def freeze_merge(connection, session_id):
    """按审阅会话冻结一份合稿修订，并保存三稿出处。"""
    sessions = MergeSessions(connection)
    session = sessions.get(session_id)
    if session is None:
        raise MergeSessionNotFound('未找到这份合稿审阅')
    if session.frozen_revision is not None:
        raise MergeConflict('这份审阅已冻结合稿')
    store = RevisionStore(connection)
    with write_transaction(connection):
        # 重新载入并完整复核，确认只适用于审阅时的同一组稿与相应处置。
        base, left, right = _load_trio(
            connection, session.guide_id, session.base_revision, session.left_revision, session.right_revision
        )
        entries = _with_saved_resolutions(build_content_entries(base, left, right),
                                          session.content_resolutions)
        if any(entry.needs_resolution and entry.resolution is None for entry in entries):
            raise MergeConflict('仍有冲突引用未选侧，无法冻结')
        merged = retained_occurrences(entries, base, left, right)
        requirements = derive_requirements(base, left, right, tuple(item.id for item in merged))
        try:
            dropped = validate_dropped_requirements(requirements, session.dropped_edges)
            order = topological_order(requirements, tuple(item.id for item in merged), dropped)
        except OrderCycleError as error:
            raise MergeConflict(str(error)) from error
        ordered = sorted(merged, key=lambda item: order.index(item.id))
        catalog = RecordingCatalog(connection)
        validate_cut(tuple(ordered), catalog)
        record = store.save(session.guide_id, base.id, tuple(ordered))
        merge_revision = record.id
        sessions.mark_frozen(session_id, merge_revision)
        sessions.record_provenance(merge_revision, session)
    return read_revision(connection, session.guide_id, merge_revision)


def merge_provenance(connection, guide_id, merge_revision):
    provenance = read_provenance(connection, guide_id, merge_revision)
    if provenance is None:
        return None
    return provenance

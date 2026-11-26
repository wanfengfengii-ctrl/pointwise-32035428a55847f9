"""三稿内容合并：底稿与左、右两份直接子稿的引用级三方比较。"""
from dataclasses import dataclass

from guide.edit.occurrence import Occurrence

# 自动合入（无需编辑处置）
AUTO_KEEP = 'auto_keep'          # 单侧改动或两侧一致改动
AUTO_BASE = 'auto_base'          # 两侧均未改，沿用底稿
AUTO_DELETE = 'auto_delete'      # 两侧同删，或一侧删除而另一侧保留原片段
# 需要编辑选侧的冲突
CONFLICT_DELETE_CHANGE = 'conflict_delete_change'   # 一侧删除，另一侧改片段
CONFLICT_BOTH_CHANGE = 'conflict_both_change'       # 两侧都改且片段不同

SIDE_LEFT = 'left'
SIDE_RIGHT = 'right'
SIDE_BASE = 'base'
SIDE_DELETE = 'delete'


class MergeConflict(ValueError):
    """三稿不构成可受理的合稿输入。"""


@dataclass(frozen=True)
class ContentEntry:
    occurrence_id: int
    base_pieces: tuple
    left_pieces: tuple | None      # None 表示该稿删除了此引用
    right_pieces: tuple | None
    state: str
    resolution: str | None         # None 表示尚未选侧
    origin: str                    # base / left / right

    @property
    def needs_resolution(self):
        return self.state in (CONFLICT_DELETE_CHANGE, CONFLICT_BOTH_CHANGE)

    def pieces_after(self, resolution=None):
        """按给定处置（缺省用已选处置）得到该引用最终保留的片段；删除返回 None。"""
        side = resolution if resolution is not None else self.resolution
        if self.state == CONFLICT_DELETE_CHANGE:
            if side == SIDE_DELETE:
                return None
            return self.left_pieces if side == SIDE_LEFT else self.right_pieces
        if self.state == CONFLICT_BOTH_CHANGE:
            if side == SIDE_LEFT:
                return self.left_pieces
            if side == SIDE_RIGHT:
                return self.right_pieces
            return None
        # 自动项
        if self.state == AUTO_DELETE:
            return None
        if self.state == AUTO_BASE:
            return self.base_pieces
        if self.left_pieces is not None and self.left_pieces != self.base_pieces:
            return self.left_pieces
        return self.right_pieces


def _pieces_map(revision):
    return {item.id: item.pieces for item in revision.occurrences}


def build_content_entries(base, left, right):
    _validate_trio(base, left, right)
    left_pieces = _pieces_map(left)
    right_pieces = _pieces_map(right)
    entries = []
    for occurrence in base.occurrences:
        identifier = occurrence.id
        in_left = identifier in left_pieces
        in_right = identifier in right_pieces
        lp = left_pieces.get(identifier)
        rp = right_pieces.get(identifier)
        base_pieces = occurrence.pieces
        left_changed = in_left and lp != base_pieces
        right_changed = in_right and rp != base_pieces
        if not in_left and not in_right:
            state = AUTO_DELETE
        elif not in_left or not in_right:
            # 一侧删除：另一侧改片段须选侧；另一侧保留原片段则自动采用删除。
            kept_pieces = rp if not in_left else lp
            state = CONFLICT_DELETE_CHANGE if kept_pieces != base_pieces else AUTO_DELETE
        elif left_changed and right_changed:
            state = AUTO_KEEP if lp == rp else CONFLICT_BOTH_CHANGE
        elif left_changed or right_changed:
            state = AUTO_KEEP
        else:
            state = AUTO_BASE
        entries.append(ContentEntry(identifier, base_pieces, lp, rp, state, None, SIDE_BASE))
    # 两支独立新增的引用都保留（即便录音与片段相同，身份也独立）。
    base_identifiers = {item.id for item in base.occurrences}
    for occurrence in left.occurrences:
        if occurrence.id not in base_identifiers:
            entries.append(ContentEntry(occurrence.id, (), occurrence.pieces, None,
                                        AUTO_KEEP, None, SIDE_LEFT))
    for occurrence in right.occurrences:
        if occurrence.id not in base_identifiers:
            entries.append(ContentEntry(occurrence.id, (), None, occurrence.pieces,
                                        AUTO_KEEP, None, SIDE_RIGHT))
    return tuple(entries)


def apply_content_resolutions(entries, resolutions):
    """返回应用选侧后的新条目元组；处置越界或选错侧时抛出 MergeConflict。"""
    updated = []
    chosen = dict(resolutions)
    for entry in entries:
        if not entry.needs_resolution:
            updated.append(entry)
            continue
        side = chosen.pop(entry.occurrence_id, None)
        if side not in _allowed_sides(entry):
            raise MergeConflict(f'引用 {entry.occurrence_id} 的处置不在可选范围内')
        updated.append(ContentEntry(entry.occurrence_id, entry.base_pieces, entry.left_pieces,
                                    entry.right_pieces, entry.state, side, entry.origin))
    if chosen:
        raise MergeConflict('处置指向了不在本次审阅范围内的引用')
    return tuple(updated)


def _allowed_sides(entry):
    if entry.state == CONFLICT_DELETE_CHANGE:
        sides = {SIDE_DELETE}
        if entry.left_pieces is not None:
            sides.add(SIDE_LEFT)
        if entry.right_pieces is not None:
            sides.add(SIDE_RIGHT)
        return sides
    return {SIDE_LEFT, SIDE_RIGHT}


def retained_occurrences(entries, base, left, right):
    """按内容处置组装合稿引用，沿用原引用身份、录音与复制出处。"""
    pool = {item.id: item for item in (*base.occurrences, *left.occurrences, *right.occurrences)}
    merged = []
    for entry in entries:
        pieces = entry.pieces_after()
        if pieces is None:
            continue
        original = pool[entry.occurrence_id]
        merged.append(Occurrence(original.id, original.recording_id, tuple(pieces), original.copied_from))
    return tuple(merged)


def _validate_trio(base, left, right):
    if left.id == right.id:
        raise MergeConflict('两份子稿必须不同')
    if left.guide_id != base.guide_id or right.guide_id != base.guide_id:
        raise MergeConflict('三份稿须属于同一导览')
    if left.base_revision != base.id or right.base_revision != base.id:
        raise MergeConflict('左右两稿都须由所选冻结底稿直接剪出')
    base_identifiers = {item.id for item in base.occurrences}
    # 子稿新增身份由编号表全局分配，不可能跨稿相撞；相撞即说明身份无法追溯。
    left_new = [item.id for item in left.occurrences if item.id not in base_identifiers]
    right_new = [item.id for item in right.occurrences if item.id not in base_identifiers]
    if set(left_new) & set(right_new):
        raise MergeConflict('子稿引用身份无法追溯到底稿或本稿新增')

from guide.edit.occurrence import SourcePiece
from guide.source.catalog import RecordingCatalog


class InvalidCut(ValueError):
    pass


def validate_guide_id(guide_id):
    if not isinstance(guide_id, str) or not guide_id.strip():
        raise InvalidCut('导览号不能为空')
    try:
        guide_id.encode('utf-8')
    except UnicodeEncodeError as error:
        raise InvalidCut('导览号包含无效文字') from error


def parse_pieces(raw):
    if not isinstance(raw, (list, tuple)):
        raise InvalidCut('保留片段须为区间列表')
    pieces = []
    for pair in raw:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise InvalidCut('每个片段须给出开始秒和结束秒')
        start, end = pair
        if type(start) is not int or type(end) is not int:
            raise InvalidCut('片段边界须为整数秒')
        pieces.append(SourcePiece(start, end))
    return tuple(pieces)


def validate_cut(occurrences, catalog: RecordingCatalog):
    seen = set()
    for occurrence in occurrences:
        if occurrence.id in seen:
            raise InvalidCut('同一引用身份在一版中只能使用一次')
        seen.add(occurrence.id)
        duration = catalog.duration(occurrence.recording_id)
        if duration is None:
            raise InvalidCut(f'未知录音 {occurrence.recording_id}')
        # 仅在校验时按源刻度排序，剪辑所给的次序仍决定播放次序。
        previous_end = 0
        for piece in sorted(occurrence.pieces, key=lambda piece: piece.start):
            if not 0 <= piece.start < piece.end <= duration:
                raise InvalidCut('保留片段越界或为空')
            if piece.start < previous_end:
                raise InvalidCut('同一次引用内的保留片段重叠')
            previous_end = piece.end

from dataclasses import dataclass

from guide.edit.timeline import TimelineSpan
from guide.review.coverage import SourceCoverage


@dataclass(frozen=True)
class Selection:
    start: int
    end: int


class InvalidSelection(ValueError):
    pass


def validate_selection(selection: Selection, duration: int):
    if type(selection.start) is not int or type(selection.end) is not int:
        raise InvalidSelection('请选择整数秒')
    if not 0 <= selection.start < selection.end <= duration:
        raise InvalidSelection(f'请选择 [0,{duration}) 内的非空区间')


def locate_selection(timeline: tuple[TimelineSpan, ...], selection: Selection):
    duration = timeline[-1].guide_end if timeline else 0
    validate_selection(selection, duration)
    coverage = []
    for span in timeline:
        start = max(span.guide_start, selection.start)
        end = min(span.guide_end, selection.end)
        if start < end:
            offset = span.source_start - span.guide_start
            coverage.append(SourceCoverage(span.occurrence_id, span.recording_id, start + offset, end + offset))
    return tuple(coverage)

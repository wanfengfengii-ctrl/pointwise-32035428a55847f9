from dataclasses import dataclass


@dataclass(frozen=True)
class TimelineSpan:
    guide_start: int
    guide_end: int
    occurrence_id: int
    recording_id: str
    source_start: int
    source_end: int


def build_timeline(occurrences):
    spans = []
    position = 0
    for occurrence in occurrences:
        for piece in occurrence.pieces:
            end = position + piece.end - piece.start
            spans.append(TimelineSpan(position, end, occurrence.id, occurrence.recording_id, piece.start, piece.end))
            position = end
    return tuple(spans)

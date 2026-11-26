from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from guide.source.catalog import Recording


@dataclass(frozen=True)
class SubtitleSecond:
    second: int
    text: str


def slice_transcript(recording: 'Recording', start: int, end: int) -> tuple[SubtitleSecond, ...]:
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= recording.duration:
        raise ValueError('原录音区间无效')
    written = {line.second: line.text for line in recording.subtitles}
    return tuple(SubtitleSecond(second, written.get(second, '')) for second in range(start, end))

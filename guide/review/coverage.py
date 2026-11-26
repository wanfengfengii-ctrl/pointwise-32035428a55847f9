from dataclasses import dataclass


@dataclass(frozen=True)
class SourceCoverage:
    occurrence_id: int
    recording_id: str
    start: int
    end: int


def covers_second(coverage, occurrence_id, recording_id, second):
    return (
        coverage.occurrence_id == occurrence_id
        and coverage.recording_id == recording_id
        and coverage.start <= second < coverage.end
    )

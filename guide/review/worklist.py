from dataclasses import dataclass

from guide.edit.revision import GuideNotFound, guide_exists
from guide.review.coverage import SourceCoverage
from guide.review.ledger import MarkLedger
from guide.source.catalog import RecordingCatalog
from guide.source.transcript import SubtitleSecond, slice_transcript


@dataclass(frozen=True)
class WorklistItem:
    mark_id: int
    page_id: int
    revision_id: int
    selection_start: int
    selection_end: int
    coverage: SourceCoverage
    accession: str
    subtitles: tuple[SubtitleSecond, ...]


def worklist(connection, guide_id):
    if not guide_exists(connection, guide_id):
        raise GuideNotFound('未找到导览')
    catalog = RecordingCatalog(connection)
    recordings = {}
    items = []
    for mark in MarkLedger(connection).for_guide(guide_id):
        for coverage in mark.coverage:
            if coverage.recording_id not in recordings:
                recordings[coverage.recording_id] = catalog.get(coverage.recording_id)
            recording = recordings[coverage.recording_id]
            items.append(WorklistItem(
                mark.id, mark.page_id, mark.revision_id, mark.start, mark.end, coverage, recording.accession,
                slice_transcript(recording, coverage.start, coverage.end),
            ))
    return tuple(items)

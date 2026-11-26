from guide.source.catalog import Recording, RecordingCatalog
from guide.source.transcript import SubtitleSecond
from guide.source.validate import validate_recording


class RecordingConflict(ValueError):
    pass


def ingest(connection, recording_id, accession, duration, subtitles):
    lines = validate_recording(recording_id, accession, duration, subtitles)
    candidate = Recording(recording_id, accession, duration, tuple(SubtitleSecond(*line) for line in lines))
    catalog = RecordingCatalog(connection)
    with catalog.transaction():
        existing = catalog.get(recording_id)
        if existing is None:
            catalog.insert(candidate)
        elif existing != candidate:
            raise RecordingConflict(f'录音号 {recording_id} 已用于不同来件')
    return existing if existing is not None else candidate

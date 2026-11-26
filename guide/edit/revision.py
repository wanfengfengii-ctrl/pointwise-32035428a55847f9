from dataclasses import dataclass

from guide.edit.occurrence import Occurrence, copy_occurrence, new_occurrence, update_pieces
from guide.edit.repository import RevisionStore
from guide.edit.timeline import TimelineSpan, build_timeline
from guide.edit.validate import InvalidCut, parse_pieces, validate_cut, validate_guide_id
from guide.source.catalog import RecordingCatalog


class RevisionNotFound(LookupError):
    pass


class GuideNotFound(LookupError):
    pass


@dataclass(frozen=True)
class FrozenRevision:
    id: int
    guide_id: str
    base_revision: int | None
    occurrences: tuple[Occurrence, ...]
    timeline: tuple[TimelineSpan, ...]
    duration: int


def _freeze(record):
    timeline = build_timeline(record.occurrences)
    duration = timeline[-1].guide_end if timeline else 0
    return FrozenRevision(record.id, record.guide_id, record.base_revision, record.occurrences, timeline, duration)


def read_revision(connection, guide_id, revision_id):
    if type(revision_id) is not int or not 0 < revision_id < 2**63:
        raise RevisionNotFound('未找到该导览的剪辑修订')
    record = RevisionStore(connection).get(guide_id, revision_id)
    if record is None:
        raise RevisionNotFound('未找到该导览的剪辑修订')
    return _freeze(record)


def guide_exists(connection, guide_id):
    return RevisionStore(connection).has_guide(guide_id)


def revise(connection, guide_id, base_revision, occurrences):
    validate_guide_id(guide_id)
    if not isinstance(occurrences, (list, tuple)):
        raise InvalidCut('引用须按播放次序给出')
    store = RevisionStore(connection)
    catalog = RecordingCatalog(connection)
    with store.transaction():
        originals = {}
        if base_revision is not None:
            base = read_revision(connection, guide_id, base_revision)
            originals = {occurrence.id: occurrence for occurrence in base.occurrences}
        elif store.has_guide(guide_id):
            raise InvalidCut('已有剪辑的导览须指定底稿')
        edited = tuple(_edit_occurrence(spec, originals, guide_id, store, catalog) for spec in occurrences)
        validate_cut(edited, catalog)
        frozen = _freeze(store.save(guide_id, base_revision, edited))
    return frozen


def _edit_occurrence(spec, originals, guide_id, store, catalog):
    if not isinstance(spec, dict):
        raise InvalidCut('引用须为对象')
    identity = spec.keys() - {'pieces'}
    if identity == {'recording_id'}:
        recording_id = spec['recording_id']
        if not isinstance(recording_id, str) or catalog.duration(recording_id) is None:
            raise InvalidCut('新引用使用了未知录音')
        pieces = parse_pieces(spec.get('pieces'))
        return new_occurrence(store.allocate_occurrence_id(guide_id, recording_id), recording_id, pieces)
    if identity not in ({'occurrence_id'}, {'copy_of'}):
        raise InvalidCut('请选择沿用、复制或新建引用')
    key = next(iter(identity))
    original_id = spec[key]
    if type(original_id) is not int or original_id not in originals:
        raise InvalidCut('引用不在所指定的底稿中')
    original = originals[original_id]
    pieces = parse_pieces(spec['pieces']) if 'pieces' in spec else original.pieces
    if key == 'occurrence_id':
        return update_pieces(original, pieces)
    new_id = store.allocate_occurrence_id(guide_id, original.recording_id, original.id)
    return copy_occurrence(new_id, original, pieces)

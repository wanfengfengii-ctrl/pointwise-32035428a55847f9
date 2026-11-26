from dataclasses import dataclass, replace


@dataclass(frozen=True)
class SourcePiece:
    start: int
    end: int


@dataclass(frozen=True)
class Occurrence:
    id: int
    recording_id: str
    pieces: tuple[SourcePiece, ...]
    copied_from: int | None = None


def new_occurrence(occurrence_id, recording_id, pieces):
    return Occurrence(occurrence_id, recording_id, tuple(pieces))


def copy_occurrence(occurrence_id, original, pieces):
    return Occurrence(occurrence_id, original.recording_id, tuple(pieces), original.id)


def update_pieces(occurrence, pieces):
    return replace(occurrence, pieces=tuple(pieces))

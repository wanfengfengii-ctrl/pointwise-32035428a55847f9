import json
from dataclasses import asdict, dataclass

from guide.edit.occurrence import Occurrence, SourcePiece
from guide.source.catalog import write_transaction


@dataclass(frozen=True)
class RevisionRecord:
    id: int
    guide_id: str
    base_revision: int | None
    occurrences: tuple[Occurrence, ...]


class RevisionStore:
    def __init__(self, connection):
        self.connection = connection

    def create_schema(self):
        self.connection.execute('''CREATE TABLE IF NOT EXISTS occurrence_ids (
            id INTEGER PRIMARY KEY, guide_id TEXT NOT NULL, recording_id TEXT NOT NULL REFERENCES recordings(id),
            copied_from INTEGER REFERENCES occurrence_ids(id)
        )''')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS guide_revisions (
            id INTEGER PRIMARY KEY, guide_id TEXT NOT NULL,
            base_revision INTEGER REFERENCES guide_revisions(id), occurrences TEXT NOT NULL
        )''')
        self.connection.execute('CREATE INDEX IF NOT EXISTS revisions_by_guide ON guide_revisions(guide_id, id)')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS guide_heads (
            guide_id TEXT PRIMARY KEY, revision_id INTEGER NOT NULL REFERENCES guide_revisions(id)
        )''')

    def transaction(self):
        return write_transaction(self.connection)

    def allocate_occurrence_id(self, guide_id, recording_id, copied_from=None):
        cursor = self.connection.execute(
            'INSERT INTO occurrence_ids(guide_id, recording_id, copied_from) VALUES (?, ?, ?)',
            (guide_id, recording_id, copied_from),
        )
        return cursor.lastrowid

    def save(self, guide_id, base_revision, occurrences):
        encoded = json.dumps([asdict(occurrence) for occurrence in occurrences], ensure_ascii=False)
        cursor = self.connection.execute(
            'INSERT INTO guide_revisions(guide_id, base_revision, occurrences) VALUES (?, ?, ?)',
            (guide_id, base_revision, encoded),
        )
        revision_id = cursor.lastrowid
        self.connection.execute('''INSERT INTO guide_heads(guide_id, revision_id) VALUES (?, ?)
            ON CONFLICT(guide_id) DO UPDATE SET revision_id = excluded.revision_id''', (guide_id, revision_id))
        return RevisionRecord(revision_id, guide_id, base_revision, tuple(occurrences))

    def get(self, guide_id, revision_id):
        row = self.connection.execute(
            'SELECT base_revision, occurrences FROM guide_revisions WHERE guide_id = ? AND id = ?',
            (guide_id, revision_id),
        ).fetchone()
        if row is None:
            return None
        occurrences = tuple(
            Occurrence(item['id'], item['recording_id'], tuple(SourcePiece(**piece) for piece in item['pieces']),
                       item['copied_from'])
            for item in json.loads(row[1])
        )
        return RevisionRecord(revision_id, guide_id, row[0], occurrences)

    def current_id(self, guide_id):
        row = self.connection.execute('SELECT revision_id FROM guide_heads WHERE guide_id = ?', (guide_id,)).fetchone()
        return row[0] if row is not None else None

    def has_guide(self, guide_id):
        return self.current_id(guide_id) is not None

    def ids(self, guide_id):
        return [row[0] for row in self.connection.execute(
            'SELECT id FROM guide_revisions WHERE guide_id = ? ORDER BY id', (guide_id,)
        )]

    def current_guides(self):
        return list(self.connection.execute('SELECT guide_id, revision_id FROM guide_heads ORDER BY guide_id'))

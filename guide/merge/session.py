"""合稿审阅会话与三稿出处的持久化。"""
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class MergeSession:
    id: int
    guide_id: str
    base_revision: int
    left_revision: int
    right_revision: int
    content_resolutions: dict
    dropped_edges: tuple
    frozen_revision: int | None


class MergeSessions:
    def __init__(self, connection):
        self.connection = connection

    def create_schema(self):
        self.connection.execute('''CREATE TABLE IF NOT EXISTS merge_sessions (
            id INTEGER PRIMARY KEY, guide_id TEXT NOT NULL,
            base_revision INTEGER NOT NULL REFERENCES guide_revisions(id),
            left_revision INTEGER NOT NULL REFERENCES guide_revisions(id),
            right_revision INTEGER NOT NULL REFERENCES guide_revisions(id),
            content_resolutions TEXT NOT NULL, dropped_edges TEXT NOT NULL,
            frozen_revision INTEGER REFERENCES guide_revisions(id)
        )''')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS merge_provenance (
            merge_revision INTEGER PRIMARY KEY REFERENCES guide_revisions(id),
            guide_id TEXT NOT NULL, base_revision INTEGER NOT NULL REFERENCES guide_revisions(id),
            left_revision INTEGER NOT NULL REFERENCES guide_revisions(id),
            right_revision INTEGER NOT NULL REFERENCES guide_revisions(id),
            session_id INTEGER NOT NULL REFERENCES merge_sessions(id)
        )''')

    def open(self, guide_id, base_revision, left_revision, right_revision):
        cursor = self.connection.execute('''INSERT INTO merge_sessions
            (guide_id, base_revision, left_revision, right_revision, content_resolutions,
             dropped_edges, frozen_revision) VALUES (?, ?, ?, ?, ?, ?, NULL)''',
            (guide_id, base_revision, left_revision, right_revision, '{}', '[]'))
        return self.get(cursor.lastrowid)

    def get(self, session_id):
        row = self.connection.execute('''SELECT id, guide_id, base_revision, left_revision, right_revision,
            content_resolutions, dropped_edges, frozen_revision FROM merge_sessions WHERE id = ?''',
            (session_id,)).fetchone()
        if row is None:
            return None
        return MergeSession(row[0], row[1], row[2], row[3], row[4],
                            {int(key): value for key, value in json.loads(row[5]).items()},
                            tuple(tuple(edge) for edge in json.loads(row[6])), row[7])

    def save_dispositions(self, session_id, content_resolutions, dropped_edges):
        encoded_edges = json.dumps([list(edge) for edge in dropped_edges], ensure_ascii=False)
        self.connection.execute('''UPDATE merge_sessions SET content_resolutions = ?, dropped_edges = ?
            WHERE id = ? AND frozen_revision IS NULL''',
            (json.dumps(content_resolutions, ensure_ascii=False), encoded_edges, session_id))

    def mark_frozen(self, session_id, merge_revision):
        self.connection.execute('UPDATE merge_sessions SET frozen_revision = ? WHERE id = ?',
                                (merge_revision, session_id))

    def record_provenance(self, merge_revision, session):
        self.connection.execute('''INSERT INTO merge_provenance
            (merge_revision, guide_id, base_revision, left_revision, right_revision, session_id)
            VALUES (?, ?, ?, ?, ?, ?)''',
            (merge_revision, session.guide_id, session.base_revision, session.left_revision,
             session.right_revision, session.id))


def read_provenance(connection, guide_id, merge_revision):
    row = connection.execute('''SELECT base_revision, left_revision, right_revision, session_id
        FROM merge_provenance WHERE merge_revision = ? AND guide_id = ?''',
        (merge_revision, guide_id)).fetchone()
    if row is None:
        return None
    return {'merge_revision': merge_revision, 'guide': guide_id, 'base': row[0],
            'left': row[1], 'right': row[2], 'session': row[3]}

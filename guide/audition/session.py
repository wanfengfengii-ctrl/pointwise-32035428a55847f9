from dataclasses import dataclass


@dataclass(frozen=True)
class PageContext:
    id: int
    guide_id: str
    revision_id: int


class AuditionSessions:
    def __init__(self, connection):
        self.connection = connection

    def create_schema(self):
        self.connection.execute('''CREATE TABLE IF NOT EXISTS audition_pages (
            id INTEGER PRIMARY KEY, guide_id TEXT NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES guide_revisions(id)
        )''')

    def open(self, guide_id, revision_id):
        cursor = self.connection.execute(
            'INSERT INTO audition_pages(guide_id, revision_id) VALUES (?, ?)', (guide_id, revision_id)
        )
        return PageContext(cursor.lastrowid, guide_id, revision_id)

    def get(self, page_id):
        row = self.connection.execute(
            'SELECT id, guide_id, revision_id FROM audition_pages WHERE id = ?', (page_id,)
        ).fetchone()
        return PageContext(*row) if row is not None else None

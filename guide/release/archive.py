from dataclasses import dataclass

from guide.release.subtitles import VisitorSubtitle


@dataclass(frozen=True)
class PublishedGuide:
    id: int
    guide_id: str
    revision_id: int
    subtitles: tuple[VisitorSubtitle, ...]


class ReleaseArchive:
    def __init__(self, connection):
        self.connection = connection

    def create_schema(self):
        self.connection.execute('''CREATE TABLE IF NOT EXISTS releases (
            id INTEGER PRIMARY KEY, guide_id TEXT NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES guide_revisions(id)
        )''')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS release_subtitles (
            release_id INTEGER NOT NULL REFERENCES releases(id), second INTEGER NOT NULL CHECK(second >= 0),
            text TEXT NOT NULL, PRIMARY KEY (release_id, second)
        )''')

    def append(self, guide_id, revision_id, subtitles):
        cursor = self.connection.execute(
            'INSERT INTO releases(guide_id, revision_id) VALUES (?, ?)', (guide_id, revision_id)
        )
        issue_id = cursor.lastrowid
        self.connection.executemany('INSERT INTO release_subtitles VALUES (?, ?, ?)', (
            (issue_id, line.second, line.text) for line in subtitles
        ))
        return PublishedGuide(issue_id, guide_id, revision_id, tuple(subtitles))

    def get(self, issue_id):
        header = self.connection.execute('SELECT guide_id, revision_id FROM releases WHERE id = ?', (issue_id,)).fetchone()
        if header is None:
            return None
        lines = self.connection.execute(
            'SELECT second, text FROM release_subtitles WHERE release_id = ? ORDER BY second', (issue_id,)
        )
        return PublishedGuide(issue_id, *header, tuple(VisitorSubtitle(*line) for line in lines))

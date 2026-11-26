from dataclasses import dataclass

from guide.review.coverage import SourceCoverage


@dataclass(frozen=True)
class MarkRecord:
    id: int
    guide_id: str
    page_id: int
    revision_id: int
    start: int
    end: int
    coverage: tuple[SourceCoverage, ...]


class MarkLedger:
    def __init__(self, connection):
        self.connection = connection

    def create_schema(self):
        self.connection.execute('''CREATE TABLE IF NOT EXISTS review_marks (
            id INTEGER PRIMARY KEY, guide_id TEXT NOT NULL,
            page_id INTEGER NOT NULL REFERENCES audition_pages(id),
            revision_id INTEGER NOT NULL REFERENCES guide_revisions(id),
            start INTEGER NOT NULL, end INTEGER NOT NULL, CHECK (0 <= start AND start < end)
        )''')
        self.connection.execute('CREATE INDEX IF NOT EXISTS marks_by_guide ON review_marks(guide_id, id)')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS review_coverage (
            mark_id INTEGER NOT NULL REFERENCES review_marks(id), position INTEGER NOT NULL,
            occurrence_id INTEGER NOT NULL REFERENCES occurrence_ids(id),
            recording_id TEXT NOT NULL REFERENCES recordings(id),
            start INTEGER NOT NULL, end INTEGER NOT NULL, CHECK (0 <= start AND start < end),
            PRIMARY KEY (mark_id, position)
        )''')

    def append(self, guide_id, page_id, revision_id, start, end, coverage):
        cursor = self.connection.execute('''INSERT INTO review_marks(guide_id, page_id, revision_id, start, end)
            VALUES (?, ?, ?, ?, ?)''', (guide_id, page_id, revision_id, start, end))
        mark_id = cursor.lastrowid
        self.connection.executemany('INSERT INTO review_coverage VALUES (?, ?, ?, ?, ?, ?)', (
            (mark_id, position, span.occurrence_id, span.recording_id, span.start, span.end)
            for position, span in enumerate(coverage)
        ))
        return MarkRecord(mark_id, guide_id, page_id, revision_id, start, end, tuple(coverage))

    def for_guide(self, guide_id):
        rows = self.connection.execute('''SELECT id, guide_id, page_id, revision_id, start, end
            FROM review_marks WHERE guide_id = ? ORDER BY id''', (guide_id,))
        records = []
        for row in rows:
            source = self.connection.execute('''SELECT occurrence_id, recording_id, start, end
                FROM review_coverage WHERE mark_id = ? ORDER BY position''', (row[0],))
            records.append(MarkRecord(*row, tuple(SourceCoverage(*span) for span in source)))
        return tuple(records)

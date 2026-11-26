import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass

from guide.source.transcript import SubtitleSecond


@dataclass(frozen=True)
class Recording:
    id: str
    accession: str
    duration: int
    subtitles: tuple[SubtitleSecond, ...]


def connect_database(path):
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute('PRAGMA foreign_keys = ON')
    return connection


@contextmanager
def write_transaction(connection):
    if connection.in_transaction:
        connection.execute('SAVEPOINT guide_write')
        try:
            yield
        except BaseException:
            connection.execute('ROLLBACK TO guide_write')
            connection.execute('RELEASE guide_write')
            raise
        else:
            connection.execute('RELEASE guide_write')
        return

    connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


class RecordingCatalog:
    def __init__(self, connection):
        self.connection = connection

    def create_schema(self):
        self.connection.execute('''CREATE TABLE IF NOT EXISTS recordings (
            id TEXT PRIMARY KEY, accession TEXT NOT NULL, duration INTEGER NOT NULL CHECK(duration > 0)
        )''')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS recording_subtitles (
            recording_id TEXT NOT NULL REFERENCES recordings(id),
            second INTEGER NOT NULL CHECK(second >= 0), text TEXT NOT NULL,
            PRIMARY KEY (recording_id, second)
        )''')

    def transaction(self):
        return write_transaction(self.connection)

    def ids(self):
        return [row[0] for row in self.connection.execute('SELECT id FROM recordings ORDER BY id')]

    def duration(self, recording_id):
        row = self.connection.execute('SELECT duration FROM recordings WHERE id = ?', (recording_id,)).fetchone()
        return row[0] if row is not None else None

    def get(self, recording_id):
        row = self.connection.execute(
            'SELECT accession, duration FROM recordings WHERE id = ?', (recording_id,)
        ).fetchone()
        if row is None:
            return None
        lines = self.connection.execute(
            'SELECT second, text FROM recording_subtitles WHERE recording_id = ? ORDER BY second', (recording_id,)
        )
        return Recording(recording_id, row[0], row[1], tuple(SubtitleSecond(*line) for line in lines))

    def insert(self, recording):
        self.connection.execute(
            'INSERT INTO recordings VALUES (?, ?, ?)', (recording.id, recording.accession, recording.duration)
        )
        self.connection.executemany(
            'INSERT INTO recording_subtitles VALUES (?, ?, ?)',
            ((recording.id, line.second, line.text) for line in recording.subtitles),
        )

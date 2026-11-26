from guide.review.coverage import SourceCoverage
from guide.review.ledger import MarkLedger
from guide.source.catalog import write_transaction


def register_mark(connection, *, guide_id, page_id, revision_id, start, end, coverage: tuple[SourceCoverage, ...]):
    if not coverage:
        raise ValueError('正式登记须有源区间覆盖')
    with write_transaction(connection):
        record = MarkLedger(connection).append(guide_id, page_id, revision_id, start, end, coverage)
    return record

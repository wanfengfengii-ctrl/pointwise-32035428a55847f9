import argparse
import json
from contextlib import closing
from pathlib import Path

from guide.audition.http import initialize_database
from guide.edit.revision import guide_exists, revise
from guide.source.catalog import connect_database, write_transaction
from guide.source.register import ingest


SAMPLE = Path(__file__).with_name("samples") / "merge_cuts.json"


def branch_specs(rows, original_ids):
    for row in rows:
        spec = dict(row)
        if "use" in spec:
            spec["occurrence_id"] = original_ids[spec.pop("use")]
        yield spec


def seed(connection, sample):
    initialize_database(connection)
    guide = sample["guide"]
    with write_transaction(connection):
        if guide_exists(connection, guide):
            raise ValueError("合稿样例已经存在，请使用新的样例库")
        for recording in sample["recordings"]:
            ingest(connection, **recording)
        base = revise(connection, guide, None, sample["base"])
        original_ids = dict(zip("PQR", (item.id for item in base.occurrences), strict=True))
        left = revise(connection, guide, base.id, tuple(branch_specs(sample["left"], original_ids)))
        right = revise(connection, guide, base.id, tuple(branch_specs(sample["right"], original_ids)))
        occurrence_ids = {**original_ids, "S": left.occurrences[-1].id, "T": right.occurrences[-1].id}
        for cut, order in ((left, "QPRS"), (right, "PRQT")):
            if cut.base_revision != base.id or [item.id for item in cut.occurrences] != [
                occurrence_ids[label] for label in order
            ]:
                raise RuntimeError("样例子稿与登记的底稿或引用不符")
        if left.duration != 6 or right.duration != 5 or len(set(occurrence_ids.values())) != 5:
            raise RuntimeError("样例子稿片段时长或引用身份不符")
    return {"guide": guide, "base": base.id, "left": left.id, "right": right.id, "occurrences": occurrence_ids}


def main():
    parser = argparse.ArgumentParser(description="用普通剪辑入口装入同底的三份合稿输入")
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    with closing(connect_database(args.db)) as connection:
        result = seed(connection, sample)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

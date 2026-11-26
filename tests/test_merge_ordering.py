"""合稿顺序环与拓扑排布的单元核验，不经过 HTTP。"""
import unittest
from types import SimpleNamespace

from guide.edit.occurrence import Occurrence, SourcePiece
from guide.merge.ordering import (
    OrderCycleError, cyclic_edges, derive_requirements, topological_order,
    validate_dropped_requirements,
)


def revision(revision_id, pairs, base=None):
    occurrences = tuple(
        Occurrence(identifier, 'R', tuple(SourcePiece(start, end) for start, end in pieces), None)
        for identifier, pieces in pairs
    )
    return SimpleNamespace(id=revision_id, guide_id='g', base_revision=base,
                           occurrences=occurrences, timeline=(), duration=0)


class OrderingTests(unittest.TestCase):
    def test_two_disjoint_cycles_only_cycle_edges_droppable(self):
        # 留存 1..4，两个独立的环 1→2→1 与 3→4→3，外加环外约束 1→3。
        requirements = []
        edges = {1: [2, 3], 2: [1], 3: [4], 4: [3]}
        from guide.merge.ordering import OrderRequirement
        for before, afters in edges.items():
            for after in afters:
                requirements.append(OrderRequirement(before, after, ('left',)))
        cyclic = cyclic_edges(requirements)
        self.assertEqual(cyclic, {(1, 2), (2, 1), (3, 4), (4, 3)})
        # 环外边 1→3 不能放弃。
        with self.assertRaises(OrderCycleError):
            validate_dropped_requirements(requirements, ((1, 3),))
        # 每个环各放弃一条后无环，平局按引用号排序。
        dropped = validate_dropped_requirements(requirements, ((2, 1), (4, 3)))
        self.assertEqual(topological_order(requirements, (1, 2, 3, 4), dropped), [1, 2, 3, 4])
        # 只解开一个环，另一个环仍阻塞。
        with self.assertRaises(OrderCycleError):
            validate_dropped_requirements(requirements, ((2, 1),))

    def test_unknown_dropped_edge_rejected(self):
        from guide.merge.ordering import OrderRequirement
        requirements = (OrderRequirement(1, 2, ('base',)),)
        with self.assertRaises(OrderCycleError):
            validate_dropped_requirements(requirements, ((9, 8),))

    def test_reversal_adopts_reversed_requirement(self):
        base = revision(1, [(1, ((0, 1),)), (2, ((1, 2),)), (3, ((2, 3),))])
        left = revision(2, [(2, ((1, 2),)), (1, ((0, 1),)), (3, ((2, 3),))], base=1)
        right = revision(3, [(1, ((0, 1),)), (2, ((1, 2),)), (3, ((2, 3),))], base=1)
        requirements = derive_requirements(base, left, right, (1, 2, 3))
        keys = {item.key: item.sources for item in requirements}
        self.assertEqual(keys[(2, 1)], ('left',))
        self.assertNotIn((1, 2), keys)
        self.assertEqual(topological_order(requirements, (1, 2, 3)), [2, 1, 3])

    def test_additions_never_co_occur_break_tie_by_id(self):
        base = revision(1, [(1, ((0, 1),))])
        left = revision(2, [(1, ((0, 1),)), (5, ((0, 1),))], base=1)
        right = revision(3, [(1, ((0, 1),)), (4, ((0, 1),))], base=1)
        requirements = derive_requirements(base, left, right, (1, 4, 5))
        self.assertEqual({item.key for item in requirements}, {(1, 4), (1, 5)})
        self.assertEqual(topological_order(requirements, (1, 4, 5)), [1, 4, 5])


if __name__ == '__main__':
    unittest.main()

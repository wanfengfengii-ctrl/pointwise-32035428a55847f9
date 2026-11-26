"""合稿先后要求：从两份子稿的最终保留次序推导偏序、识别顺序环并排布合稿次序。"""
from dataclasses import dataclass

from guide.merge.content import SIDE_BASE, SIDE_LEFT, SIDE_RIGHT


@dataclass(frozen=True)
class OrderRequirement:
    before: int
    after: int
    sources: tuple[str, ...]      # 要求出处：base / left / right，按此顺序去重

    @property
    def key(self):
        return self.before, self.after


def _position_map(revision):
    return {occurrence.id: index for index, occurrence in enumerate(revision.occurrences)}


def derive_requirements(base, left, right, retained_ids):
    """只比较最后保留的引用，返回去重后的先后要求（含出处）。"""
    retained = set(retained_ids)
    base_pos = _position_map(base)
    left_pos = _position_map(left)
    right_pos = _position_map(right)
    ordered_ids = sorted(retained)
    collected = {}
    for index, first in enumerate(ordered_ids):
        for second in ordered_ids[index + 1:]:
            sources = []
            first_base = first in base_pos and second in base_pos
            if first_base and second in base_pos:
                # 两项都出自底稿：任一子稿同时保留且颠倒底稿次序才采用颠倒要求，
                # 否则沿用底稿次序（颠倒要求与底稿次序不会同时出现）。
                base_before = base_pos[first] < base_pos[second]
                left_has = first in left_pos and second in left_pos
                right_has = first in right_pos and second in right_pos
                left_reversed = left_has and left_pos[first] > left_pos[second]
                right_reversed = right_has and right_pos[first] > right_pos[second]
                if left_reversed or right_reversed:
                    if not base_before:
                        sources.append(SIDE_BASE)
                    if left_reversed:
                        sources.append(SIDE_LEFT)
                    if right_reversed:
                        sources.append(SIDE_RIGHT)
                    collected[(second, first)] = tuple(sources)
                    continue
                sources.append(SIDE_BASE)
                if left_has:
                    sources.append(SIDE_LEFT)
                if right_has:
                    sources.append(SIDE_RIGHT)
            else:
                # 含新增引用的引用对，采用它们共同所在子稿中的次序。
                left_has = first in left_pos and second in left_pos
                right_has = first in right_pos and second in right_pos
                if left_has:
                    sources.append(SIDE_LEFT)
                if right_has:
                    sources.append(SIDE_RIGHT)
                if not sources:
                    # 两项从未在同一稿出现且无约束：不产生要求，由引用号打破平局。
                    continue
            before, after = first, second
            if sources:
                collected[(before, after)] = tuple(dict.fromkeys(sources))
    return tuple(OrderRequirement(before, after, sources) for (before, after), sources in sorted(collected.items()))


def requirement_graph(requirements):
    graph = {}
    for requirement in requirements:
        graph.setdefault(requirement.before, set()).add(requirement.after)
        graph.setdefault(requirement.after, set())
    return graph


def cyclic_edges(requirements):
    """返回处在某轮留存引用顺序环上的要求 key 集合（Tarjan 强连通分量，规模大于 1 即在环上）。"""
    graph = requirement_graph(requirements)
    index_counter = [0]
    stack = []
    lowlink = {}
    index = {}
    on_stack = set()
    cyclic = set()

    def strongconnect(node):
        index[node] = index_counter[0]
        lowlink[node] = index_counter[0]
        index_counter[0] += 1
        stack.append(node)
        on_stack.add(node)
        for neighbour in graph.get(node, ()):
            if neighbour not in index:
                strongconnect(neighbour)
                lowlink[node] = min(lowlink[node], lowlink[neighbour])
            elif neighbour in on_stack:
                lowlink[node] = min(lowlink[node], index[neighbour])
        if lowlink[node] == index[node]:
            component = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.append(member)
                if member == node:
                    break
            if len(component) > 1:
                members = set(component)
                for requirement in requirements:
                    if requirement.before in members and requirement.after in members:
                        cyclic.add(requirement.key)

    for node in sorted(graph):
        if node not in index:
            strongconnect(node)
    return cyclic


class OrderCycleError(ValueError):
    """留存要求仍成环，无法得到合法剪辑次序。"""


def topological_order(requirements, retained_ids, dropped_keys=()):
    """按未放弃的要求做确定性拓扑排序，平局一律按引用号升序。"""
    dropped = set(dropped_keys)
    graph = {}
    indegree = {}
    for identifier in retained_ids:
        graph[identifier] = set()
        indegree[identifier] = 0
    for requirement in requirements:
        if requirement.key in dropped:
            continue
        if requirement.after not in graph[requirement.before]:
            graph[requirement.before].add(requirement.after)
            indegree[requirement.after] += 1
    ready = sorted(node for node, degree in indegree.items() if degree == 0)
    ordered = []
    while ready:
        node = ready.pop(0)
        ordered.append(node)
        for neighbour in sorted(graph[node]):
            indegree[neighbour] -= 1
            if indegree[neighbour] == 0:
                ready.append(neighbour)
                ready.sort()
    if len(ordered) != len(retained_ids):
        raise OrderCycleError('先后要求仍成环，须继续确认放弃环上要求')
    return ordered


def validate_dropped_requirements(requirements, dropped_keys):
    """只能放弃当前留存引用顺序环上的要求；环外要求继续生效。"""
    known = {requirement.key for requirement in requirements}
    unknown = [key for key in dropped_keys if key not in known]
    if unknown:
        raise OrderCycleError(f'放弃的先后要求 {unknown} 不在当前审阅范围内')
    cyclic = cyclic_edges(requirements)
    outside = [key for key in dropped_keys if key not in cyclic]
    if outside:
        raise OrderCycleError(f'要求 {outside} 不在顺序环上，环外要求不能放弃')
    remaining = [requirement for requirement in requirements if requirement.key not in set(dropped_keys)]
    topological_order(remaining, sorted({node for requirement in requirements
                                         for node in requirement.key}), dropped_keys=())
    return tuple(sorted(dropped_keys))

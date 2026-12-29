"""Directed canal graph: tracing and connectivity checks."""
from collections import defaultdict


class Network:
    """Edges are reaches: (reach_id, from_node, to_node)."""

    def __init__(self, edges):
        self.edges = {r: (a, b) for r, a, b in edges}
        self.out, self.into = defaultdict(list), defaultdict(list)
        for r, (a, b) in self.edges.items():
            self.out[a].append(r)
            self.into[b].append(r)

    def _walk(self, start, nxt):
        seen, stack = [], [start]
        visited = {start}
        while stack:
            r = stack.pop()
            seen.append(r)
            for n in nxt(r):
                if n not in visited:
                    visited.add(n)
                    stack.append(n)
        return seen

    def upstream(self, reach):
        return self._walk(reach, lambda r: self.into[self.edges[r][0]])

    def downstream(self, reach):
        return self._walk(reach, lambda r: self.out[self.edges[r][1]])

    def path_to_source(self, reach):
        """Ordered reaches from the source to this reach (canals are trees, so the parent is unique)."""
        path, seen = [reach], {reach}
        while self.into[self.edges[path[-1]][0]]:
            p = self.into[self.edges[path[-1]][0]][0]
            if p in seen:
                raise ValueError("The network contains a loop")
            seen.add(p)
            path.append(p)
        return path[::-1]

    def problems(self) -> list[str]:
        out = []
        sources = [n for n in self.out if not self.into[n]]
        if len(sources) > 1:
            out.append(f"{len(sources)} separate starting points; expected one headworks")
        if self.edges and not sources:
            out.append("The network contains a loop and has no source")
        out += [f"Node {n} is fed by {len(r)} reaches" for n, r in self.into.items() if len(r) > 1]
        reached = set()
        for s in sources:
            for r in self.out[s]:
                reached.update(self.downstream(r))
        if len(reached) < len(self.edges):
            out.append(f"{len(self.edges) - len(reached)} reaches cannot be reached from the source")
        return out

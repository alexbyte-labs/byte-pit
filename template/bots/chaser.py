"""Sample bot: walks at the last place it saw an enemy, fires when lined up, stays inside the zone."""
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}


class Bot:
    def __init__(self, info):
        self.w, self.h = info["width"], info["height"]
        self.walls = {(x, y) for y, row in enumerate(info["grid"]) for x, ch in enumerate(row) if ch == "#"}
        self.c = info["const"]
        self.target = (self.w // 2, self.h // 2)

    def free(self, c):
        return 0 <= c[0] < self.w and 0 <= c[1] < self.h and c not in self.walls

    def step_toward(self, start, goal, blocked):
        """First direction of a shortest path from start to goal, or None."""
        prev, dq = {start: None}, deque([start])
        while dq:
            cur = dq.popleft()
            if cur == goal:
                break
            for d, (dx, dy) in DIRS.items():
                n = (cur[0] + dx, cur[1] + dy)
                if n not in prev and self.free(n) and (n not in blocked or n == goal):
                    prev[n] = (cur, d)
                    dq.append(n)
        if goal not in prev or goal == start:
            return None
        cur = goal
        while prev[cur][0] != start:
            cur = prev[cur][0]
        return prev[cur][1]

    def clear_shot(self, a, b):
        """Direction to fire from a to hit b, if they share a row or column with no wall between."""
        if a == b or (a[0] != b[0] and a[1] != b[1]):
            return None
        d = ("E" if b[0] > a[0] else "W") if a[1] == b[1] else ("S" if b[1] > a[1] else "N")
        dist = abs(a[0] - b[0]) + abs(a[1] - b[1])
        if dist > self.c["BOLT_RANGE"]:
            return None
        c = a
        for _ in range(dist - 1):
            c = (c[0] + DIRS[d][0], c[1] + DIRS[d][1])
            if c in self.walls:
                return None
        return d

    def act(self, obs):
        me = tuple(obs["me"]["pos"])
        enemies = [tuple(e["pos"]) for e in obs["enemies"]]
        z = obs["zone"]
        inside = z[0] <= me[0] <= z[2] and z[1] <= me[1] <= z[3]
        if enemies:
            self.target = min(enemies, key=lambda e: abs(e[0] - me[0]) + abs(e[1] - me[1]))
            d = self.clear_shot(me, self.target)
            if d and inside and obs["me"]["energy"] >= self.c["FIRE_COST"]:
                return ["fire", d]
        goal = self.target if inside else (self.w // 2, self.h // 2)
        if me == goal:
            goal = (self.w // 2, self.h // 2)
        d = self.step_toward(me, goal, set(enemies))
        return ["move", d] if d else ["wait"]

"""House bot (hidden from contestants): dodges bolts, shields when cornered, manages pads and the zone."""
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}


class Bot:
    def __init__(self, info):
        self.w, self.h, self.c, self.id = info["width"], info["height"], info["const"], info["id"]
        self.walls = {(x, y) for y, row in enumerate(info["grid"]) for x, ch in enumerate(row) if ch == "#"}
        self.pads = {tuple(p["pos"]): p["kind"] for p in info["pads"]}
        self.ready = {p: self.c["PAD_FIRST_MAX"] for p in self.pads}   # tick from which the pad may be active
        self.enemy, self.enemy_tick = None, -999
        self.center = (self.w // 2, self.h // 2)

    def free(self, c):
        return 0 <= c[0] < self.w and 0 <= c[1] < self.h and c not in self.walls

    def zone(self, tick):
        c = self.c
        m = 0 if tick < c["ZONE_START"] else (tick - c["ZONE_START"]) // c["ZONE_STEP"] + 1
        cx, cy = self.w // 2, self.h // 2
        mx = min(m, cx)
        my = min(m, cy - 2) if mx <= cx - 2 else cy - (cx - mx)
        return (mx, my, self.w - 1 - mx, self.h - 1 - my)

    @staticmethod
    def inside(z, p):
        return z[0] <= p[0] <= z[2] and z[1] <= p[1] <= z[3]

    def dist_map(self, goal, blocked=()):
        dist, dq = {goal: 0}, deque([goal])
        while dq:
            cur = dq.popleft()
            for dx, dy in DIRS.values():
                n = (cur[0] + dx, cur[1] + dy)
                if n not in dist and self.free(n) and n not in blocked:
                    dist[n] = dist[cur] + 1
                    dq.append(n)
        return dist

    def ray(self, start, d, n):
        """Up to n cells from start in direction d, stopping before a wall."""
        out, c = [], start
        for _ in range(n):
            c = (c[0] + DIRS[d][0], c[1] + DIRS[d][1])
            if not self.free(c):
                break
            out.append(c)
        return out

    def act(self, obs):
        c, t = self.c, obs["tick"]
        me, hp, en = tuple(obs["me"]["pos"]), obs["me"]["hp"], obs["me"]["energy"]
        enemies = {tuple(e["pos"]): e for e in obs["enemies"]}
        # --- memory
        for p in obs["pads"]:
            pos = tuple(p["pos"])
            if p["active"]:
                self.ready[pos] = 0
            elif self.ready[pos] <= t:
                self.ready[pos] = t + c["PAD_RESPAWN"] // 2
        if me in self.pads and self.ready[me] <= t:
            self.ready[me] = t + c["PAD_RESPAWN"]
        if enemies:
            self.enemy = min(enemies, key=lambda e: abs(e[0] - me[0]) + abs(e[1] - me[1]))
            self.enemy_tick = t
        # --- cells that get hit this tick
        hit = {}
        for b in obs["bolts"]:
            if b["owner"] == self.id:
                continue
            p = tuple(b["pos"])
            for cell in [p] + self.ray(p, b["dir"], min(c["BOLT_SPEED"], b["range_left"])):
                hit[cell] = hit.get(cell, 0) + 1
        risky = set()
        for e, info in enemies.items():
            if info["energy"] >= c["FIRE_COST"]:
                for d in DIRS:
                    risky.update(self.ray(e, d, c["BOLT_SPEED"]))
        # --- goal
        z_now, z_soon = self.zone(t), self.zone(t + 12)
        goal, keep = None, 0
        usable = lambda p: self.ready[p] <= t + 10 and self.inside(z_soon, p)
        pick = lambda kind: min((p for p, k in self.pads.items() if k == kind and usable(p)),
                                key=lambda p: abs(p[0] - me[0]) + abs(p[1] - me[1]), default=None)
        late = t >= c["ZONE_START"] + 8 * c["ZONE_STEP"]
        seen = enemies.get(self.enemy) if self.enemy else None
        strong = late or seen is None or hp - seen["hp"] + 5 * (en - seen["energy"]) >= 0
        if hp <= 55 and not late:
            goal = pick("H")
        if goal is None and en <= 3 and not late:
            goal = pick("E")
        if goal is None and self.enemy and t - self.enemy_tick <= 15 and strong and en >= c["FIRE_COST"]:
            goal, keep = self.enemy, 1
        if goal is None:
            goal = (pick("H") if hp <= 85 else None) or pick("E") or pick("H") or self.center
        if not self.inside(z_soon, goal) or (late and goal != self.enemy):
            goal, keep = self.center, 0
        if strong and en >= c["FIRE_COST"]:
            risky = set()      # willing to trade shots
        dist = self.dist_map(goal, blocked=set(enemies) - {goal})
        far = self.w * self.h

        def cell_score(p):
            s = -100 * hit.get(p, 0)
            if not self.inside(z_now, p):
                s -= 30
            if not self.inside(z_soon, p):
                s -= 6
            if p in risky:
                s -= 8
            return s - 2 * abs(dist.get(p, far) - keep)

        options = [(cell_score(me), ["wait"])]
        for d, (dx, dy) in DIRS.items():
            n = (me[0] + dx, me[1] + dy)
            if self.free(n) and n not in enemies:
                options.append((cell_score(n) + 0.5, ["move", d]))
        if en >= c["SHIELD_COST"] and hit.get(me):
            options.append((cell_score(me) + 100 * hit[me] - 12, ["shield"]))
        if en >= c["FIRE_COST"]:
            for d in DIRS:
                for i, cell in enumerate(self.ray(me, d, c["BOLT_RANGE"])):
                    if cell in enemies:
                        gain = 40 if i < c["BOLT_SPEED"] else (14 - i if en >= 6 else -1)
                        options.append((cell_score(me) + gain, ["fire", d]))
                        break
        return max(options, key=lambda o: o[0])[1]

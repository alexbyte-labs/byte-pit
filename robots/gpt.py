"""Byte Pit duel bot."""
from collections import deque
from random import Random

DIRECTIONS = "NESW"
WAIT = ["wait"]
SHIELD = ["shield"]
MOVES = [["move", d] for d in DIRECTIONS]
FIRES = [["fire", d] for d in DIRECTIONS]
ZONE_STEPS = [(150, 1, 1), (175, 2, 2), (200, 3, 3), (225, 4, 4),
              (250, 5, 5), (275, 6, 5), (300, 7, 5), (325, 8, 5),
              (350, 9, 5), (375, 10, 5), (400, 11, 6), (425, 12, 7)]
INF = 999


class Bot:
    def __init__(self, info):
        self.width = w = info["width"]
        self.height = h = info["height"]
        self.center = (h // 2) * w + w // 2
        self.id = info["id"]
        self.rng = Random(info["seed"] * 19 + self.id)
        self.floor = floor = [y * w + x for y, row in enumerate(info["grid"])
                              for x, tile in enumerate(row) if tile != "#"]
        self.xy = [(i % w, i // w) for i in range(w * h)]
        cells = set(floor)
        self.step = step = [()] * (w * h)
        for p in floor:
            x, y = self.xy[p]
            step[p] = tuple(q if ok and q in cells else -1 for q, ok in
                            ((p-w, y > 0), (p+1, x+1 < w),
                             (p+w, y+1 < h), (p-1, x > 0)))
        self.rays = rays = [()] * (w * h)
        self.line = line = [{} for _ in step]
        for p in floor:
            rows = []
            for d in range(4):
                q = p
                row = []
                for _ in range(12):
                    q = step[q][d]
                    if q < 0:
                        break
                    row.append(q)
                    line[p][q] = (d, len(row))
                rows.append(tuple(row))
            rays[p] = tuple(rows)
        self.dist = {}
        for p in floor:
            dist = [INF] * len(step)
            dist[p] = 0
            todo = deque([p])
            while todo:
                q = todo.popleft()
                nd = dist[q] + 1
                for r in step[q]:
                    if r >= 0 and dist[r] == INF:
                        dist[r] = nd
                        todo.append(r)
            self.dist[p] = dist
        self.pads = {self.cell(p["pos"]): p["kind"] for p in info["pads"]}
        self.ready = {}
        self.visits = {}
        self.previous = {}
        self.profile = {}
        self.last_enemy = None
        self.center_attempt = False
        self.center_blocks = 0

    def cell(self, pos):
        return pos[1] * self.width + pos[0]

    def zone(self, p, tick):
        x, y = self.xy[p]
        for start, a, b in reversed(ZONE_STEPS):
            if tick >= start:
                return a <= x < self.width-a and b <= y < self.height-b
        return True

    def route(self, p, occupied):
        dist = [INF] * len(self.step)
        dist[p] = 0
        todo = deque([p])
        while todo:
            q = todo.popleft()
            nd = dist[q] + 1
            for r in self.step[q]:
                if r >= 0 and r not in occupied and dist[r] == INF:
                    dist[r] = nd
                    todo.append(r)
        return dist

    def act(self, obs):
        tick = obs["tick"]
        me = obs["me"]
        p, hp, energy = self.cell(me["pos"]), me["hp"], me["energy"]
        enemies = [(e, self.cell(e["pos"])) for e in obs["enemies"]]
        occupied = {q for _, q in enemies}
        self.visits[p] = tick
        for pad in obs["pads"]:
            q = self.cell(pad["pos"])
            before = self.ready.get(q)
            if pad["active"]:
                self.ready[q] = tick
            elif before == tick - 1:
                self.ready[q] = tick + 39
            elif before is None or before < tick:
                self.ready[q] = tick + (min(6, 41-tick) if tick < 41 else 15)
        for e, q in enemies:
            i = e["id"]
            prev = self.previous.get(i)
            # Beta priors for staying in place when offered a shot or threatened.
            stats = self.profile.setdefault(i, [[4., 3.], [2., 4.], [2., 5.]])
            if prev and prev[0] == tick-1:
                _, old, category = prev
                counts = stats[category]
                counts[0 if old == q else 1] += 1
            shot = self.line[q].get(p)
            category = 0 if shot and e["energy"] >= 2 else 1 if shot else 2
            self.previous[i] = tick, q, category
        if enemies:
            self.last_enemy = tick, min(occupied, key=self.dist[p].__getitem__)

        hard = [0] * len(self.step)
        future = [0] * len(self.step)
        friendly = [0] * len(self.step)
        for b in obs["bolts"]:
            q = self.cell(b["pos"])
            row = self.rays[q][DIRECTIONS.index(b["dir"])]
            now = (q,) + row[:min(2, b["range_left"])]
            later = row[2:min(4, b["range_left"])]
            if b["owner"] == self.id:
                for r in now:
                    friendly[r] += 1
            else:
                for r in now:
                    hard[r] += 1
                for r in later:
                    future[r] += 1

        route = self.route(p, occupied)
        goal = self.choose_goal(p, hp, energy, tick, route, enemies)
        center_dist = self.dist[self.center]
        late = tick >= 365
        contest = any(center_dist[r] == 1 for r in occupied)
        if self.center_attempt and center_dist[p] == 1 and contest:
            self.center_blocks += 1
        elif not contest or center_dist[p] != 1:
            self.center_blocks = 0
        center_owned = p == self.center
        center_open = self.center not in occupied
        need_center = late and center_open
        goal_dist = self.dist[goal]
        pads = self.pads
        forecast = []
        for e, q in enemies:
            line = self.line[p].get(q)
            category = self.previous[e["id"]][2]
            a, b = self.profile[e["id"]][category]
            stay = a / (a+b)
            options = [r for r in self.step[q] if r >= 0 and r != p and r not in occupied]
            if not options:
                stay = 1.
            weights = []
            for r in options:
                weight = 1.
                if friendly[r]:
                    weight *= .42
                if late and center_dist[r] < center_dist[q]:
                    weight *= 2.6
                if r == self.center and self.center_blocks >= 2:
                    weight *= 8
                elif self.dist[p][r] < self.dist[p][q]:
                    weight *= 1.4
                weights.append(weight)
            denom = sum(weights) or 1.
            if self.center_blocks >= 2 and self.center in options:
                stay = min(stay, .23)
            distribution = [(q, stay)] + [(r, (1-stay)*v/denom)
                                          for r, v in zip(options, weights)]
            # A visible, immediate shot is the primary risk of holding still.
            fire_chance = min(.88, .27 + stay * .65) if line and e["energy"] >= 2 else 0.
            forecast.append((e, q, distribution, fire_chance))

        candidates = [(WAIT, p, -1)]
        candidates.extend((MOVES[d], q, -1) for d, q in enumerate(self.step[p])
                          if q >= 0 and q not in occupied)
        if energy >= 2:
            immediate = any(fire_chance > .36 and self.line[r][p][1] <= 2
                            for _, r, _, fire_chance in forecast)
            if hard[p] or (immediate and (hp <= 30 or (center_owned and tick >= 420))):
                candidates.append((SHIELD, p, -1))
            for d, row in enumerate(self.rays[p]):
                if any(r in row for _, _, distribution, _ in forecast for r, _ in distribution):
                    candidates.append((FIRES[d], p, d))

        best, best_score = WAIT, -float("inf")
        for action, q, shot_dir in candidates:
            shield = action is SHIELD
            moving = q != p
            score = self.rng.random() * .15
            zone = 0 if self.zone(q, tick) else 5
            incoming = 0 if shield else hard[q] * 15
            if moving:
                for _, _, distribution, _ in forecast:
                    collision = next((prob for r, prob in distribution if r == q), 0.)
                    incoming += collision * 15 * (hard[p]-hard[q])
            score -= 1.16 * incoming + zone * 1.22
            if incoming + zone >= hp:
                score -= 65
            if future[q] and not any(r >= 0 and r not in occupied and not future[r]
                                     for r in self.step[q]):
                score -= 5
            if action[0] in ("fire", "shield"):
                score -= max(.65, 3.8-energy*.30)
            if q in pads and self.ready.get(q, tick+1) <= tick:
                value = min(30, 100-hp+int(incoming)) if pads[q] == "H" else min(5, 10-energy)*2.4
                score += value * (.72 if self.ready[q] == tick else .44)

            if need_center:
                score += (5.8 if tick >= 411 else 3.3) * (center_dist[p]-center_dist[q])
                if q == self.center:
                    score += 7
            elif not center_owned or not late:
                score += 1.65 * (goal_dist[p]-goal_dist[q])
            if center_owned and late and moving:
                score -= 7.5 if tick < 425 else 23
            if moving and tick - self.visits.get(q, -100) <= 3:
                score -= .7

            for e, r, distribution, fire_chance in forecast:
                attack = self.line[r].get(q)
                current = self.line[r].get(p)
                if attack and not shield and e["energy"] >= 2:
                    direction, gap = attack
                    if current and direction == current[0]:
                        threat = fire_chance * (15 if gap <= 2 else 3.0 / gap)
                        if moving:
                            threat *= .82
                        score -= threat * (1.15 if hp > 20 else 2.5)
                    elif gap <= 2:
                        score -= 2.7
                    if moving and gap <= 4:
                        escapes = sum(s >= 0 and s not in occupied and s not in self.line[r]
                                      for s in self.step[q])
                        if not escapes:
                            score -= 4
                if shot_dir >= 0:
                    row = self.rays[p][shot_dir]
                    if (self.center in row[:2] and self.center_blocks >= 2
                            and tick >= 420 and center_dist[r] == 1
                            and hp <= e["hp"] and self.rng.random() < .11):
                        score += 9
                    for s, chance in distribution:
                        if s not in row:
                            continue
                        gap = row.index(s)+1
                        lifetime = (gap-1)//2
                        # A stationary target can sidestep after seeing a slower shot.
                        exits = sum(v >= 0 and v not in row and v != p for v in self.step[s])
                        hit = (1. if not lifetime else
                               (.64 if not exits else .39) ** lifetime)
                        if friendly[s]:
                            hit *= .62 if e["hp"] > 15 else .15
                        if center_dist[s] == 0 and tick >= 413:
                            hit = max(hit, .60)
                        reward = 27 if e["hp"] <= 15 else 17
                        if tick >= 425 and not center_owned:
                            reward += 9
                        score += chance * hit * reward
                elif moving and energy >= 2:
                    # Prefer cells that threaten the opponent's likely next position.
                    for s, chance in distribution:
                        line = self.line[q].get(s)
                        if line and line[1] <= 3:
                            score += chance * (2.6 if line[1] <= 2 else 1.0)
            if score > best_score:
                best, best_score = action, score
        self.center_attempt = (best[0] == "move" and
                               self.step[p][DIRECTIONS.index(best[1])] == self.center)
        return best

    def choose_goal(self, p, hp, energy, tick, route, enemies):
        center = self.center
        cd = self.dist[center]
        if tick >= 365 and route[center] < INF:
            return center
        target = None
        if enemies:
            target = min((q for _, q in enemies), key=self.dist[p].__getitem__)
        elif self.last_enemy and tick - self.last_enemy[0] <= 10:
            target = self.last_enemy[1]
        goal, best = p, -float("inf")
        for q in self.floor:
            d = route[q]
            if d == INF:
                continue
            arrival = tick + max(1, d)
            if not self.zone(q, arrival + (5 if d else 2)):
                continue
            value = 5.5 - .22*cd[q] - .31*d
            if not self.zone(q, arrival+19):
                value -= 4
            if target is not None:
                gap = self.dist[target][q]
                value += 7.0 - .55*gap
                line = self.line[q].get(target)
                if line and energy >= 2:
                    value += 4.0 if line[1] <= 2 else max(0., 2.0-.25*line[1])
                if gap == 0:
                    value -= 4
            if q in self.pads:
                ready = self.ready.get(q, 17 if tick < 17 else tick)
                wait = max(0, ready-arrival)
                benefit = (min(30, 100-hp)*.52 if self.pads[q] == "H"
                           else min(5, 10-energy)*1.95)
                value += max(0., benefit-.74*d-.8*wait)
            if tick >= 365:
                value -= .8*cd[q]
            if value > best:
                goal, best = q, value
        return goal

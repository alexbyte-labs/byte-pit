"""Byte Pit champion bot.

Core ideas
----------
- Dodge every incoming bolt by stepping off its line (shield only as a last resort).
- Fire only high-percentage shots: point-blank, at cornered / zone-trapped / low-energy
  enemies, or as a kill shot. Otherwise reposition to create the shot.
- Track enemy velocity and lead moving targets along a firing line.
- Path through cover and away from enemy firing lanes.
- Contest energy/health pads with proper active-state and respawn tracking.
- Respect the shrinking zone; seize and hold the centre in the endgame.
- Play to the score: protect an HP lead late, force fights when behind.
"""
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
DIR_LIST = ("N", "E", "S", "W")


class Bot:
    def __init__(self, info):
        self.w = info["width"]
        self.h = info["height"]
        self.walls = frozenset((x, y) for y, row in enumerate(info["grid"])
                               for x, ch in enumerate(row) if ch == "#")
        self.pads = [tuple(p["pos"]) for p in info["pads"]]
        self.pad_kind = {tuple(p["pos"]): p["kind"] for p in info["pads"]}
        self.my_id = info["id"]
        self.n_robots = info["n_robots"]
        self.center = (self.w // 2, self.h // 2)
        self.max_range = info["const"].get("BOLT_RANGE", 12)
        # memory
        self.foes = {}        # id -> {"pos","tick","hp","energy","vel"}
        self.pad_mem = {}     # pos -> {"active":bool,"tick":int,"taken":int or None}
        self.my_hp_prev = None
        self.my_en_prev = None

    # ---------------------------------------------------------------- geometry
    def free(self, c):
        return 0 <= c[0] < self.w and 0 <= c[1] < self.h and c not in self.walls

    def clear_line(self, a, b):
        if a == b:
            return False
        (x0, y0), (x1, y1) = a, b
        if x0 == x1:
            lo, hi = (y0, y1) if y0 < y1 else (y1, y0)
            for y in range(lo + 1, hi):
                if (x0, y) in self.walls:
                    return False
            return True
        if y0 == y1:
            lo, hi = (x0, x1) if x0 < x1 else (x1, x0)
            for x in range(lo + 1, hi):
                if (x, y0) in self.walls:
                    return False
            return True
        return False

    def shot_dir(self, a, b):
        if a == b or not self.clear_line(a, b):
            return None
        ax, ay = a
        bx, by = b
        if ax == bx:
            dist = abs(by - ay)
            d = "S" if by > ay else "N"
        elif ay == by:
            dist = abs(bx - ax)
            d = "E" if bx > ax else "W"
        else:
            return None
        if dist > self.max_range:
            return None
        return d

    def bfs_first(self, start, goal, avoid=frozenset()):
        if start == goal:
            return None
        prev = {start: None}
        dq = deque([start])
        while dq:
            cur = dq.popleft()
            if cur == goal:
                break
            for d in DIR_LIST:
                dx, dy = DIRS[d]
                n = (cur[0] + dx, cur[1] + dy)
                if n in prev or not self.free(n):
                    continue
                if n in avoid and n != goal:
                    continue
                prev[n] = (cur, d)
                dq.append(n)
        if goal not in prev:
            return None
        cur = goal
        while prev[cur] is not None and prev[cur][0] != start:
            cur = prev[cur][0]
        return prev[cur][1] if prev[cur] else None

    def in_zone(self, c, z):
        return z[0] <= c[0] <= z[2] and z[1] <= c[1] <= z[3]

    def zone_goal(self, me, z):
        best, bd = None, 1 << 30
        for y in range(z[1], z[3] + 1):
            for x in range(z[0], z[2] + 1):
                dist = abs(x - me[0]) + abs(y - me[1])
                if dist < bd:
                    bd, best = dist, (x, y)
        return best

    def free_nbrs(self, c):
        n = 0
        for d in DIR_LIST:
            dx, dy = DIRS[d]
            if self.free((c[0] + dx, c[1] + dy)):
                n += 1
        return n

    # ---------------------------------------------------------------- memory
    def remember(self, obs):
        tick = obs["tick"]
        for e in obs["enemies"]:
            eid = e["id"]
            pos = tuple(e["pos"])
            rec = self.foes.get(eid)
            vel = (0, 0)
            if rec is not None:
                dx, dy = pos[0] - rec["pos"][0], pos[1] - rec["pos"][1]
                if abs(dx) <= 1 and abs(dy) <= 1:
                    vel = (dx, dy)
            self.foes[eid] = {"pos": pos, "tick": tick, "hp": e["hp"],
                              "energy": e["energy"], "vel": vel}
        for p in obs["pads"]:
            pos = tuple(p["pos"])
            mem = self.pad_mem.get(pos)
            if mem is None or mem["tick"] != tick or mem["active"] != p["active"]:
                if mem is not None and mem["active"] and not p["active"]:
                    # pad we saw active is now gone -> someone took it this tick
                    self.pad_mem[pos] = {"active": False, "tick": tick, "taken": tick}
                else:
                    self.pad_mem[pos] = {"active": p["active"], "tick": tick,
                                         "taken": mem["taken"] if mem else None}
        me = obs["me"]
        # detect that we took a pad (hp/energy jumped)
        if self.my_hp_prev is not None:
            dhp = me["hp"] - self.my_hp_prev
            den = me["energy"] - self.my_en_prev
            if dhp >= 30 or den >= 5:
                # we stood on an active pad; mark it taken now
                for pos in self.pads:
                    mem = self.pad_mem.get(pos)
                    if mem and mem["active"] and mem["tick"] <= tick:
                        # only the pad we are standing on
                        if pos == tuple(me["pos"]):
                            self.pad_mem[pos] = {"active": False, "tick": tick, "taken": tick}
        self.my_hp_prev = me["hp"]
        self.my_en_prev = me["energy"]

    def pad_live(self, pos, tick):
        """Best guess whether a pad is active now."""
        mem = self.pad_mem.get(pos)
        if mem is None:
            return tick >= 45
        if mem["active"]:
            return True
        taken = mem.get("taken")
        if taken is not None:
            return tick >= taken + 40
        # seen inactive, never confirmed taken: live once past activation window
        return tick >= 45

    # ---------------------------------------------------------------- threats
    def threats(self, obs, me):
        avoid = set()
        hit = False
        for b in obs["bolts"]:
            if b["owner"] == self.my_id:
                continue
            bx, by = b["pos"]
            dx, dy = DIRS[b["dir"]]
            avoid.add((bx, by))
            avoid.add((bx + dx, by + dy))
            avoid.add((bx + 2 * dx, by + 2 * dy))
            if me == (bx, by) or me == (bx + dx, by + dy) or me == (bx + 2 * dx, by + 2 * dy):
                hit = True
        return avoid, hit

    def lane_weight(self, c, foes, max_range):
        """How exposed cell c is: sum over enemies that could shoot it right now."""
        w = 0.0
        for e in foes:
            if e["energy"] < 2:
                continue
            pos = e["pos"]
            dist = abs(pos[0] - c[0]) + abs(pos[1] - c[1])
            if dist <= max_range and self.clear_line(c, pos):
                w += 1.0
        return w

    # ---------------------------------------------------------------- main
    def act(self, obs):
        self.remember(obs)
        me = obs["me"]
        me_pos = tuple(me["pos"])
        hp, energy = me["hp"], me["energy"]
        tick = obs["tick"]
        zone = obs["zone"]
        foes = [{"id": e["id"], "pos": tuple(e["pos"]), "hp": e["hp"], "energy": e["energy"]}
                for e in obs["enemies"]]
        avoid, hit = self.threats(obs, me_pos)

        # 1. survive an incoming bolt
        if hit:
            act = self.dodge(me_pos, avoid, obs, foes, zone)
            if act is not None:
                return act
            if energy >= 2:
                return ["shield"]
            return ["wait"]

        # 2. never linger outside the zone
        if not self.in_zone(me_pos, zone):
            goal = self.zone_goal(me_pos, zone)
            d = self.bfs_first(me_pos, goal, avoid=avoid)
            if d is not None:
                return ["move", d]
            for dd in DIR_LIST:
                dx, dy = DIRS[dd]
                c = (me_pos[0] + dx, me_pos[1] + dy)
                if self.in_zone(c, zone) and self.free(c) and c not in avoid:
                    return ["move", dd]
            # no safe step this tick (safe cell likely held by an enemy): fall
            # through to combat so we attack the blocker instead of dying passively

        # 3. combat / positioning
        act = self.combat(obs, me_pos, hp, energy, tick, zone, avoid, foes)
        if act is not None:
            return act

        # 4. pads
        act = self.pad_move(me_pos, hp, energy, tick, zone, avoid, foes)
        if act is not None:
            return act

        # 5. endgame: hold the centre
        if tick >= 370 and self.in_zone(self.center, zone):
            if self.center != me_pos:
                d = self.bfs_first(me_pos, self.center, avoid=avoid)
                if d is not None:
                    return ["move", d]

        # 6. roam toward contact
        return self.roam(me_pos, tick, zone, avoid, foes)

    # ---------------------------------------------------------------- dodge
    def dodge(self, me_pos, avoid, obs, foes, zone):
        best, best_s = None, -1e9
        occ = {e["pos"] for e in foes}
        for d in DIR_LIST:
            dx, dy = DIRS[d]
            c = (me_pos[0] + dx, me_pos[1] + dy)
            if not self.free(c) or c in avoid or c in occ:
                continue
            s = 0.0
            if self.in_zone(c, zone):
                s += 10
            s += 0.1 * self.free_nbrs(c)
            s -= 5.0 * self.lane_weight(c, foes, self.max_range)
            if s > best_s:
                best_s, best = s, d
        return ["move", best] if best is not None else None

    # ---------------------------------------------------------------- combat
    def combat(self, obs, me_pos, hp, energy, tick, zone, avoid, foes):
        if not foes:
            return None
        target = self.pick_target(me_pos, foes)
        if target is None:
            return None
        erec = self.foes.get(target["id"], {})
        epos = target["pos"]
        evel = erec.get("vel", (0, 0))
        ehp = target["hp"]
        eenergy = target["energy"]

        # --- fire if a good shot exists (current cell, then predicted cell)
        if energy >= 2:
            best_d, best_p = None, 0.0
            aims = [epos]
            pred = (epos[0] + evel[0], epos[1] + evel[1])
            if pred != epos and self.free(pred) and self.in_zone(pred, zone):
                aims.append(pred)
            for aim in aims:
                d = self.shot_dir(me_pos, aim)
                if d is None:
                    continue
                dist = abs(aim[0] - me_pos[0]) + abs(aim[1] - me_pos[1])
                p = self.hit_prob(me_pos, aim, target, evel, dist, tick, zone)
                if p > best_p:
                    best_p, best_d = p, d
            if best_d is not None and self.want_fire(best_p, ehp, eenergy, hp, energy):
                return ["fire", best_d]

        # --- otherwise reposition to a firing spot
        if self.in_zone(me_pos, zone):
            goal = self.firing_goal(me_pos, epos, evel, zone, avoid, foes, target["id"])
            if goal is not None and goal != me_pos:
                d = self.bfs_first(me_pos, goal, avoid=avoid)
                if d is not None:
                    return ["move", d]
        return None

    def want_fire(self, p, ehp, eenergy, hp, energy):
        if ehp <= 15:
            return p >= 0.30          # kill shot
        if eenergy < 2:
            return p >= 0.40          # they can't shoot back or shield
        if hp < 35:
            return p >= 0.60          # don't trade when hurt
        return p >= 0.50

    def hit_prob(self, me_pos, aim, target, evel, dist, tick, zone):
        if dist <= 1:
            p = 0.55
        elif dist == 2:
            p = 0.50
        elif dist <= 4:
            p = 0.35
        elif dist <= 7:
            p = 0.20
        else:
            p = 0.10
        mdx = me_pos[0] - aim[0]
        mdy = me_pos[1] - aim[1]
        # perpendicular enemy movement dodges the bolt
        if mdx != 0 and mdy == 0 and evel[1] != 0:
            p -= 0.25
        if mdy != 0 and mdx == 0 and evel[0] != 0:
            p -= 0.25
        # enemy moving toward me along the line moves into the bolt
        if mdx != 0 and mdy == 0 and evel[0] != 0 and (evel[0] > 0) == (mdx > 0):
            p += 0.15
        if mdy != 0 and mdx == 0 and evel[1] != 0 and (evel[1] > 0) == (mdy > 0):
            p += 0.15
        epos = target["pos"]
        # cornered: few escape squares
        if self.free_nbrs(epos) <= 2:
            p += 0.20
        # zone-trapped: every escape leads outside the safe zone (late game)
        elif tick >= 150:
            escapes = 0
            for d in DIR_LIST:
                dx, dy = DIRS[d]
                c = (epos[0] + dx, epos[1] + dy)
                if self.free(c) and self.in_zone(c, zone):
                    escapes += 1
            if escapes == 0:
                p += 0.25
        if target["energy"] < 2:
            p += 0.10
        return max(0.04, min(0.95, p))

    def pick_target(self, me_pos, foes):
        best, best_s = None, -1e9
        for e in foes:
            pos = e["pos"]
            dist = abs(pos[0] - me_pos[0]) + abs(pos[1] - me_pos[1])
            s = 0.0
            s += (100 - e["hp"]) * 0.5
            s -= dist * 1.4
            s -= e["energy"] * 1.0
            others = [o for o in foes if o["id"] != e["id"]]
            if self.lane_weight(pos, others, self.max_range) > 0.5:
                s -= 6.0
            if s > best_s:
                best_s, best = s, e
        return best

    def firing_goal(self, me_pos, epos, evel, zone, avoid, foes, tid):
        ex, ey = epos
        cands = []
        for x in range(self.w):
            c = (x, ey)
            if c[0] != ex and self.free(c) and self.clear_line(c, epos):
                cands.append(c)
        for y in range(self.h):
            c = (ex, y)
            if c[1] != ey and self.free(c) and self.clear_line(c, epos):
                cands.append(c)
        others = [f for f in foes if f["id"] != tid]
        best, best_s = None, -1e9
        for c in cands:
            if not self.in_zone(c, zone) or c in avoid:
                continue
            dist = abs(c[0] - ex) + abs(c[1] - ey)
            if dist < 1 or dist > 8:
                continue
            s = 0.0
            s -= abs(dist - 2.5) * 4.0
            s -= (abs(c[0] - me_pos[0]) + abs(c[1] - me_pos[1])) * 1.0
            s -= 6.0 * self.lane_weight(c, others, self.max_range)
            s += 0.1 * self.free_nbrs(c)
            if s > best_s:
                best_s, best = s, c
        return best

    # ---------------------------------------------------------------- pads
    def pad_move(self, me_pos, hp, energy, tick, zone, avoid, foes):
        best, best_goal, best_val = None, None, 0.0
        for pos in self.pads:
            if not self.pad_live(pos, tick):
                continue
            kind = self.pad_kind[pos]
            if kind == "H" and hp > 75:
                continue
            if kind == "E" and energy > 7:
                continue
            dist = abs(pos[0] - me_pos[0]) + abs(pos[1] - me_pos[1])
            if dist > 14:
                continue
            base = 30 if kind == "H" else 6
            if kind == "H":
                base = 10 + (75 - hp) * 0.5      # more valuable when hurt
            val = base - dist * 1.2
            # contest: if an enemy is closer to a valuable pad, still go if close
            if val > best_val:
                best_val, best_goal = val, pos
        if best_goal is None:
            return None
        d = self.bfs_first(me_pos, best_goal, avoid=avoid)
        return ["move", d] if d is not None else None

    # ---------------------------------------------------------------- roam
    def roam(self, me_pos, tick, zone, avoid, foes):
        goal = self.center
        if not self.in_zone(goal, zone):
            goal = self.zone_goal(goal, zone)
        if self.foes:
            near = min(self.foes.values(),
                       key=lambda r: abs(r["pos"][0] - me_pos[0]) + abs(r["pos"][1] - me_pos[1]))
            if abs(near["pos"][0] - me_pos[0]) + abs(near["pos"][1] - me_pos[1]) <= 11:
                goal = near["pos"]
        d = self.bfs_first(me_pos, goal, avoid=avoid)
        return ["move", d] if d is not None else ["wait"]
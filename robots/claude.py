"""Byte Pit robot: one-tick lookahead against modelled enemy actions + positional heuristics."""
from collections import deque
import itertools
import time

D = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
DN = ("N", "E", "S", "W")
PERP = {"N": ("E", "W"), "S": ("E", "W"), "E": ("N", "S"), "W": ("N", "S")}
DMG = 15


def zone_at(tick, w=25, h=15):
    m = 0 if tick < 150 else (tick - 150) // 25 + 1
    cx, cy = w // 2, h // 2
    mx = min(m, cx)
    my = min(m, cy - 2) if mx <= cx - 2 else cy - (cx - mx)
    return (mx, my, w - 1 - mx, h - 1 - my)


class Bot:
    def __init__(self, info):
        self.me_id = info["id"]
        self.w, self.h = info["width"], info["height"]
        self.walls = {(x, y) for y, row in enumerate(info["grid"]) for x, ch in enumerate(row) if ch == "#"}
        self.center = (self.w // 2, self.h // 2)
        self.pads = {tuple(p["pos"]): {"kind": p["kind"], "avail": None, "react": 0, "seen": False} for p in info["pads"]}
        self.pad_dist = {p: self.bfs(p) for p in self.pads}
        self.cdist = self.bfs(self.center)
        self.last = {}          # enemy id -> (pos, tick, hp, energy)
        self.shots = 0
        self.hits = 0
        self.prev_fired = False
        self.prev_pos = None
        self.prev_prev = None
        self.t0 = 0

    # ------------------------------------------------------------ helpers
    def free(self, c):
        return 0 <= c[0] < self.w and 0 <= c[1] < self.h and c not in self.walls

    def bfs(self, src, block=None):
        dist = {src: 0}
        dq = deque([src])
        while dq:
            c = dq.popleft()
            for dx, dy in D.values():
                n = (c[0] + dx, c[1] + dy)
                if n not in dist and self.free(n):
                    dist[n] = dist[c] + 1
                    dq.append(n)
        return dist

    def lined(self, a, b):
        """Direction to shoot from a to b if aligned with clear path and in range, else None."""
        if a == b:
            return None
        if a[0] == b[0]:
            d = "S" if b[1] > a[1] else "N"
            n = abs(b[1] - a[1])
        elif a[1] == b[1]:
            d = "E" if b[0] > a[0] else "W"
            n = abs(b[0] - a[0])
        else:
            return None
        if n > 12:
            return None
        dx, dy = D[d]
        for i in range(1, n):
            if (a[0] + dx * i, a[1] + dy * i) in self.walls:
                return None
        return d

    def can_dodge(self, pos, d, occ):
        for p in PERP[d]:
            c = (pos[0] + D[p][0], pos[1] + D[p][1])
            if self.free(c) and c not in occ:
                return True
        return False

    # ------------------------------------------------------------ simulation
    def sim(self, robots, bolts, acts, t):
        """robots: dict id -> [pos, hp, en]; acts: id -> action tuple. Returns new robots, bolts, dmg dict."""
        R = {i: list(r) for i, r in robots.items()}
        shield = set()
        for i, r in R.items():
            a = acts[i]
            if a[0] == "shield" and r[2] >= 2:
                r[2] -= 2
                shield.add(i)
            elif a[0] == "shield":
                acts[i] = ("wait",)
        occ = {r[0] for r in R.values()}
        want = {}
        for i, r in R.items():
            a = acts[i]
            if a[0] == "move":
                c = (r[0][0] + D[a[1]][0], r[0][1] + D[a[1]][1])
                if self.free(c) and c not in occ:
                    want[i] = c
        tg = list(want.values())
        for i, c in want.items():
            if tg.count(c) == 1:
                R[i][0] = c
        new = []
        for i, r in R.items():
            a = acts[i]
            if a[0] == "fire" and r[2] >= 2:
                r[2] -= 2
                new.append((r[0], a[1], i, 12))
        at = {r[0]: i for i, r in R.items()}
        dmg = {i: 0 for i in R}
        dealt = {i: 0 for i in R}

        def strike(pos, owner):
            v = at.get(pos)
            if v is None or v == owner:
                return False
            if v not in shield:
                R[v][1] -= DMG
                dmg[v] += DMG
                dealt[owner] = dealt.get(owner, 0) + DMG
            return True

        live = []
        for b in bolts:
            if not strike(b[0], b[2]):
                live.append(b)
        live += new
        for _ in range(2):
            nxt = []
            for pos, d, o, left in live:
                c = (pos[0] + D[d][0], pos[1] + D[d][1])
                if not self.free(c):
                    continue
                left -= 1
                if strike(c, o):
                    continue
                if left <= 0:
                    continue
                nxt.append((c, d, o, left))
            live = nxt
        # pads
        for p, st in self.pads.items():
            i = at.get(p)
            if i is not None and R[i][1] > 0 and self.pad_avail(p, t):
                if st["kind"] == "E":
                    R[i][2] = min(10, R[i][2] + 5)
                else:
                    R[i][1] = min(100, R[i][1] + 30)
        z = zone_at(t)
        for i, r in R.items():
            if not (z[0] <= r[0][0] <= z[2] and z[1] <= r[0][1] <= z[3]):
                r[1] -= 5
                dmg[i] += 5
        if t % 4 == 0:
            for r in R.values():
                r[2] = min(10, r[2] + 1)
        return R, live, dmg, dealt

    def pad_avail(self, p, t):
        st = self.pads[p]
        if st["avail"] is True:
            return True
        if st["avail"] is False:
            return t >= st["react"]
        # unknown (never seen)
        return t >= 41

    # ------------------------------------------------------------ enemy model
    def threatened(self, pos, bolts, owner):
        """Is robot at pos about to be hit by a bolt (not its own) next tick if it stays?"""
        for b in bolts:
            if b[2] == owner:
                continue
            c = b[0]
            for k in range(3):
                if c == pos:
                    return True
                c = (c[0] + D[b[1]][0], c[1] + D[b[1]][1])
                if c in self.walls:
                    break
        return False

    def enemy_cands(self, e, robots, bolts, t, others_pos):
        pos, hp, en = robots[e]
        occ = {r[0] for r in robots.values()}
        moves = []
        for d in DN:
            c = (pos[0] + D[d][0], pos[1] + D[d][1])
            if self.free(c) and c not in occ:
                moves.append(d)
        out = []
        if self.threatened(pos, bolts, e):
            safe = []
            for d in moves:
                c = (pos[0] + D[d][0], pos[1] + D[d][1])
                if not self.threatened(c, bolts, e):
                    safe.append(("move", d))
            if en >= 2:
                safe.append(("shield",))
            if not safe:
                safe = [("wait",)]
            # dodging bots may also fire back
            res = [(a, 1.0) for a in safe]
            return res
        # nearest target: me (or any non-self robot)
        tgt = None
        bd = 99
        for i, r in robots.items():
            if i == e:
                continue
            dd = abs(r[0][0] - pos[0]) + abs(r[0][1] - pos[1])
            if dd < bd:
                bd, tgt = dd, i
        weights = {}
        if tgt is not None:
            for i, r in robots.items():
                if i == e:
                    continue
                d = self.lined(pos, r[0])
                if d and en >= 2:
                    weights[("fire", d)] = weights.get(("fire", d), 0) + 0.5
                    # a sidestep out of the line
                    for p in PERP[d]:
                        if p in moves:
                            weights[("move", p)] = weights.get(("move", p), 0) + 0.12
            # approach
            dist = self.bfs_cached(robots[tgt][0])
            best = None
            for d in moves:
                c = (pos[0] + D[d][0], pos[1] + D[d][1])
                v = dist.get(c, 99)
                if best is None or v < best[0]:
                    best = (v, d)
            if best:
                weights[("move", best[1])] = weights.get(("move", best[1]), 0) + 0.3
        weights[("wait",)] = weights.get(("wait",), 0) + 0.15
        if en >= 2:
            weights[("shield",)] = 0.03
        tot = sum(weights.values())
        res = sorted(((a, w / tot) for a, w in weights.items()), key=lambda x: -x[1])
        return res[:4]

    def bfs_cached(self, src):
        c = self._bc.get(src)
        if c is None:
            c = self._bc[src] = self.bfs(src)
        return c

    # ------------------------------------------------------------ evaluation
    def zone_dist(self, pos, z):
        dx = max(z[0] - pos[0], 0, pos[0] - z[2])
        dy = max(z[1] - pos[1], 0, pos[1] - z[3])
        return dx + dy

    def evaluate(self, R, bolts, dmg, dealt, t, me, ens, goal):
        mp, mhp, men = R[me]
        if mhp <= 0:
            alive_e = [e for e in ens if R[e][1] > 0]
            return -1000 - (0 if alive_e else 0)
        sc = 0.0
        # hp
        sc += mhp * 1.1
        occ = {r[0] for r in R.values()}
        alive_e = [e for e in ens if R[e][1] > 0]
        for e in ens:
            if R[e][1] <= 0:
                sc += 120
            else:
                sc -= R[e][1] * 1.0 / max(1, len(ens)) * (1 if len(ens) == 1 else 1.4)
        # energy
        sc += 1.4 * min(men, 8) + 0.5 * max(0, min(men, 10) - 8)
        # zone
        tl = t + 1
        zn = zone_at(tl + 4)
        sc -= 2.0 * self.zone_dist(mp, zn)
        sc -= 5.0 * self.zone_dist(mp, zone_at(tl))
        # centre pull (stronger late)
        cd = self.cdist.get(mp, 30)
        wc = 0.04 if t < 150 else (0.25 if t < 300 else 0.8)
        if t >= 400:
            wc = 3.0
        sc -= wc * cd
        # pads
        sc += self.pad_pull(mp, mhp, men, t, [R[e][0] for e in alive_e])
        # bolts pending
        hr = max(0.08, min(0.65, (self.hits + 1.0) / (self.shots + 4.0)))
        for pos, d, o, left in bolts:
            c = pos
            for k in range(min(left, 12)):
                if k > 0:
                    c = (c[0] + D[d][0], c[1] + D[d][1])
                    if c in self.walls:
                        break
                for i, r in R.items():
                    if r[0] != c or i == o or r[1] <= 0:
                        continue
                    near = k <= 2
                    dodge = self.can_dodge(c, d, occ)
                    if i == me:
                        if near:
                            p = 0.2 if (dodge or men >= 2) else 0.95
                        else:
                            p = 0.0 if (dodge or men >= 2) else 0.4
                        sc -= 15 * p * 1.1
                    else:
                        if o == me:
                            if near:
                                p = hr if dodge else (0.8 if r[2] < 2 else 0.5)
                            else:
                                p = 0.05 if dodge else 0.35
                            sc += 15 * p / (1 if len(ens) == 1 else 1)
                        else:
                            pass
        # engagement geometry
        if alive_e:
            nearest = min(alive_e, key=lambda e: abs(R[e][0][0] - mp[0]) + abs(R[e][0][1] - mp[1]))
            ep, ehp, een = R[nearest]
            dm = self.bfs_cached(ep).get(mp, 30)
            # shot opportunities
            if self.lined(mp, ep):
                dd = abs(ep[0] - mp[0]) + abs(ep[1] - mp[1])
                if men >= 2:
                    sc += 2.0
                if een >= 2:
                    sc -= 2.5 if dd > 2 else 4.0
            for e in alive_e:
                if e != nearest and self.lined(mp, R[e][0]) and R[e][2] >= 2:
                    sc -= 1.5
            # distance preference
            advantage = (mhp - ehp) + 4 * (men - een)
            if men >= 2 and (advantage >= -10 or t > 300):
                want = 4
            else:
                want = 7
            sc -= 0.35 * abs(dm - want) if dm > want else 0.35 * (want - dm) * 0.5
        elif goal is not None:
            sc -= 0.5 * goal.get(mp, 40)
        return sc

    def pad_pull(self, mp, mhp, men, t, enemy_pos):
        best = 0.0
        for p, st in self.pads.items():
            arrive = t + 1 + self.pad_dist[p].get(mp, 99)
            if st["avail"] is None:
                # never seen: could be active already; before tick 41 uncertain
                ok = arrive >= 41 or (arrive >= 22 and True)
            elif st["avail"] is True:
                ok = True
            else:
                ok = arrive >= st["react"]
            if not ok:
                continue
            if st["kind"] == "H":
                v = 0.9 * min(30, 100 - mhp)
            else:
                v = 1.6 * min(5, 10 - men)
            if v <= 0:
                continue
            dist = self.pad_dist[p].get(mp, 99)
            # contested
            for ep in enemy_pos:
                de = self.pad_dist[p].get(ep, 99)
                if de + 1 < dist:
                    v *= 0.5
                    break
            val = v * (0.88 ** dist)
            if val > best:
                best = val
        return best

    # ------------------------------------------------------------ main
    def update_pads(self, obs, t):
        for p in obs["pads"]:
            pos = tuple(p["pos"])
            st = self.pads[pos]
            if p["active"]:
                st["avail"] = True
            else:
                if st["avail"] is True or (st["avail"] is None and t > 40):
                    # someone took it recently (or it wasn't us); reactivation unknown
                    st["react"] = t + 20
                elif st["avail"] is None:
                    st["react"] = t + 6
                st["avail"] = False
                if t >= st["react"]:
                    st["react"] = t + 3

    def act(self, obs):
        self.t0 = time.process_time()
        try:
            a = self._act(obs)
        except Exception:
            a = self.fallback(obs)
        return a

    def fallback(self, obs):
        me = tuple(obs["me"]["pos"])
        for d in DN:
            c = (me[0] + D[d][0], me[1] + D[d][1])
            if self.free(c):
                return ["move", d]
        return ["wait"]

    def _act(self, obs):
        t = obs["tick"]
        me = obs["me"]["id"]
        mpos = tuple(obs["me"]["pos"])
        self._bc = {}
        # bookkeeping
        if self.prev_fired:
            self.shots += 1
        self.hits += obs["events"]["hits_scored"]
        # pad taken by me last tick?
        if mpos in self.pads and self.prev_pos == mpos:
            pass
        self.update_pads(obs, t)
        # if I was standing on a pad that is seen inactive now it's handled above; mark my own take
        if mpos in self.pads:
            st = self.pads[mpos]
            if st["avail"] is True or (st["avail"] is None and t > 40):
                pass  # my sim will handle: when we stand here active we take it this tick
        robots = {me: [mpos, obs["me"]["hp"], obs["me"]["energy"]]}
        for e in obs["enemies"]:
            robots[e["id"]] = [tuple(e["pos"]), e["hp"], e["energy"]]
            self.last[e["id"]] = (tuple(e["pos"]), t, e["hp"], e["energy"])
        alive = set(obs["alive"])
        ens = [i for i in robots if i != me]
        bolts = [(tuple(b["pos"]), b["dir"], b["owner"], b["range_left"]) for b in obs["bolts"]]
        # goal for search when nothing visible
        goal = None
        if not ens:
            tgt = None
            bt = -1
            for i, (pos, tt, hp, en) in self.last.items():
                if i in alive and i != me and t - tt < 25 and tt > bt:
                    bt, tgt = tt, pos
            if tgt is None:
                tgt = self.center
            goal = self.bfs_cached(tgt)
        # my candidate actions
        occ = {r[0] for r in robots.values()}
        mine = [("wait",)]
        for d in DN:
            c = (mpos[0] + D[d][0], mpos[1] + D[d][1])
            if self.free(c) and c not in occ:
                mine.append(("move", d))
        en = obs["me"]["energy"]
        if en >= 2:
            for d in DN:
                mine.append(("fire", d))
            mine.append(("shield",))
        # enemy candidate combos
        cands = []
        for e in ens:
            cands.append(self.enemy_cands(e, robots, bolts, t, None))
        combos = [([], 1.0)]
        for cl in cands:
            combos = [(c + [a], w * pw) for c, w in combos for a, pw in cl]
        if len(combos) > 40:
            combos.sort(key=lambda x: -x[1])
            combos = combos[:40]
        tw = sum(w for _, w in combos)
        best = None
        bscore = None
        for ma in mine:
            tot = 0.0
            worst = 1e9
            for combo, w in combos:
                acts = {me: ma}
                for e, a in zip(ens, combo):
                    acts[e] = a
                R, nb, dmg, dealt = self.sim(robots, bolts, acts, t)
                s = self.evaluate(R, nb, dmg, dealt, t, me, ens, goal)
                tot += s * w
                if s < worst:
                    worst = s
            sc = 0.75 * tot / tw + 0.25 * worst
            # anti-dither: slight bonus to not reversing
            if ma[0] == "move" and self.prev_prev is not None:
                c = (mpos[0] + D[ma[1]][0], mpos[1] + D[ma[1]][1])
                if c == self.prev_prev and not ens:
                    sc -= 0.3
            if ma[0] == "wait" and not ens:
                sc -= 0.2
            if bscore is None or sc > bscore:
                bscore, best = sc, ma
        self.prev_fired = best[0] == "fire" and en >= 2
        self.prev_prev = self.prev_pos
        self.prev_pos = mpos
        return list(best)

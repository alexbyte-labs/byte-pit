import math
import random
from collections import deque

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
OPP = {"N": "S", "S": "N", "E": "W", "W": "E"}


class Bot:
    def __init__(self, info):
        self.info = info
        self.id = info["id"]
        self.n_robots = info["n_robots"]
        self.w = info["width"]
        self.h = info["height"]
        self.n = self.w * self.h
        self.const = info["const"]
        self.walls = set()
        self.floor = []
        for y, row in enumerate(info["grid"]):
            for x, ch in enumerate(row):
                if ch == "#":
                    self.walls.add((x, y))
                else:
                    self.floor.append((x, y))
        self.floor_set = set(self.floor)
        self.spawn = tuple(info["spawn"])
        arena_center = (self.w // 2, self.h // 2)
        self.center = arena_center
        sx, sy = self.spawn
        mirrors = [(self.w - 1 - sx, sy), (sx, self.h - 1 - sy), (self.w - 1 - sx, self.h - 1 - sy)]
        self.enemy_spawns = [c for i, c in enumerate(mirrors) if c != self.spawn]
        seed = info["seed"] // 1000
        rng = random.Random(seed)
        self.pads = []
        for p in info["pads"]:
            pos = tuple(p["pos"])
            on = rng.randint(self.const["PAD_FIRST_MIN"], self.const["PAD_FIRST_MAX"])
            self.pads.append({"pos": pos, "kind": p["kind"], "next": on, "known": None,
                              "last_seen": -999, "seen_active": False})
        self.fields = {}
        self.dyn_fields = {}
        center_field = self.field(self.center)
        if self.dist(center_field, self.spawn) >= 999:
            spawn_field = self.field(self.spawn)
            reachable = [c for c in self.floor if self.dist(spawn_field, c) < 999]
            self.center = min(reachable, key=lambda c: (
                abs(c[0] - arena_center[0]) + abs(c[1] - arena_center[1]),
                self.dist(spawn_field, c), c[1], c[0]))
        self.goal = self.center
        self.goal_kind = "center"
        self.goal_age = 0
        self.last_seen = {}
        self.last_enemy_pos = {}
        self.enemy_trend = {}
        self.prev_me = self.spawn
        self.last_action = None
        self.avoid_until = {}
        self.last_damage = 0
        self.pending_pad = None
        self.ever_damaged = False
        self.enemy_stats = {}
        self.prev_enemy_state = {}
        self.shots_seen_by = {}

    def free(self, c):
        return c in self.floor_set

    def inside(self, c, z):
        return z[0] <= c[0] <= z[2] and z[1] <= c[1] <= z[3]

    def zone_for(self, tick):
        start = self.const["ZONE_START"]
        step = self.const["ZONE_STEP"]
        m = 0 if tick < start else (tick - start) // step + 1
        cx, cy = self.w // 2, self.h // 2
        mx = min(m, cx)
        if mx <= cx - 2:
            my = min(m, cy - 2)
        else:
            my = cy - (cx - mx)
        return [mx, my, self.w - 1 - mx, self.h - 1 - my]

    def field(self, goal):
        goal = tuple(goal)
        if goal in self.fields:
            return self.fields[goal]
        dist = [-1] * self.n
        if not self.free(goal):
            self.fields[goal] = dist
            return dist
        gx, gy = goal
        dist[gy * self.w + gx] = 0
        q = deque([goal])
        while q:
            x, y = q.popleft()
            d = dist[y * self.w + x] + 1
            for dx, dy in DIRS.values():
                c = (x + dx, y + dy)
                if not self.free(c):
                    continue
                i = c[1] * self.w + c[0]
                if dist[i] < 0:
                    dist[i] = d
                    q.append(c)
        self.fields[goal] = dist
        return dist

    def dyn_field(self, goal, blocked):
        key = (tuple(goal), tuple(sorted(blocked)))
        if key in self.dyn_fields:
            return self.dyn_fields[key]
        dist = [-1] * self.n
        goal = tuple(goal)
        if not self.free(goal) or goal in blocked:
            return dist
        dist[goal[1] * self.w + goal[0]] = 0
        q = deque([goal])
        while q:
            x, y = q.popleft()
            d = dist[y * self.w + x] + 1
            for dx, dy in DIRS.values():
                c = (x + dx, y + dy)
                if not self.free(c) or c in blocked:
                    continue
                i = c[1] * self.w + c[0]
                if dist[i] < 0:
                    dist[i] = d
                    q.append(c)
        self.dyn_fields[key] = dist
        return dist

    def dist(self, field, c):
        if not self.free(c):
            return 999
        v = field[c[1] * self.w + c[0]]
        return v if v >= 0 else 999

    def line_clear(self, a, b):
        if a == b:
            return True
        if a[0] != b[0] and a[1] != b[1]:
            return False
        dx = 0 if a[0] == b[0] else (1 if b[0] > a[0] else -1)
        dy = 0 if a[1] == b[1] else (1 if b[1] > a[1] else -1)
        c = a
        while c != b:
            c = (c[0] + dx, c[1] + dy)
            if c == b:
                return True
            if c in self.walls:
                return False
        return True

    def shot_dir(self, a, b, limit=None):
        if a == b or (a[0] != b[0] and a[1] != b[1]):
            return None
        if limit is None:
            limit = self.const["BOLT_RANGE"]
        d = abs(a[0] - b[0]) + abs(a[1] - b[1])
        if d > limit or not self.line_clear(a, b):
            return None
        if a[1] == b[1]:
            return "E" if b[0] > a[0] else "W"
        return "S" if b[1] > a[1] else "N"

    def ray(self, a, d, count):
        out = []
        dx, dy = DIRS[d]
        c = a
        for _ in range(count):
            c = (c[0] + dx, c[1] + dy)
            if not self.free(c):
                break
            out.append(c)
        return out

    def bolt_cells(self, bolt):
        pos = tuple(bolt["pos"])
        d = bolt["dir"]
        left = bolt.get("range_left", self.const["BOLT_RANGE"])
        cells = [pos]
        for _ in range(self.const["BOLT_SPEED"]):
            if left <= 0:
                break
            dx, dy = DIRS[d]
            pos = (pos[0] + dx, pos[1] + dy)
            if not self.free(pos):
                break
            cells.append(pos)
            left -= 1
            if left <= 0:
                break
        return cells

    def pad_guess(self, p, now):
        if p["known"] is True:
            return True
        if p["known"] is False and now < p["next"]:
            return False
        return now >= p["next"]

    def note_shield(self, st, tick):
        last = st.get("last_shield")
        if last is not None:
            gap = tick - last
            if 4 <= gap <= 12:
                prev = st.get("shield_gap")
                st["shield_gap"] = gap if prev is None else (3 * prev + gap) / 4.0
        st["last_shield"] = tick

    def shield_due(self, st, now):
        last = st.get("last_shield")
        if last is None or st.get("stay", 0) < 2:
            return False
        gap = st.get("shield_gap", 2 * self.const["REGEN_EVERY"])
        return last + gap - 1 <= now <= last + gap + 1

    def update(self, obs):
        now = obs["tick"]
        me = tuple(obs["me"]["pos"])
        if self.last_action and self.last_action[0] == "move" and me == self.prev_me:
            dx, dy = DIRS[self.last_action[1]]
            failed = (me[0] + dx, me[1] + dy)
            self.avoid_until[failed] = now + 3
        for c, until in list(self.avoid_until.items()):
            if until <= now:
                del self.avoid_until[c]
        if obs.get("events", {}).get("damage_taken", 0) > 0:
            self.ever_damaged = True
        cur_enemy_state = {}
        for e in obs["enemies"]:
            eid = e["id"]
            pos = tuple(e["pos"])
            st = self.enemy_stats.setdefault(eid, {"stay": 0, "shield": 0, "hits": 0, "shots": 0})
            old = self.prev_enemy_state.get(eid)
            if old is not None:
                if old["pos"] == pos:
                    st["stay"] += 1
                else:
                    st["stay"] = 0
                fired_suspect = False
                if self.last_action and self.last_action[0] == "fire" and old["pos"] == pos:
                    hitcells = self.ray(self.prev_me, self.last_action[1], self.const["BOLT_SPEED"])
                    if pos in hitcells:
                        if e["hp"] < old["hp"]:
                            st["hits"] += 1
                        elif e["hp"] == old["hp"]:
                            st["shield"] += 1
                            self.note_shield(st, now - 1)
                            fired_suspect = True
                if old["pos"] == pos and old["energy"] - e["energy"] >= self.const["SHIELD_COST"]:
                    visible_reply = any(b["owner"] == eid for b in obs["bolts"])
                    if (not visible_reply and e["hp"] >= old["hp"] and
                            obs.get("events", {}).get("damage_taken", 0) == 0):
                        self.note_shield(st, now - 1)
                if old["pos"] == pos and old["energy"] - e["energy"] >= self.const["FIRE_COST"]:
                    if e["hp"] < old["hp"] or obs.get("events", {}).get("damage_taken", 0) > 0:
                        st["shots"] += 1
            cur_enemy_state[eid] = {"pos": pos, "hp": e["hp"], "energy": e["energy"]}
        for b in obs["bolts"]:
            if b["owner"] != self.id:
                self.shots_seen_by[b["owner"]] = now
                st = self.enemy_stats.get(b["owner"])
                if st is not None:
                    st["shots"] += 1
        visible_pads = {tuple(p["pos"]): p for p in obs["pads"]}
        for p in self.pads:
            pos = p["pos"]
            if pos in visible_pads:
                a = visible_pads[pos]["active"]
                p["last_seen"] = now
                p["seen_active"] = a
                if a:
                    p["known"] = True
                    if p["next"] > now:
                        p["next"] = now
                else:
                    if p["known"] is True or p["next"] <= now:
                        p["next"] = now + self.const["PAD_RESPAWN"]
                    p["known"] = False
            elif p["known"] is True and now - p["last_seen"] > 12:
                p["known"] = None
        if self.pending_pad is not None:
            pos, taken_tick = self.pending_pad
            for p in self.pads:
                if p["pos"] == pos:
                    p["known"] = False
                    p["next"] = taken_tick + self.const["PAD_RESPAWN"]
            self.pending_pad = None
        self.last_seen = {}
        self.last_enemy_pos = {}
        self.prev_enemy_state = cur_enemy_state
        for e in obs["enemies"]:
            eid = e["id"]
            pos = tuple(e["pos"])
            old = self.last_enemy_pos.get(eid)
            if old is not None:
                if pos == old:
                    self.enemy_trend[eid] = self.enemy_trend.get(eid, (0, 0))
                else:
                    step = (pos[0] - old[0], pos[1] - old[1])
                    if abs(step[0]) + abs(step[1]) == 1:
                        self.enemy_trend[eid] = step
            self.last_seen[eid] = now
            self.last_enemy_pos[eid] = pos
        self.prev_me = me

    def predict_enemy(self, me, e, obs):
        now = obs["tick"]
        pos = tuple(e["pos"])
        ehp = e["hp"]
        een = e["energy"]
        mhp = obs["me"]["hp"]
        z = obs["zone"]
        fz = self.zone_for(min(self.const["MAX_TICKS"], now + 7))
        cf = self.field(self.center)
        active = {(p["pos"], p["kind"]) for p in self.pads if self.pad_guess(p, now)}
        trend = self.enemy_trend.get(e["id"], (0, 0))
        opts = [pos]
        for dx, dy in DIRS.values():
            c = (pos[0] + dx, pos[1] + dy)
            if self.free(c) and c != me:
                opts.append(c)
        scores = {}
        center_weight = 0.10 if now < 150 else (0.35 if now < 300 else 0.9)
        for c in opts:
            s = 0.0
            if c == pos:
                s += 0.35
            if not self.inside(c, z):
                s -= 8.0
            if not self.inside(c, fz):
                s -= 2.5
            dc_new = self.dist(cf, c)
            dc_old = self.dist(cf, pos)
            s += (dc_old - dc_new) * center_weight
            dm_new = abs(c[0] - me[0]) + abs(c[1] - me[1])
            dm_old = abs(pos[0] - me[0]) + abs(pos[1] - me[1])
            aggression = 0.55 if ehp >= mhp else 0.2
            if ehp <= 35:
                aggression = -0.35
            s += (dm_old - dm_new) * aggression
            if c != pos and (c[0] - pos[0], c[1] - pos[1]) == trend:
                s += 0.45
            st = self.enemy_stats.get(e["id"])
            if c == pos and st is not None:
                s += min(8, st["stay"]) * 0.34
            elif st is not None:
                s -= min(8, st["stay"]) * 0.12
            for pp, kind in active:
                if c == pp:
                    if kind == "H" and ehp <= 85:
                        s += 2.8
                    elif kind == "E" and een <= 6:
                        s += 1.8
            sd = self.shot_dir(c, me)
            st = self.enemy_stats.get(e["id"])
            ever_shot = st is None or st["shots"] > 0 or e["id"] in self.shots_seen_by or self.ever_damaged
            if een >= self.const["FIRE_COST"] and sd is not None and (ever_shot or self.enemy_stats.get(e["id"], {}).get("stay", 0) < 3):
                dist = abs(c[0] - me[0]) + abs(c[1] - me[1])
                if dist <= 2:
                    s += 1.15
                else:
                    s += 0.35
            if self.shot_dir(me, c) is not None and obs["me"]["energy"] >= self.const["FIRE_COST"]:
                if abs(c[0] - me[0]) + abs(c[1] - me[1]) <= 2:
                    s -= 1.1
                else:
                    s -= 0.18
            scores[c] = s
        mx = max(scores.values())
        exps = {c: math.exp((s - mx) / 1.15) for c, s in scores.items()}
        total = sum(exps.values())
        move_prob = {c: v / total for c, v in exps.items()}
        stay = move_prob.get(pos, 0.0)
        fire_prob = 0.0
        shield_prob = 0.0
        st = self.enemy_stats.get(e["id"], {"stay": 0, "shield": 0, "hits": 0, "shots": 0})
        incoming_ours = False
        for b in obs["bolts"]:
            if b["owner"] == self.id and pos in self.bolt_cells(b):
                incoming_ours = True
        if stay > 0 and een >= self.const["SHIELD_COST"]:
            our_line = self.shot_dir(me, pos) is not None and obs["me"]["energy"] >= self.const["FIRE_COST"]
            sshare = 0.0
            if incoming_ours:
                sshare = 0.62
            elif our_line:
                sshare = 0.035 + 0.13 * min(5, st["shield"])
                if st["shield"] >= 2 and st["stay"] >= 4:
                    sshare += 0.08
            if self.shield_due(st, now):
                sshare = max(sshare, 0.88)
            if sshare > 0:
                shield_prob = stay * min(0.82, sshare)
                stay -= shield_prob
        if stay > 0 and een >= self.const["FIRE_COST"]:
            sd_now = self.shot_dir(pos, me)
            ever_shot = st["shots"] > 0 or e["id"] in self.shots_seen_by or self.ever_damaged
            if sd_now is not None and (ever_shot or st["stay"] < 3):
                dd = abs(pos[0] - me[0]) + abs(pos[1] - me[1])
                fshare = 0.72 if dd <= 2 else 0.48
                fire_prob = stay * fshare
                stay -= fire_prob
        move_prob[pos] = stay
        for k in move_prob:
            if k == pos:
                continue
            move_prob[k] = move_prob[k]
        return {"id": e["id"], "pos": pos, "dest": move_prob, "fire": fire_prob, "shield": shield_prob,
                "hp": ehp, "energy": een, "shots": st["shots"]}

    def pad_choice(self, obs, me):
        now = obs["tick"]
        hp = obs["me"]["hp"]
        en = obs["me"]["energy"]
        fz = self.zone_for(min(self.const["MAX_TICKS"], now + 9))
        best, best_score = None, -999.0
        for p in self.pads:
            pos = p["pos"]
            if now > 330 and not self.inside(pos, fz):
                continue
            field = self.field(pos)
            d = self.dist(field, me)
            if d >= 999:
                continue
            avail = now
            wait = 0
            if not self.pad_guess(p, now):
                avail = max(now, p["next"])
                wait = max(0, avail - (now + d))
            wait_cap = 14 if p["kind"] == "H" and hp <= 40 else 8
            if wait > wait_cap:
                continue
            if p["kind"] == "H":
                value = min(self.const["PAD_HEAL"], max(0, self.const["HP_MAX"] - hp)) * 1.9
                if hp >= 96:
                    value = 0.0
                if hp <= 65:
                    value += 12.0
            else:
                value = min(self.const["PAD_ENERGY"], max(0, self.const["ENERGY_MAX"] - en)) * 3.2
            if value <= 0:
                continue
            score = value - 0.85 * d - (0.55 if p["kind"] == "H" else 0.95) * wait
            if not self.inside(pos, fz):
                score -= 10.0
            if score > best_score:
                best, best_score = p, score
        if best is not None and best_score > 3.0 and (now >= 75 or en <= 3 or hp <= 65):
            return best["pos"], "pad"
        return None, None

    def enemy_goal(self, obs, e, me):
        now = obs["tick"]
        z = obs["zone"]
        fz = self.zone_for(min(self.const["MAX_TICKS"], now + 7))
        ep = tuple(e["pos"])
        ehp = e["hp"]
        st = self.enemy_stats.get(e.get("id"), {"stay": 0, "shield": 0, "hits": 0, "shots": 0})
        camping = st["stay"] >= 4
        ever_shot = st["shots"] > 0 or e.get("id") in self.shots_seen_by or self.ever_damaged
        advantage = obs["me"]["hp"] - ehp
        confident = advantage >= 15 or ehp <= 35 or e["energy"] < self.const["SHIELD_COST"]
        desired = 2 if camping else (3 if ehp <= 35 else (5 if obs["me"]["hp"] <= 35 else 4))
        if camping and confident:
            desired = 2
        cf = self.field(ep)
        cm = self.field(me)
        cc = self.field(self.center)
        best, bs = me, -9999.0
        enemy_block = {ep}
        for c in self.floor:
            if c == ep or not self.inside(c, z):
                continue
            if not self.inside(c, fz) and now > 140:
                continue
            de = self.dist(cf, c)
            dm = self.dist(cm, c)
            if de >= 999 or dm >= 999:
                continue
            sd = self.shot_dir(ep, c)
            risk = 0.0
            if sd is not None and e["energy"] >= self.const["FIRE_COST"] and (ever_shot or not camping):
                dd = abs(ep[0] - c[0]) + abs(ep[1] - c[1])
                risk = 5.0 if dd <= 2 else 2.2
            aligned = 0.0
            if self.shot_dir(c, ep) is not None:
                aligned = 1.0
            if camping:
                aligned *= 2.2 if e["energy"] < self.const["SHIELD_COST"] else 1.25
                if confident:
                    risk *= 0.25
                    aligned *= 1.9
            center_pen = 0.0 if now < 260 else self.dist(cc, c) * 0.55
            s = -1.65 * abs(de - desired) - 0.28 * dm - risk + 0.45 * aligned - center_pen
            if c == me:
                s += 0.55
            if s > bs:
                bs, best = s, c
        return best

    def choose_goal(self, obs, me, preds):
        now = obs["tick"]
        z = obs["zone"]
        fz = self.zone_for(min(self.const["MAX_TICKS"], now + 7))
        if now >= 405 or (now >= 370 and not self.inside(me, z)):
            return self.center, "center"
        if not self.inside(me, fz) and now >= 135:
            cc = self.field(self.center)
            best, bd = self.center, 9999
            for c in self.floor:
                if self.inside(c, fz):
                    d = self.dist(cc, c)
                    if d < bd:
                        best, bd = c, d
            return best, "zone"
        pp, pk = self.pad_choice(obs, me)
        if pp is not None:
            return pp, pk
        visible = [p for p in preds if obs["tick"] - self.last_seen.get(p["id"], -999) <= 0]
        if preds:
            e = min(preds, key=lambda q: abs(q["pos"][0] - me[0]) + abs(q["pos"][1] - me[1]))
            if now < 90:
                return self.center, "center"
            if me == self.center and e["pos"] != self.center and now >= 100:
                return self.center, "center"
            return self.enemy_goal(obs, e, me), "enemy"
        recent = None
        for eid, t in self.last_seen.items():
            if now - t <= 14 and eid in self.last_enemy_pos:
                recent = self.last_enemy_pos[eid]
        if recent is not None and self.inside(recent, fz):
            return recent, "last"
        return self.center, "center"

    def score_action(self, action, obs, me, preds, goal, goal_kind, df):
        now = obs["tick"]
        z = obs["zone"]
        kind = action[0]
        if kind in ("fire", "shield") and obs["me"]["energy"] < self.const["FIRE_COST"]:
            return -1e9
        if kind == "move":
            d = action[1]
            dx, dy = DIRS[d]
            dest = (me[0] + dx, me[1] + dy)
            if not self.free(dest) or any(dest == tuple(e["pos"]) for e in obs["enemies"]):
                return -1e9
        else:
            dest = me
        if kind == "move" and self.avoid_until.get(dest, 0) > now:
            if not (dest == self.center and now >= 395):
                return -1e6
        shielded = kind == "shield"
        hp = obs["me"]["hp"]
        energy = obs["me"]["energy"]
        dmg = 0
        hits = 0
        for b in obs["bolts"]:
            if b["owner"] == self.id:
                continue
            if dest in self.bolt_cells(b):
                hits += 1
        dmg += hits * self.const["BOLT_DAMAGE"]
        for e in preds:
            p = e["fire"]
            if p <= 0 or e["energy"] < self.const["FIRE_COST"]:
                continue
            ep = e["pos"]
            for fd in DIRS:
                cells = self.ray(ep, fd, self.const["BOLT_SPEED"])
                if dest in cells:
                    dmg += self.const["BOLT_DAMAGE"] * p
                    break
        if shielded:
            dmg = 0.0
        zone_dmg = 0 if self.inside(dest, z) else self.const["ZONE_DAMAGE"]
        total_dmg = dmg + zone_dmg
        score = 0.0
        score -= total_dmg * 1.55
        if hp - total_dmg <= 0:
            score -= 500.0
        gd = self.dist(df, dest)
        gw = 2.25 if goal_kind in ("zone", "center") and now > 330 else (1.15 if goal_kind == "pad" else 0.9)
        score -= gd * gw
        if goal_kind == "pad" and dest == goal:
            score += 16.0
        if now >= 400 and self.inside(dest, z):
            score += 9.0
        if dest == self.center:
            if now >= 360:
                score += 10.0
            elif goal_kind in ("center", "zone", "enemy"):
                score += 0.8
        if hp > 2 * self.const["BOLT_DAMAGE"] and energy >= self.const["FIRE_COST"]:
            for e in preds:
                if e["hp"] <= self.const["BOLT_DAMAGE"]:
                    sd = self.shot_dir(dest, e["pos"])
                    dd = abs(dest[0] - e["pos"][0]) + abs(dest[1] - e["pos"][1])
                    if sd is not None and dd <= 8:
                        score += 24.0
                        break
        energy_cost = 2 if kind in ("fire", "shield") else 0
        score -= energy_cost * 0.9
        if kind == "fire":
            if energy < self.const["FIRE_COST"]:
                return -1e9
            hitcells = set(self.ray(me, action[1], self.const["BOLT_SPEED"]))
            expected = 0.0
            kill_chance = 0.0
            shield_wait = False
            for e in preds:
                for c, p in e["dest"].items():
                    if c in hitcells:
                        if c == e["pos"]:
                            p *= max(0.0, 1.0 - e["shield"])
                        expected += self.const["BOLT_DAMAGE"] * p
                        if e["hp"] <= self.const["BOLT_DAMAGE"]:
                            kill_chance += p
                if (self.shot_dir(me, e["pos"]) == action[1] and
                        abs(me[0] - e["pos"][0]) + abs(me[1] - e["pos"][1]) <= 3 and
                        e["shield"] >= 0.5):
                    shield_wait = True
            own_hit = 0.0
            for b in obs["bolts"]:
                if b["owner"] == self.id:
                    own_hit += self.const["BOLT_DAMAGE"]
            score += expected * 1.08 + kill_chance * 32.0
            if shield_wait:
                score -= 60.0
            if preds:
                low_hp = min(q["hp"] for q in preds)
                lead = hp - low_hp
                if expected > 1.0 and lead > 0 and hp > self.const["BOLT_DAMAGE"]:
                    score += min(13.0, lead * 0.20)
            direct = 0.0
            for e in preds:
                sd = self.shot_dir(me, e["pos"])
                dd = abs(me[0] - e["pos"][0]) + abs(me[1] - e["pos"][1])
                if sd == action[1] and 2 < dd <= 7:
                    direct = max(direct, 0.9 / dd)
            score += direct * 3.0
            if energy <= 2 and now < 250 and total_dmg < 1:
                score -= 1.4
        if kind == "shield" and hits == 0:
            likely = 0.0
            for e in preds:
                if e["fire"] > likely:
                    likely = e["fire"]
            if likely < 0.20:
                score -= 2.0
        return score

    def act(self, obs):
        me = tuple(obs["me"]["pos"])
        self.update(obs)
        preds = [self.predict_enemy(me, e, obs) for e in obs["enemies"]]
        goal, goal_kind = self.choose_goal(obs, me, preds)
        enemies = [tuple(e["pos"]) for e in obs["enemies"]]
        blocked = set(enemies)
        df = self.dyn_field(goal, blocked - {goal})
        if self.dist(df, me) >= 999:
            df = self.field(goal)
        actions = [["wait"], ["shield"]]
        for d in DIRS:
            dx, dy = DIRS[d]
            c = (me[0] + dx, me[1] + dy)
            if self.free(c) and c not in blocked:
                actions.append(["move", d])
        if obs["me"]["energy"] >= self.const["FIRE_COST"]:
            for d in DIRS:
                actions.append(["fire", d])
        best, bs = ["wait"], -1e18
        for a in actions:
            s = self.score_action(a, obs, me, preds, goal, goal_kind, df)
            if s > bs:
                bs, best = s, a
        if best[0] in ("wait", "shield", "fire") and any(p["pos"] == me for p in self.pads):
            for p in self.pads:
                if p["pos"] == me and self.pad_guess(p, obs["tick"]):
                    p["known"] = False
                    p["next"] = obs["tick"] + self.const["PAD_RESPAWN"]
        if best[0] == "move":
            d = best[1]
            dest = (me[0] + DIRS[d][0], me[1] + DIRS[d][1])
            for p in self.pads:
                if p["pos"] == dest and self.pad_guess(p, obs["tick"]):
                    p["known"] = False
                    p["next"] = obs["tick"] + self.const["PAD_RESPAWN"]
        self.last_action = best
        return best

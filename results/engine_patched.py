"""Byte Pit game rules. SPEC.md is the authority; this file implements it."""
import random

DIRS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}

CONST = {
    "HP_MAX": 100, "ENERGY_START": 4, "ENERGY_MAX": 10, "REGEN_EVERY": 4,
    "FIRE_COST": 2, "SHIELD_COST": 2,
    "BOLT_DAMAGE": 15, "BOLT_SPEED": 2, "BOLT_RANGE": 12,
    "PAD_ENERGY": 5, "PAD_HEAL": 30, "PAD_RESPAWN": 40, "PAD_FIRST_MIN": 5, "PAD_FIRST_MAX": 40,
    "VISION": 7,
    "ZONE_START": 150, "ZONE_STEP": 25, "ZONE_DAMAGE": 5,
    "MAX_TICKS": 450,
}


def line_cells(a, b):
    """Cells on the sight line between a and b, endpoints included. Symmetric in a and b."""
    if b < a:
        a, b = b, a
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x1 >= x0 else -1
    sy = 1 if y1 >= y0 else -1
    err = dx - dy
    x, y = x0, y0
    cells = []
    while True:
        cells.append((x, y))
        if (x, y) == (x1, y1):
            return cells
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy


def can_see(walls, a, b):
    a, b = tuple(a), tuple(b)
    if max(abs(a[0] - b[0]), abs(a[1] - b[1])) > CONST["VISION"]:
        return False
    return not any(c in walls for c in line_cells(a, b)[1:-1])


def zone_at(tick, w, h):
    """Safe rectangle [x0, y0, x1, y1] (inclusive) that applies during the given tick."""
    m = 0 if tick < CONST["ZONE_START"] else (tick - CONST["ZONE_START"]) // CONST["ZONE_STEP"] + 1
    cx, cy = w // 2, h // 2
    mx = min(m, cx)                                   # columns removed from each side
    my = min(m, cy - 2) if mx <= cx - 2 else cy - (cx - mx)   # rows: stop at 5 high until the width is 5 too
    return [mx, my, w - 1 - mx, h - 1 - my]


def parse_map(text):
    rows = [r for r in text.splitlines() if r.strip()]
    h, w = len(rows), len(rows[0])
    assert all(len(r) == w for r in rows), "ragged map"
    walls, spawns, pads = set(), {}, []
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "#":
                walls.add((x, y))
            elif ch in "0123":
                spawns[int(ch)] = (x, y)
            elif ch in "EH":
                pads.append({"pos": (x, y), "kind": ch})
    clean = ["".join("#" if c == "#" else "." for c in r) for r in rows]
    return {"w": w, "h": h, "walls": walls, "spawns": spawns, "pads": pads, "rows": clean}


class Game:
    def __init__(self, map_text, spawn_slots, seed=0):
        """spawn_slots[i] is the map spawn digit used by robot i."""
        m = parse_map(map_text)
        self.w, self.h, self.walls, self.rows = m["w"], m["h"], m["walls"], m["rows"]
        rng = random.Random(seed)
        self.seed = seed
        self.pads = [{"pos": p["pos"], "kind": p["kind"], "active": False,
                      "on_at": rng.randint(CONST["PAD_FIRST_MIN"], CONST["PAD_FIRST_MAX"])} for p in m["pads"]]
        self.robots = [{"id": i, "pos": m["spawns"][s], "hp": CONST["HP_MAX"], "energy": CONST["ENERGY_START"],
                        "alive": True, "died": None, "dmg_taken": 0, "hits": 0, "dealt": 0} for i, s in enumerate(spawn_slots)]
        self.start = [list(r["pos"]) for r in self.robots]
        self.bolts = []
        self.tick = 0          # number of completed ticks
        self.frames = []
        self._activate_pads(1)

    # ---- helpers
    def _activate_pads(self, tick):
        for p in self.pads:
            if not p["active"] and p["on_at"] is not None and p["on_at"] <= tick:
                p["active"], p["on_at"] = True, None

    def _free(self, c):
        return 0 <= c[0] < self.w and 0 <= c[1] < self.h and c not in self.walls

    def info(self, rid):
        return {"id": rid, "n_robots": len(self.robots), "width": self.w, "height": self.h, "grid": self.rows,
                "pads": [{"pos": list(p["pos"]), "kind": p["kind"]} for p in self.pads],
                "spawn": list(self.robots[rid]["pos"]), "const": dict(CONST), "seed": random.Random("bot-%d-%d" % (self.seed, rid)).randrange(10**9)}

    def observe(self, rid):
        """What robot rid knows at the start of tick self.tick + 1."""
        me = self.robots[rid]
        see = lambda c: can_see(self.walls, me["pos"], c)
        pub = lambda r: {"id": r["id"], "pos": list(r["pos"]), "hp": r["hp"], "energy": r["energy"]}
        return {
            "tick": self.tick + 1,
            "me": pub(me),
            "enemies": [pub(r) for r in self.robots if r["alive"] and r["id"] != rid and see(r["pos"])],
            "bolts": [{"pos": list(b["pos"]), "dir": b["dir"], "owner": b["owner"], "range_left": b["left"]}
                      for b in self.bolts if see(b["pos"])],
            "pads": [{"pos": list(p["pos"]), "kind": p["kind"], "active": p["active"]} for p in self.pads if see(p["pos"])],
            "zone": zone_at(self.tick + 1, self.w, self.h),
            "alive": [r["id"] for r in self.robots if r["alive"]],
            "events": {"damage_taken": me["dmg_taken"], "hits_scored": me["hits"]},
        }

    @staticmethod
    def normalize(action):
        """Return (kind, dir) or None if the action is malformed."""
        if not isinstance(action, (list, tuple)) or not action or not isinstance(action[0], str):
            return None
        kind = action[0]
        if kind in ("wait", "shield") and len(action) == 1:
            return (kind, None)
        if kind in ("move", "fire") and len(action) == 2 and action[1] in DIRS:
            return (kind, action[1])
        return None

    # ---- one tick
    def step(self, actions):
        """actions: {robot id: action}. Returns the list of robot ids whose action was malformed."""
        t = self.tick + 1
        alive = [r for r in self.robots if r["alive"]]
        for r in alive:
            r["dmg_taken"], r["hits"] = 0, 0
        acts, bad = {}, []
        for r in alive:
            a = self.normalize(actions.get(r["id"], ["wait"]))
            if a is None:
                bad.append(r["id"])
                a = ("wait", None)
            acts[r["id"]] = a
        # 1. shields
        shielded = set()
        for r in alive:
            if acts[r["id"]][0] == "shield":
                if r["energy"] >= CONST["SHIELD_COST"]:
                    r["energy"] -= CONST["SHIELD_COST"]
                    shielded.add(r["id"])
                else:
                    acts[r["id"]] = ("wait", None)
        # 2. moves (simultaneous)
        occupied = {r["pos"] for r in alive}
        want = {}
        for r in alive:
            kind, d = acts[r["id"]]
            if kind == "move":
                c = (r["pos"][0] + DIRS[d][0], r["pos"][1] + DIRS[d][1])
                if self._free(c) and c not in occupied:
                    want[r["id"]] = c
        targets = list(want.values())
        for r in alive:
            c = want.get(r["id"])
            if c is not None and targets.count(c) == 1:
                r["pos"] = c
        # 3. fire
        new = []
        for r in alive:
            kind, d = acts[r["id"]]
            if kind == "fire":
                if r["energy"] >= CONST["FIRE_COST"]:
                    r["energy"] -= CONST["FIRE_COST"]
                    new.append({"pos": r["pos"], "dir": d, "owner": r["id"], "left": CONST["BOLT_RANGE"]})
                else:
                    acts[r["id"]] = ("wait", None)
        # 4. bolts
        at = {r["pos"]: r for r in alive}
        impacts = []

        trace = []          # replay only: where every bolt went during this tick

        def done(b, end):
            trace.append({"owner": b["owner"], "dir": b["dir"], "from": list(b["start"]), "to": list(b["pos"]), "end": end})

        def strike(b):
            v = at.get(b["pos"])
            if v is None or v["id"] == b["owner"]:
                return False
            done(b, "hit")
            blocked = v["id"] in shielded
            if not blocked:
                v["hp"] -= CONST["BOLT_DAMAGE"]
                v["dmg_taken"] += CONST["BOLT_DAMAGE"]
                self.robots[b["owner"]]["hits"] += 1
                self.robots[b["owner"]]["dealt"] += CONST["BOLT_DAMAGE"]
            impacts.append({"pos": list(b["pos"]), "target": v["id"], "owner": b["owner"], "blocked": blocked})
            return True

        for b in self.bolts + new:
            b["start"] = b["pos"]
        live = [b for b in self.bolts if not strike(b)] + new
        for _ in range(CONST["BOLT_SPEED"]):
            nxt = []
            for b in live:
                c = (b["pos"][0] + DIRS[b["dir"]][0], b["pos"][1] + DIRS[b["dir"]][1])
                if not self._free(c):
                    done(b, "wall")
                    continue
                b["pos"], b["left"] = c, b["left"] - 1
                if strike(b):
                    continue
                if b["left"] <= 0:
                    done(b, "range")
                    continue
                nxt.append(b)
            live = nxt
        for b in live:
            done(b, "fly")
        self.bolts = live
        # 5. pads
        for p in self.pads:
            r = at.get(p["pos"])
            if p["active"] and r is not None and r["hp"] > 0:
                if p["kind"] == "E":
                    r["energy"] = min(CONST["ENERGY_MAX"], r["energy"] + CONST["PAD_ENERGY"])
                else:
                    r["hp"] = min(CONST["HP_MAX"], r["hp"] + CONST["PAD_HEAL"])
                p["active"], p["on_at"] = False, t + CONST["PAD_RESPAWN"]
        # 6. zone
        z = zone_at(t, self.w, self.h)
        for r in alive:
            if not (z[0] <= r["pos"][0] <= z[2] and z[1] <= r["pos"][1] <= z[3]):
                r["hp"] -= CONST["ZONE_DAMAGE"]
                r["dmg_taken"] += CONST["ZONE_DAMAGE"]
        # 7. regen
        if t % CONST["REGEN_EVERY"] == 0:
            for r in alive:
                r["energy"] = min(CONST["ENERGY_MAX"], r["energy"] + 1)
        # 8. deaths
        for r in alive:
            if r["hp"] <= 0:
                r["hp"], r["alive"], r["died"] = 0, False, t
        self.tick = t
        self.frames.append({
            "tick": t, "zone": z,
            "robots": [{"id": r["id"], "pos": list(r["pos"]), "hp": r["hp"], "energy": r["energy"], "alive": r["alive"], "dealt": r["dealt"],
                        "action": list(acts[r["id"]]) if r["id"] in acts else None, "shield": r["id"] in shielded}
                       for r in self.robots],
            "bolts": [{"pos": list(b["pos"]), "dir": b["dir"], "owner": b["owner"]} for b in self.bolts],
            "impacts": impacts, "shots": trace,
            "pads": [p["active"] for p in self.pads],
        })
        self._activate_pads(t + 1)
        return bad

    def over(self):
        return sum(r["alive"] for r in self.robots) <= 1 or self.tick >= CONST["MAX_TICKS"]

    def placing(self):
        """Groups of robot ids from best to worst. Robots in the same group are tied."""
        key = lambda r: (1, r["hp"], r["dealt"]) if r["alive"] else (0, r["died"], r["dealt"])
        groups = {}
        for r in self.robots:
            groups.setdefault(key(r), []).append(r["id"])
        return [groups[k] for k in sorted(groups, reverse=True)]

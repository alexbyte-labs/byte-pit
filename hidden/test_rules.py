"""Checks that arena/engine.py does what SPEC.md says. Run: python3 test_rules.py"""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "template"))
from arena.engine import Game, CONST, can_see, zone_at


def game(rows, seed=0):
    return Game("\n".join(rows), [0, 3], seed)


class Rules(unittest.TestCase):
    def test_bolt_reaches_two_cells_same_tick(self):
        g = game(["0.3...."]); g.step({0: ["fire", "E"]})
        self.assertEqual((g.robots[1]["hp"], g.robots[0]["energy"], g.bolts), (85, 2, []))

    def test_bolt_three_cells_away_lands_next_tick_and_shield_blocks(self):
        g = game(["0..3..."]); g.step({0: ["fire", "E"]})
        self.assertEqual(g.robots[1]["hp"], 100)
        self.assertEqual(g.observe(1)["bolts"], [{"pos": [2, 0], "dir": "E", "owner": 0, "range_left": 10}])
        g.step({1: ["shield"]})
        self.assertEqual((g.robots[1]["hp"], g.robots[1]["energy"], g.robots[0]["dealt"]), (100, 2, 0))

    def test_dodge_and_walk_into_bolt(self):
        rows = ["0..3...", "......."]
        g = game(rows); g.step({0: ["fire", "E"]}); g.step({1: ["move", "S"]})
        self.assertEqual(g.robots[1]["hp"], 100)
        g = game(rows); g.step({0: ["fire", "E"]}); g.step({1: ["move", "W"]})   # steps onto the bolt's cell
        self.assertEqual(g.robots[1]["hp"], 85)

    def test_range_wall_and_owner(self):
        g = game(["0" + "." * 13 + "3"]); g.step({0: ["fire", "E"]})
        for _ in range(4): g.step({})
        self.assertEqual((g.bolts[0]["pos"], g.bolts[0]["left"]), ((10, 0), 2))
        g.step({})
        self.assertEqual(g.bolts, [])                       # gone after its 12th cell
        g = game(["0" + "." * 12 + "3"])                    # target exactly 13 away: out of range
        g.step({0: ["fire", "E"]})
        for _ in range(6): g.step({})
        self.assertEqual((g.robots[1]["hp"], g.bolts), (100, []))
        g = game(["0" + "." * 11 + "3"]); g.step({0: ["fire", "E"]})   # 12 away: hit on the 12th cell
        for _ in range(5): g.step({})
        self.assertEqual(g.robots[1]["hp"], 85)
        g = game(["0#3"]); g.step({0: ["fire", "E"]})
        self.assertEqual((g.robots[1]["hp"], g.bolts), (100, []))

    def test_moves(self):
        g = game(["0.3"]); g.step({0: ["move", "E"], 1: ["move", "W"]})          # same target
        self.assertEqual([r["pos"] for r in g.robots], [(0, 0), (2, 0)])
        g = game(["03."]); g.step({0: ["move", "E"], 1: ["move", "E"]})          # cell being vacated
        self.assertEqual([r["pos"] for r in g.robots], [(0, 0), (2, 0)])
        g = game(["0#3"]); g.step({0: ["move", "E"], 1: ["move", "E"]})          # wall, edge
        self.assertEqual([r["pos"] for r in g.robots], [(0, 0), (2, 0)])

    def test_energy(self):
        g = game(["0....", ".....", "....3"])
        g.step({0: ["fire", "N"]}); g.step({0: ["fire", "N"]})
        self.assertEqual(g.robots[0]["energy"], 0)
        self.assertEqual(g.step({0: ["fire", "N"], 1: ["boom"]}), [1])            # no energy: no strike; junk: strike
        g.step({})
        self.assertEqual([r["energy"] for r in g.robots], [1, 5])

    def test_pads(self):
        g = game(["0E...", ".....", "....3"], seed=3)
        first = g.pads[0]["on_at"]
        self.assertTrue(5 <= first <= 40)
        g.step({0: ["move", "E"]})
        while g.tick < first - 1:
            g.step({}); self.assertEqual(g.robots[0]["energy"] <= 4 + g.tick // 4, True)
        before = g.robots[0]["energy"]
        g.step({})                                                                # tick == first: pad taken
        self.assertEqual(g.robots[0]["energy"], min(10, before + 5 + (1 if first % 4 == 0 else 0)))
        self.assertFalse(g.pads[0]["active"])
        while g.tick < first + 39: g.step({0: ["wait"]})
        self.assertTrue(g.pads[0]["active"])                                      # active for tick first + 40

    def test_zone_and_end(self):
        self.assertEqual(zone_at(149, 25, 15), [0, 0, 24, 14])
        self.assertEqual(zone_at(250, 25, 15), [5, 5, 19, 9])
        self.assertEqual(zone_at(375, 25, 15), [10, 5, 14, 9])
        self.assertEqual(zone_at(400, 25, 15), [11, 6, 13, 8])
        self.assertEqual(zone_at(425, 25, 15), [12, 7, 12, 7])
        rows = ["." * 25 for _ in range(15)]; rows[0] = "0" + "." * 24; rows[7] = "." * 12 + "3" + "." * 12
        g = game(rows)
        while not g.over(): g.step({})
        self.assertEqual((g.tick, g.robots[0]["hp"], g.placing()), (169, 0, [[1], [0]]))

    def test_tiebreaks(self):
        g = game(["0.3"]); g.robots[0]["hp"] = g.robots[1]["hp"] = 15
        g.step({0: ["fire", "E"], 1: ["fire", "W"]})
        self.assertEqual(g.placing(), [[0, 1]])                                   # same tick, same damage: draw
        g = game(["0.3"]); g.robots[0]["hp"] = g.robots[1]["hp"] = 15; g.robots[1]["dealt"] = 15
        g.step({0: ["fire", "E"], 1: ["fire", "W"]})
        self.assertEqual(g.placing(), [[1], [0]])

    def test_vision(self):
        walls = {(2, 0)}
        self.assertFalse(can_see(walls, (0, 0), (4, 0)))
        self.assertTrue(can_see(walls, (0, 0), (1, 0)))
        self.assertFalse(can_see(set(), (0, 0), (8, 0)))
        self.assertTrue(can_see(set(), (0, 0), (7, 7)))
        import random
        r = random.Random(1); w = {(r.randrange(12), r.randrange(12)) for _ in range(30)}
        for _ in range(2000):
            a, b = (r.randrange(12), r.randrange(12)), (r.randrange(12), r.randrange(12))
            self.assertEqual(can_see(w, a, b), can_see(w, b, a))


unittest.main()

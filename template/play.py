#!/usr/bin/env python3
"""Play matches between bot files.

  python3 play.py bot.py bots/chaser.py                      one match on maps/pit.txt
  python3 play.py bot.py bots/chaser.py --map maps/lanes.txt --seed 3 --replay out.json
  python3 play.py bot.py bots/chaser.py --series             every map in maps/, 2 seeds, both sides
  python3 play.py a.py b.py c.py d.py                        four-robot free-for-all
"""
import argparse, glob, os
from arena.runner import play_match

HERE = os.path.dirname(os.path.abspath(__file__))


def describe(res, names):
    who = "draw" if res["winner"] is None else names[res["winner"]] + " wins"
    parts = ["%s hp=%d%s" % (names[r["id"]], r["hp"], " strikes=%d" % r["strikes"] if r["strikes"] else "") for r in res["robots"]]
    return "%-14s seed %d slots %s: %-22s tick %3d | %s" % (res["map"], res["seed"], res["spawn_slots"], who, res["ticks"], ", ".join(parts))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bots", nargs="+")
    ap.add_argument("--map", default=os.path.join(HERE, "maps", "pit.txt"))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--replay")
    ap.add_argument("--series", action="store_true")
    a = ap.parse_args()
    names = [os.path.splitext(os.path.basename(b))[0] + "#%d" % i for i, b in enumerate(a.bots)]
    if not a.series:
        res = play_match(a.bots, a.map, a.seed, replay=a.replay)
        print(describe(res, names))
        for r in res["robots"]:
            for n in r["notes"]:
                print("  %s: %s" % (names[r["id"]], n))
        return
    assert len(a.bots) == 2, "--series is for two bots"
    wins = [0, 0, 0]
    for m in sorted(glob.glob(os.path.join(HERE, "maps", "*.txt"))):
        for seed in (1, 2):
            for slots in ([0, 3], [3, 0]):
                res = play_match(a.bots, m, seed, spawn_slots=slots)
                print(describe(res, names))
                wins[2 if res["winner"] is None else res["winner"]] += 1
    print("%s %d wins, %s %d wins, %d draws" % (names[0], wins[0], names[1], wins[1], wins[2]))


if __name__ == "__main__":
    main()

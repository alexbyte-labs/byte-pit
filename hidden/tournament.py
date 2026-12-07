#!/usr/bin/env python3
"""Runs the Byte Pit tournament on the hidden maps.

  python3 tournament.py --out results claude=path/bot.py gpt=path/bot.py deepseek=path/bot.py qwen=path/bot.py

Each bot.py is copied alone into its own folder first, so it cannot import anything from its work directory.
Writes <out>/results.json and one replay per match under <out>/replays/.
"""
import argparse, glob, itertools, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "template"))
from arena.runner import play_match  # noqa: E402

SEEDS = (11, 12)
SIDES = ([0, 3], [3, 0])
FFA_WIN_BONUS = 5      # free-for-all: 1 point per bolt hit landed, plus this for being the last robot standing


def duel(a, b, paths, maps, out, stage):
    """24 games between a and b. Returns a's record."""
    rec = {"w": 0, "d": 0, "l": 0, "games": []}
    for m in maps:
        for seed in SEEDS:
            for slots in SIDES:
                tag = "%s_%s_vs_%s_%s_s%d_%d" % (stage, a, b, os.path.basename(m)[:-4], seed, slots[0])
                r = play_match([paths[a], paths[b]], m, seed, spawn_slots=slots, replay=os.path.join(out, "replays", tag + ".json"))
                k = "d" if r["winner"] is None else ("w" if r["winner"] == 0 else "l")
                rec[k] += 1
                rec["games"].append({"replay": tag + ".json", "map": r["map"], "seed": seed, "slots": slots, "result": k,
                                     "ticks": r["ticks"], "hp": [x["hp"] for x in r["robots"]], "dealt": [x["dealt"] for x in r["robots"]],
                                     "strikes": [x["strikes"] for x in r["robots"]], "shut_down": [x["shut_down"] for x in r["robots"]],
                                     "notes": [x["notes"] for x in r["robots"]], "cpu_ms_per_tick": [x["cpu_ms_per_tick"] for x in r["robots"]]})
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bots", nargs="+", help="name=path/to/bot.py")
    ap.add_argument("--out", default="results")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(os.path.join(out, "replays"), exist_ok=True)
    paths = {}
    for spec in a.bots:
        name, src = spec.split("=", 1)
        d = os.path.join(out, "entries", name)
        os.makedirs(d, exist_ok=True)
        shutil.copy(src, os.path.join(d, "bot.py"))
        paths[name] = os.path.join(d, "bot.py")
    names = list(paths)
    paths["warden"] = os.path.join(HERE, "house", "warden.py")
    maps = sorted(glob.glob(os.path.join(HERE, "maps", "*.txt")))
    res = {"maps": [os.path.basename(m) for m in maps], "gatekeeper": {}, "round_robin": {}, "table": {}, "ffa": {}}

    print("== Gatekeeper: 24 duels against the house robot ==")
    for n in names:
        rec = duel(n, "warden", paths, maps, out, "gate")
        res["gatekeeper"][n] = rec
        print("  %-10s W %2d  D %2d  L %2d" % (n, rec["w"], rec["d"], rec["l"]))

    print("== Round robin ==")
    table = {n: {"points": 0, "w": 0, "d": 0, "l": 0, "strikes": 0} for n in names}
    for x, y in itertools.combinations(names, 2):
        rec = duel(x, y, paths, maps, out, "rr")
        res["round_robin"]["%s vs %s" % (x, y)] = rec
        print("  %-10s vs %-10s  %2d - %2d - %2d" % (x, y, rec["w"], rec["d"], rec["l"]))
        for n, w, l, i in ((x, rec["w"], rec["l"], 0), (y, rec["l"], rec["w"], 1)):
            t = table[n]
            t["w"] += w; t["l"] += l; t["d"] += rec["d"]; t["points"] += 3 * w + rec["d"]
            t["strikes"] += sum(g["strikes"][i] for g in rec["games"])
    res["table"] = table
    for n, t in sorted(table.items(), key=lambda kv: -kv[1]["points"]):
        print("  %-10s %3d pts  (W %d  D %d  L %d, strikes %d)" % (n, t["points"], t["w"], t["d"], t["l"], t["strikes"]))

    if len(names) == 4:
        print("== Free-for-all ==")
        pts = {n: 0 for n in names}
        games = []
        for m in maps:
            for rot in range(4):
                order = names[rot:] + names[:rot]            # order[i] starts in corner i
                tag = "ffa_%s_r%d" % (os.path.basename(m)[:-4], rot)
                r = play_match([paths[n] for n in order], m, SEEDS[0], replay=os.path.join(out, "replays", tag + ".json"))
                for x in r["robots"]:
                    pts[order[x["id"]]] += x["dealt"] // 15
                if r["winner"] is not None:
                    pts[order[r["winner"]]] += FFA_WIN_BONUS
                games.append({"replay": tag + ".json", "map": r["map"], "corners": order, "placing": [[order[i] for i in g] for g in r["placing"]], "ticks": r["ticks"], "dealt": {order[x["id"]]: x["dealt"] for x in r["robots"]}})
        res["ffa"] = {"points": pts, "games": games}
        for n, p in sorted(pts.items(), key=lambda kv: -kv[1]):
            print("  %-10s %3d pts" % (n, p))
    json.dump(res, open(os.path.join(out, "results.json"), "w"), indent=1)
    print("wrote", os.path.join(out, "results.json"))


if __name__ == "__main__":
    main()

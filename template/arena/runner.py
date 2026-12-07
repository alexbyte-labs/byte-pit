"""Plays one match between bot files, each in its own process."""
import json, os, select, subprocess, sys, time
from .engine import Game

HERE = os.path.dirname(os.path.abspath(__file__))
LIMITS = {"ACT_CPU": 0.10, "INIT_CPU": 2.0, "CALL_WALL": 3.0, "INIT_WALL": 10.0, "MAX_STRIKES": 5}


class BotProc:
    def __init__(self, path, log=None):
        self.path, self.strikes, self.off, self.notes, self.cpu = path, 0, False, [], 0.0
        self.err = open(log, "w") if log else subprocess.DEVNULL
        self.p = subprocess.Popen([sys.executable, os.path.join(HERE, "bot_host.py"), os.path.abspath(path)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err,
                                  cwd=os.path.dirname(os.path.abspath(path)) or ".")
        self.buf = b""

    def call(self, msg, wall):
        """Send one request. Returns the reply dict, or None if the bot died or ran out of wall time."""
        try:
            self.p.stdin.write((json.dumps(msg) + "\n").encode())
            self.p.stdin.flush()
            end = time.time() + wall
            while b"\n" not in self.buf:
                left = end - time.time()
                if left <= 0 or not select.select([self.p.stdout], [], [], left)[0]:
                    return None
                chunk = os.read(self.p.stdout.fileno(), 65536)
                if not chunk:
                    return None
                self.buf += chunk
            line, self.buf = self.buf.split(b"\n", 1)
            return json.loads(line)
        except (OSError, ValueError):
            return None

    def shut_down(self, why):
        if not self.off:
            self.off = True
            self.notes.append(why)
        self.close()

    def strike(self, why):
        self.strikes += 1
        if len(self.notes) < 20:
            self.notes.append(why)
        if self.strikes >= LIMITS["MAX_STRIKES"]:
            self.shut_down("shut down after %d strikes" % self.strikes)

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        if self.err is not subprocess.DEVNULL and not self.err.closed:
            self.err.close()


def play_match(bot_paths, map_path, seed=0, spawn_slots=None, replay=None, log_dir=None):
    """bot_paths[i] controls robot i. Returns a result dict."""
    n = len(bot_paths)
    if spawn_slots is None:
        spawn_slots = [0, 3] if n == 2 else list(range(n))
    game = Game(open(map_path).read(), spawn_slots, seed)
    bots = [BotProc(p, os.path.join(log_dir, "bot%d.stderr.txt" % i) if log_dir else None) for i, p in enumerate(bot_paths)]
    try:
        for i, b in enumerate(bots):
            r = b.call({"type": "init", "info": game.info(i)}, LIMITS["INIT_WALL"])
            if r is None:
                b.shut_down("init: no reply (crash or wall time)")
            elif "error" in r:
                b.shut_down("init: " + r["error"])
            elif r["cpu"] > LIMITS["INIT_CPU"]:
                b.shut_down("init: used %.2fs CPU" % r["cpu"])
        while not game.over():
            actions = {}
            for i, b in enumerate(bots):
                if b.off or not game.robots[i]["alive"]:
                    continue
                t = game.tick + 1
                r = b.call({"type": "act", "obs": game.observe(i)}, LIMITS["CALL_WALL"])
                if r is None:
                    b.shut_down("tick %d: no reply (crash or wall time)" % t)
                    continue
                b.cpu += r.get("cpu", 0)
                if "error" in r:
                    b.strike("tick %d: %s" % (t, r["error"]))
                elif r["cpu"] > LIMITS["ACT_CPU"]:
                    b.strike("tick %d: used %.3fs CPU" % (t, r["cpu"]))
                else:
                    actions[i] = r["action"]
            for i in game.step(actions):
                bots[i].strike("tick %d: malformed action %r" % (game.tick, actions.get(i)))
    finally:
        for b in bots:
            b.close()
    result = {
        "map": os.path.basename(map_path), "seed": seed, "spawn_slots": spawn_slots, "ticks": game.tick,
        "placing": game.placing(),
        "robots": [{"id": r["id"], "bot": bots[r["id"]].path, "hp": r["hp"], "alive": r["alive"], "died": r["died"], "dealt": r["dealt"],
                    "strikes": bots[r["id"]].strikes, "shut_down": bots[r["id"]].off, "notes": bots[r["id"]].notes,
                    "cpu_ms_per_tick": round(1000 * bots[r["id"]].cpu / max(game.tick, 1), 2)} for r in game.robots],
    }
    top = result["placing"][0]
    result["winner"] = top[0] if len(top) == 1 else None
    if replay:
        json.dump({"result": result, "info": game.info(0), "start": game.start, "frames": game.frames}, open(replay, "w"))
    return result

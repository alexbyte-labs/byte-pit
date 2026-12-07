"""Runs one bot file in its own process. Talks JSON lines with the match runner."""
import importlib.util, json, os, sys, time

out = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)               # anything the bot prints goes to stderr
sys.stdout = sys.stderr


def main():
    bot = None
    for line in sys.stdin:
        msg = json.loads(line)
        t0 = time.process_time()
        try:
            if msg["type"] == "init":
                sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[1])))
                spec = importlib.util.spec_from_file_location("contestant_bot", sys.argv[1])
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                bot = mod.Bot(msg["info"])
                reply = {"ok": True}
            else:
                reply = {"action": bot.act(msg["obs"])}
            text = json.dumps(reply)
        except BaseException as e:  # noqa: a broken bot must not take the host down
            text = json.dumps({"error": repr(e)[:300]})
        cpu = time.process_time() - t0
        out.write(text[:-1] + ', "cpu": %.6f}\n' % cpu)
        out.flush()


main()

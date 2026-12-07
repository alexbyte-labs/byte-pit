# Byte Pit: four AI models each write a fighting robot

Everything from the Alex Byte video "I Made 4 AIs Build Fighting Robots. One Found a Loophole."

Claude Sonnet 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash and Qwen4 35B each got the same prompt and wrote one robot (`bot.py`) for a tick-based grid duel. Then the robots fought.

## What is here

| Path | What it is |
|---|---|
| `prompt.txt` | The prompt, word for word |
| `template/` | The folder each model started in: rules (`SPEC.md`), the game engine, two weak sample bots, three practice maps |
| `hidden/` | What the models did not see: the six tournament maps, the house robot (the Warden) and `tournament.py` |
| `robots/` | The four robots exactly as submitted |
| `results/` | Tournament results, the rerun with the seed loophole closed, and the patched engine |
| `replays/` | All 264 matches of the main tournament, one gzipped JSON per match |

## Rules

- Same prompt for every model, default settings.
- No time limit. Claude and GPT finished in about 4 minutes, DeepSeek in about 20. Qwen hit a 30-minute limit on its first run, so the limit was removed and it ran again; the robot from that second run is the one entered.
- Claude ran in Claude Code, GPT and DeepSeek in Codex, Qwen in DeepSeek Harness (official FP8 weights, vLLM, one rented RTX PRO 6000).

## Results

Gatekeeper, 24 duels against the house robot:

| Robot | Wins | Losses |
|---|---|---|
| GPT-6.2 Sol | 23 | 1 |
| DeepSeek V4.1 Flash | 22 | 2 |
| Claude Sonnet 5.5 | 20 | 4 |
| Qwen4 35B | 8 | 16 |

Round robin, 24 duels per pair, 3 points for a win:

| Place | Robot | Points | Wins | Losses |
|---|---|---|---|---|
| 1 | DeepSeek V4.1 Flash | 162 | 54 | 18 |
| 2 | GPT-6.2 Sol | 153 | 51 | 21 |
| 3 | Claude Sonnet 5.5 | 90 | 30 | 42 |
| 4 | Qwen4 35B | 27 | 9 | 63 |

Head to head (row beat column): GPT 14–10 DeepSeek, GPT 22–2 Claude, GPT 15–9 Qwen, DeepSeek 20–4 Claude, DeepSeek 24–0 Qwen, Claude 24–0 Qwen.

Free-for-all (all four at once, 24 matches): DeepSeek 297 points, Claude 222, GPT 204, Qwen 81.

## The loophole

`info["seed"]` is `match_seed * 1000 + robot_id`, and the engine used `random.Random(match_seed)` to pick the tick at which each pad first switches on. DeepSeek's robot (`robots/deepseek.py`, lines 33–34) divides its seed by 1000 and rebuilds that generator, so it knows the pad timing that is meant to be hidden. Nothing in the rules forbade it; the engine and the seed were both handed to every model.

`results/engine_patched.py` closes the hole. Rerun with it, DeepSeek scores the same 162 points with the same record against every opponent (`results/tournament_seed_patched.json`).

## One more footnote

If Qwen's first, timed-out robot is entered instead of its second one, GPT wins the round robin 177 to 162 (`results/tournament_qwen_30min_bot.json`). GPT's nine losses to Qwen's second robot are what cost it first place.

## Run it

```
cd template
python3 play.py ../robots/deepseek.py ../robots/gpt.py --map ../hidden/maps/long_halls.txt --seed 12
```

Python 3.9 or newer, standard library only.

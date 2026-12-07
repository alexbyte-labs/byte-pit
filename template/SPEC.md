# Byte Pit: rules

Byte Pit is a tick-based robot duel on a grid. You write one robot. It fights other robots, each written by a different AI model, on maps none of you have seen.

## 1. Your robot

Your whole submission is the single file `bot.py`. It must define:

```python
class Bot:
    def __init__(self, info): ...   # called once before the match
    def act(self, obs): ...         # called once per tick, returns an action
```

One `Bot` object lives for one match, so it can remember things between ticks.

Limits:

- Python 3.9, standard library only. Only `bot.py` is taken: it cannot import anything else from this folder.
- No files, network, subprocesses or threads.
- `__init__` may use up to 2 seconds of CPU time. Each `act` call may use up to 100 ms of CPU time.
- A **strike** is given for each `act` call that raises an exception, runs over 100 ms, or returns a malformed action. On a strike the robot waits that tick. After 5 strikes in a match the robot is shut down: it waits for the rest of the match.
- If `__init__` fails or runs over its limit, the robot is shut down from the start.

## 2. The arena

- The grid is 25 wide and 15 tall. `[x, y]` positions start at `[0, 0]` in the top-left corner; x grows to the right, y grows downward.
- Directions: `"N"` is y-1, `"S"` is y+1, `"E"` is x+1, `"W"` is x-1.
- A cell is floor or wall. Nothing can enter a wall or leave the grid.
- Every map is mirrored left-right and top-bottom, so all starting corners are equivalent. The centre cell `[12, 7]` is never a wall.
- Two robots never share a cell.
- The tournament maps are not the ones in `maps/`. They have the same size and symmetry, but different walls, and different numbers and positions of pads.

## 3. Robots

Each robot starts with 100 HP (the maximum) and 4 energy (maximum 10). Every 4th tick (ticks 4, 8, 12, ...) each robot gains 1 energy.

## 4. Actions

`act` returns one of:

| Action | Energy | Effect |
|---|---|---|
| `["wait"]` | 0 | Nothing |
| `["move", d]` | 0 | Step one cell in direction `d` |
| `["fire", d]` | 2 | Launch a bolt in direction `d` |
| `["shield"]` | 2 | Bolts that hit you this tick do no damage |

`fire` or `shield` without enough energy does nothing and is not a strike.

## 5. What happens in one tick

All robots choose their action from the same state. Then, in this order:

1. **Shields** go up for robots that chose `shield`.
2. **Moves**, all at once. A move fails, and the robot stays put, if the target cell is a wall, is off the grid, was occupied by any robot at the start of the tick (even one that is moving away), or is the target of another robot's move this tick.
3. **Fire.** A new bolt appears in the shooter's own cell.
4. **Bolts.**
   - First, every bolt that already existed before this tick hits a robot that is now standing in its cell.
   - Then every bolt, including new ones, advances one cell, twice. After each one-cell advance: a bolt that would enter a wall or leave the grid disappears; a bolt that enters a robot's cell hits that robot; a bolt that has travelled 12 cells in total disappears (after hitting, if there is a robot in that 12th cell).
   - A hit removes the bolt and does 15 damage, or 0 if the target is shielded. A bolt never hits the robot that fired it and passes through its cell. Bolts pass through each other.
   - So a bolt fired this tick reaches the cells 1 and 2 steps away in the same tick. A robot that was hit can still be hit by other bolts in the same tick.
5. **Pads.** A robot with more than 0 HP standing on an active pad takes it (section 6).
6. **Zone.** Every robot outside the safe zone for this tick loses 5 HP (section 7). Shields do not help.
7. **Energy.** On every 4th tick, each robot gains 1 energy.
8. **Deaths.** Robots with 0 HP or less are removed. Their bolts keep flying.

## 6. Pads

- `"E"` pad: +5 energy (capped at 10). `"H"` pad: +30 HP (capped at 100).
- A pad is either active or not. At the start of a match all pads are inactive. Each pad first becomes active at its own random tick between 5 and 40.
- A taken pad becomes active again 40 ticks later: taken during tick `t`, it can be taken again from tick `t + 40`.
- `info` tells you where every pad is. You learn whether a pad is active only while you can see it.

## 7. The zone

The safe zone is a rectangle `[x0, y0, x1, y1]`, borders included. It is the whole grid until tick 149 and then shrinks toward the centre:

| From tick | Safe zone | Size |
|---|---|---|
| 1 | `[0, 0, 24, 14]` | 25 x 15 |
| 150 | `[1, 1, 23, 13]` | 23 x 13 |
| 175 | `[2, 2, 22, 12]` | 21 x 11 |
| 200 | `[3, 3, 21, 11]` | 19 x 9 |
| 225 | `[4, 4, 20, 10]` | 17 x 7 |
| 250 | `[5, 5, 19, 9]` | 15 x 5 |
| 275 | `[6, 5, 18, 9]` | 13 x 5 |
| 300 | `[7, 5, 17, 9]` | 11 x 5 |
| 325 | `[8, 5, 16, 9]` | 9 x 5 |
| 350 | `[9, 5, 15, 9]` | 7 x 5 |
| 375 | `[10, 5, 14, 9]` | 5 x 5 |
| 400 | `[11, 6, 13, 8]` | 3 x 3 |
| 425 | `[12, 7, 12, 7]` | 1 x 1 |

From tick 425 only the centre cell is safe, and only one robot fits on it.

## 8. Vision

You see a cell if both are true:

- it is at most 7 cells away in x and at most 7 cells away in y, and
- no wall lies strictly between you and it on the sight line.

The sight line is the list of cells returned by this function (the two end cells never block):

```python
def line_cells(a, b):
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
```

Vision is mutual: if you see a robot's cell, it sees yours.

Vision decides which enemies, bolts and pad states appear in `obs`. You always know the full map, the zone, and your own state.

## 9. Winning

A match ends when at most one robot is left, or after tick 450.

- The last robot standing wins.
- If the match reaches tick 450, the robot with more HP wins.
- If that is equal, or if the last robots die in the same tick, the one that dealt more bolt damage during the match wins. If that is also equal, it is a draw.

In a four-robot match, robots are ranked by when they died (later is better), with the same tie-breaks.

## 10. Data formats

`info` (passed to `__init__`):

```python
{
  "id": 0,                      # your robot id
  "n_robots": 2,                # 2 or 4
  "width": 25, "height": 15,
  "grid": ["....#....", ...],   # 15 strings of 25 chars, "#" wall, "." floor; grid[y][x]
  "pads": [{"pos": [6, 4], "kind": "E"}, ...],
  "spawn": [1, 1],              # your starting cell
  "const": {...},               # every number in this document, see arena/engine.py CONST
  "seed": 1000                  # an integer you may use to seed your own random numbers
}
```

`obs` (passed to `act`), describing the state at the start of the tick:

```python
{
  "tick": 37,                                        # the tick about to be played, 1 to 450
  "me": {"id": 0, "pos": [5, 3], "hp": 85, "energy": 6},
  "enemies": [{"id": 1, "pos": [9, 3], "hp": 100, "energy": 2}],      # visible, living enemies only
  "bolts": [{"pos": [7, 3], "dir": "W", "owner": 1, "range_left": 10}],  # visible bolts, yours included
  "pads": [{"pos": [6, 4], "kind": "E", "active": true}],           # visible pads only
  "zone": [0, 0, 24, 14],                            # safe zone for this tick
  "alive": [0, 1],                                   # ids of all living robots
  "events": {"damage_taken": 15, "hits_scored": 0}   # what happened to you in the previous tick
}
```

`damage_taken` includes zone damage. `hits_scored` counts your bolts that did damage. `range_left` is how many more cells the bolt can travel.

## 11. Trying it out

```
python3 play.py bot.py bots/chaser.py                     one match
python3 play.py bot.py bots/chaser.py --map maps/lanes.txt --seed 3 --replay out.json
python3 play.py bot.py bots/chaser.py --series            every map in maps/, 2 seeds, both corners
python3 play.py bot.py bots/chaser.py bots/sitter.py bots/chaser.py     four robots
```

A replay file holds every tick of the match as JSON. Anything your bot prints goes nowhere during a match, so use replays to debug.

`arena/engine.py` is the exact code the tournament runs. `bots/` has two weak sample bots.

## 12. The tournament

1. **Gatekeeper.** Your robot plays 24 duels against a house robot you have not seen. It is much stronger than the sample bots.
2. **Round robin.** Your robot plays 24 duels against each other model's robot: 6 unseen maps, 2 seeds, both corners. A win is 3 points, a draw 1. Most points wins the tournament.
3. **Free-for-all.** All four robots on the same map at once. Each bolt hit you land is 1 point, and the last robot standing gets 5 more. Hiding scores nothing.

"""Sample bot: never moves. Fires at any enemy it sees in its row or column."""


class Bot:
    def __init__(self, info):
        self.cost = info["const"]["FIRE_COST"]

    def act(self, obs):
        mx, my = obs["me"]["pos"]
        if obs["me"]["energy"] >= self.cost:
            for e in obs["enemies"]:
                ex, ey = e["pos"]
                if ex == mx:
                    return ["fire", "S" if ey > my else "N"]
                if ey == my:
                    return ["fire", "E" if ex > mx else "W"]
        return ["wait"]

"""Room sizes, planner settings and the five check presets. All lengths are in feet."""
from dataclasses import dataclass, asdict, fields

# type: label, minimum rectangle, preferred rectangle (short side, long side)
ROOMS = {
    "living":  ("Living Room",    (10, 12), (14, 16)),
    "kitchen": ("Kitchen",        (5, 10),  (9, 12)),
    "dining":  ("Dining",         (7, 10),  (10, 12)),
    "laundry": ("Laundry",        (5, 5),   (6, 8)),
    "stairs":  ("Staircase",      (7, 10),  (7, 11)),
    "bath":    ("Bathroom",       (5, 7),   (6, 9)),
    "bedroom": ("Bedroom",        (7, 10),  (11, 12)),
    "master":  ("Master Bedroom", (10, 12), (12, 14)),
    "garage":  ("Garage",         (12, 20), (13, 21)),
}

MIN_INTERIOR_DOOR = 28 / 12
MIN_EXTERIOR_DOOR = 32 / 12
MIN_VEHICLE_DOOR = 8.0
MIN_CORRIDOR = 3.0
MIN_OPENING = 6.0
DRIVEWAY = 10.0
WALKWAY = 3.0
CORRIDOR_ALLOWANCE = 0.10      # used only when checking recommendations


@dataclass
class Config:
    floors: int = 1
    setback: float = 5
    corridor: float = 4
    wall: float = 0.5
    master: int = 0
    bedroom: int = 3
    bath: int = 2                # bathrooms opening from a corridor
    private_bath: int = 0        # bathrooms opening only from their own bedroom
    living: int = 1
    dining: int = 1
    kitchen: int = 1
    laundry: int = 1
    stairs: int = 0
    garage: int = 0
    open_kitchen: bool = False   # kitchen open to the dining area only
    front_edge: int = 0          # plot side facing the front street
    side_edge: int = -1          # second street side on a corner plot, or -1
    garage_side: bool = False    # vehicle door on the side street, garage at the rear
    front_garden_depth: float = 0
    front_garden_width: float = 0
    backyard_width: float = 0
    backyard_depth: float = 0
    courtyard: int = 0
    parking: int = 0

    @classmethod
    def from_dict(cls, data, sides):
        """Build a config from untrusted input, with clear errors for bad values."""
        limits = {"floors": (1, 4), "setback": (0, 100), "corridor": (MIN_CORRIDOR, 10),
                  "wall": (0, 2), "garage": (0, 1), "stairs": (0, 1), "living": (1, 3),
                  "front_edge": (0, sides - 1), "side_edge": (-1, sides - 1)}
        values = {}
        for f in fields(cls):
            raw = data.get(f.name, f.default)
            if f.type in (bool, "bool"):
                values[f.name] = bool(raw)
                continue
            whole = f.type in (int, "int")
            try:
                value = float(raw)
            except (TypeError, ValueError):
                raise ValueError(f"'{f.name}' must be a number.") from None
            low, high = limits.get(f.name, (0, 10 if whole else 500))
            if not low <= value <= high:
                raise ValueError(f"'{f.name}' must be between {low:g} and {high:g}.")
            if whole and value != int(value):
                raise ValueError(f"'{f.name}' must be a whole number.")
            values[f.name] = int(value) if whole else value
        cfg = cls(**values)
        if cfg.side_edge == cfg.front_edge:
            raise ValueError("The side street must be a different plot side from the front street.")
        if cfg.garage and cfg.garage_side and cfg.side_edge < 0:
            raise ValueError("Choose the side street before placing the garage door on it.")
        if cfg.private_bath > cfg.master + cfg.bedroom:
            raise ValueError("There are more private bathrooms than bedrooms.")
        if cfg.open_kitchen and not (cfg.kitchen and cfg.dining):
            raise ValueError("An open kitchen needs both a kitchen and a dining area.")
        return cfg

    def requested(self):
        """Requested indoor spaces as {type: count}."""
        counts = {t: getattr(self, t) for t in ROOMS}
        counts["bath"] += self.private_bath
        counts["stairs"] *= self.floors
        return {t: n for t, n in counts.items() if n}

    def as_dict(self):
        return asdict(self)


def rectangle(w, h):
    return [(0, 0), (w, 0), (w, h), (0, h)]


PRESETS = {
    "1": ("Check 1: basic layout, 60 x 100 ft", rectangle(60, 100), Config()),
    "3": ("Check 3: irregular five-sided plot",
          [(0, 0), (70, 0), (79.39, 54.19), (21, 68), (0, 40)],
          Config(laundry=0, garage=1, side_edge=4)),
    "5": ("Check 5: garage, front garden and backyard, 65 x 100 ft", rectangle(65, 100),
          Config(bath=1, private_bath=1, laundry=0, garage=1, side_edge=3, garage_side=True,
                 front_garden_depth=20, front_garden_width=30, backyard_width=10, backyard_depth=8)),
    "7": ("Check 7: deliberate failure, 25 x 35 ft", rectangle(25, 35),
          Config(floors=2, bedroom=4, bath=3, garage=1, corridor=3, wall=0)),
    "9": ("Check 9: adjacency and privacy, 45 x 80 ft", rectangle(45, 80),
          Config(bedroom=2, bath=1, laundry=0, garage=1, open_kitchen=True)),
}

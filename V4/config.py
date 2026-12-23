"""Room catalogue, settings and examples. All lengths are in feet.

To add a room type, add one line to ROOM_TYPES. Nothing else needs to change.
"""
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RoomType:
    label: str
    group: str            # public, private, service, attached, garage, outdoor or core
    low: tuple            # smallest acceptable rectangle (short side, long side)
    pref: float           # comfortable area, sq ft
    high: float           # largest sensible area, sq ft
    light: bool = False   # should have an outside wall for a window


ROOM_TYPES = {
    "living":    RoomType("Living Room", "public", (10, 12), 260, 620, True),
    "family":    RoomType("Family Room", "public", (10, 12), 280, 640, True),
    "dining":    RoomType("Dining Room", "public", (7, 10), 160, 330, True),
    "kitchen":   RoomType("Kitchen", "public", (5, 10), 170, 340, True),
    "bedroom":   RoomType("Bedroom", "private", (7, 10), 150, 310, True),
    "primary":   RoomType("Primary Bedroom", "private", (10, 12), 220, 430, True),
    "guest":     RoomType("Guest Bedroom", "private", (7, 10), 150, 300, True),
    "bath":      RoomType("Bathroom", "service", (5, 7), 55, 120),
    "powder":    RoomType("Powder Room", "service", (3.5, 5.5), 28, 50),
    "ensuite":   RoomType("Private Bathroom", "attached", (5, 7), 70, 150),
    "closet":    RoomType("Walk-in Closet", "attached", (4, 5), 45, 130),
    "pantry":    RoomType("Pantry", "attached", (4, 4), 35, 80),
    "laundry":   RoomType("Laundry Room", "service", (5, 5), 55, 120),
    "mudroom":   RoomType("Mudroom", "service", (5, 5), 55, 110),
    "storage":   RoomType("Storage", "service", (4, 5), 45, 130),
    "utility":   RoomType("Utility Room", "service", (4, 5), 40, 100),
    "prayer":    RoomType("Prayer Room", "service", (5, 5), 50, 110),
    "office":    RoomType("Office", "flex", (7, 9), 120, 230, True),
    "media":     RoomType("Media Room", "flex", (10, 12), 200, 420),
    "playroom":  RoomType("Playroom", "flex", (9, 10), 170, 360, True),
    "gym":       RoomType("Home Gym", "flex", (9, 10), 160, 330),
    "workshop":  RoomType("Workshop", "flex", (8, 10), 150, 320),
    "other":     RoomType("Other Room", "flex", (6, 8), 120, 260),
    "garage":    RoomType("1-Car Garage", "garage", (12, 20), 285, 340),
    "garage2":   RoomType("2-Car Garage", "garage", (20, 20), 480, 580),
    "courtyard": RoomType("Courtyard", "outdoor", (8, 8), 130, 420),
    "patio":     RoomType("Covered Patio", "outdoor", (8, 8), 150, 420),
    "stairs":    RoomType("Staircase", "core", (7, 10), 80, 95),
}

# garages: widest sensible width and longest sensible length, along the way the car drives
GARAGE_LIMITS = {"garage": (15, 28), "garage2": (25, 28)}
# widths below this work, but feel tight
COMFORT = {"living": 13, "family": 12.5, "dining": 9.5, "kitchen": 8.5, "bedroom": 9.5, "guest": 9.5, "primary": 12,
           "office": 8.5, "media": 11.5, "playroom": 10, "gym": 10, "bath": 5.8, "ensuite": 6, "closet": 5,
           "laundry": 5.8, "mudroom": 5.5, "workshop": 9, "other": 8.5}
BEDS = ("bedroom", "primary", "guest")
GARAGES = ("garage", "garage2")
WASH = ("bath", "powder", "ensuite")
SIZES = {"S": 0.72, "M": 1.0, "L": 1.4, "XL": 1.9}

MIN_INTERIOR_DOOR = 28 / 12
MIN_EXTERIOR_DOOR = 32 / 12
MIN_VEHICLE_DOOR = 8.0
MIN_CORRIDOR = 3.0
MIN_OPENING = 6.0
DRIVEWAY = 10.0
WALKWAY = 3.0
CORRIDOR_ALLOWANCE = 0.10
MAX_ROOMS = 40

PLANS = ("closed", "kitchen_dining", "open")   # which public rooms are open to each other


@dataclass
class Room:
    id: str
    type: str
    name: str
    size: str = "M"
    floor: int = 0          # 0 = let the planner choose
    scale: float = 1.0      # changed by the Bigger and Smaller buttons
    host: str = ""          # room this one is entered from (private bathroom, closet, pantry)

    @property
    def kind(self):
        return ROOM_TYPES[self.type]

    @property
    def weight(self):
        return self.kind.pref * SIZES[self.size] * self.scale


NUMBERS = {   # name: (default, low, high)
    "floors": (1, 1, 4), "setback_front": (5, 0, 200), "setback_side": (5, 0, 200),
    "setback_rear": (5, 0, 200), "corridor": (4, MIN_CORRIDOR, 10), "wall": (0.5, 0, 2),
    "house_area": (0, 0, 100000), "house_share": (100, 25, 100), "front_edge": (0, 0, 59), "side_edge": (-1, -1, 59),
    "front_garden_depth": (0, 0, 300), "front_garden_width": (0, 0, 300),
    "backyard_width": (0, 0, 300), "backyard_depth": (0, 0, 300),
}
WHOLE = ("floors", "front_edge", "side_edge")


@dataclass
class Config:
    rooms: list = field(default_factory=list)
    floors: int = 1
    setback_front: float = 5
    setback_side: float = 5
    setback_rear: float = 5
    corridor: float = 4
    wall: float = 0.5
    house_share: float = 100     # percent of the buildable area the house may cover
    house_area: float = 0        # target sq ft per floor, or 0 to fill the buildable area
    plan: str = "closed"
    stairs: bool = True          # add a staircase when there is more than one floor
    front_edge: int = 0
    side_edge: int = -1          # second street on a corner plot, or -1
    garage_side: bool = False    # garage at the rear with its door on the side street
    front_garden_depth: float = 0
    front_garden_width: float = 0
    backyard_width: float = 0
    backyard_depth: float = 0

    @classmethod
    def from_dict(cls, data, sides):
        """Build settings from untrusted input, with clear errors for bad values."""
        values = {}
        for name, (default, low, high) in NUMBERS.items():
            try:
                value = float(data.get(name, default))
            except (TypeError, ValueError):
                raise ValueError(f"'{name.replace('_', ' ')}' must be a number.") from None
            if not low <= value <= high:
                raise ValueError(f"'{name.replace('_', ' ')}' must be between {low:g} and {high:g}.")
            if name in WHOLE and value != int(value):
                raise ValueError(f"'{name.replace('_', ' ')}' must be a whole number.")
            values[name] = int(value) if name in WHOLE else value
        plan = data.get("plan", "closed")
        if plan not in PLANS:
            raise ValueError("Unknown open-plan setting.")
        cfg = cls(rooms=read_rooms(data.get("rooms"), values["floors"]), plan=plan,
                  stairs=bool(data.get("stairs", True)), garage_side=bool(data.get("garage_side")), **values)
        cfg.check(sides)
        return cfg

    def check(self, sides):
        if self.front_edge >= sides or self.side_edge >= sides:
            raise ValueError("Choose a street side that exists on this plot.")
        if self.side_edge == self.front_edge:
            raise ValueError("The side street must be a different plot side from the front street.")
        types = [r.type for r in self.rooms]
        if "living" not in types:
            raise ValueError("Add a living room. The main entrance opens into it.")
        if sum(t in GARAGES for t in types) > 1:
            raise ValueError("Use one garage. For two cars, choose the 2-car garage.")
        if self.garage_side and any(t in GARAGES for t in types) and self.side_edge < 0:
            raise ValueError("Choose the side street before placing the garage door on it.")
        if bool(self.front_garden_depth) != bool(self.front_garden_width) or \
                bool(self.backyard_width) != bool(self.backyard_depth):
            raise ValueError("Give both a width and a depth for each garden.")
        assign_hosts(self.rooms)

    def garage(self):
        return next((r for r in self.rooms if r.type in GARAGES), None)

    def all_rooms(self):
        """Requested rooms plus one staircase per floor when needed."""
        extra = [Room(f"stairs-{f}", "stairs", "Staircase", floor=f) for f in range(1, self.floors + 1)] \
            if self.stairs and self.floors > 1 else []
        return self.rooms + extra


def read_rooms(items, floors):
    if not isinstance(items, list) or not items:
        raise ValueError("Add at least one room.")
    if len(items) > MAX_ROOMS:
        raise ValueError(f"Use at most {MAX_ROOMS} rooms.")
    rooms, counts = [], {}
    given = [item.get("id") if isinstance(item, dict) else None for item in items]
    keep = all(isinstance(i, str) and re.fullmatch(r"r\d{1,5}", i) for i in given) and len(set(given)) == len(given)
    for i, item in enumerate(items):
        if not isinstance(item, dict) or item.get("type") not in ROOM_TYPES or item["type"] == "stairs":
            raise ValueError(f"Room {i + 1} has an unknown type.")
        kind, size = item["type"], item.get("size", "M")
        if size not in SIZES:
            raise ValueError(f"Room {i + 1} has an unknown size.")
        try:
            floor, scale = int(item.get("floor", 0) or 0), float(item.get("scale", 1) or 1)
        except (TypeError, ValueError):
            raise ValueError(f"Room {i + 1} has an invalid floor or scale.") from None
        if not 0 <= floor <= floors:
            raise ValueError(f"Room {i + 1} is set to a floor that doesn't exist.")
        counts[kind] = counts.get(kind, 0) + 1
        name = str(item.get("name") or "").strip()[:40]
        rooms.append(Room(given[i] if keep else f"r{i + 1}", kind, name, size, floor, min(4.0, max(0.25, scale))))
    seen = {}
    for room in rooms:                              # number repeated names: Bedroom 1, Bedroom 2
        seen[room.type] = seen.get(room.type, 0) + 1
        if not room.name:
            room.name = room.kind.label + (f" {seen[room.type]}" if counts[room.type] > 1 else "")
    return rooms


def assign_hosts(rooms):
    """Give each private bathroom and closet a bedroom, and each pantry a kitchen."""
    beds = sorted((r for r in rooms if r.type in BEDS), key=lambda r: r.type != "primary")
    kitchens = [r for r in rooms if r.type == "kitchen"]
    for kind, hosts, need in (("ensuite", beds, "bedroom"), ("closet", beds, "bedroom"),
                              ("pantry", kitchens, "kitchen")):
        for i, room in enumerate(r for r in rooms if r.type == kind):
            if i >= len(hosts):
                raise ValueError(f"There are more {room.kind.label.lower()}s than {need}s.")
            room.host = hosts[i].id
            if room.floor or hosts[i].floor:
                room.floor = hosts[i].floor


def room_list(text):
    """'2 bedroom, 1 bath' -> list of room dictionaries. A size can follow a slash: '1 living/L'."""
    out = []
    for part in text.split(","):
        count, kind = part.split()
        kind, _, size = kind.partition("/")
        out += [{"type": kind, "size": size or "M"} for _ in range(int(count))]
    return out


def rectangle(w, h):
    return [(0, 0), (w, 0), (w, h), (0, h)]


def example(name, points, rooms, **settings):
    return {"name": name, "points": points, "config": {**{k: v[0] for k, v in NUMBERS.items()},
            "plan": "closed", "stairs": True, "garage_side": False, **settings, "rooms": room_list(rooms)}}


EXAMPLES = {
    "family": example("Family home", rectangle(70, 110),
                      "1 living/L, 1 family, 1 dining, 1 kitchen, 1 pantry, 1 primary, 1 ensuite, 1 closet, 3 bedroom, "
                      "2 bath, 1 powder, 1 laundry, 1 office, 1 garage2",
                      setback_front=20, setback_rear=15, plan="kitchen_dining"),
    "narrow": example("Two-storey narrow lot", rectangle(30, 90),
                      "1 living, 1 dining, 1 kitchen, 1 powder, 1 laundry, 1 garage, 1 primary, 1 ensuite, 2 bedroom, 1 bath",
                      floors=2, setback_front=20, setback_side=3, setback_rear=20, plan="open"),
    "wide": example("Wide shallow lot", rectangle(110, 60),
                    "1 living/L, 1 family, 1 dining, 1 kitchen, 1 primary, 1 ensuite, 1 closet, 2 bedroom, 1 bath, "
                    "1 powder, 1 laundry, 1 office, 1 garage2", setback_front=15, setback_rear=10, plan="open"),
    "lshape": example("L-shaped lot", [(0, 0), (90, 0), (90, 50), (50, 50), (50, 100), (0, 100)],
                      "1 living, 1 dining, 1 kitchen, 3 bedroom, 2 bath, 1 laundry, 1 garage"),
    "small": example("Small cottage", rectangle(40, 50),
                     "1 living, 1 kitchen, 1 dining, 1 bedroom, 1 bath", plan="kitchen_dining"),
}

# used only by run_checks.py
TESTS = {
    "check1": example("Check 1: basic layout", rectangle(60, 100),
                      "1 living, 1 dining, 1 kitchen, 3 bedroom, 2 bath, 1 laundry"),
    "check3": example("Check 3: irregular five-sided plot",
                      [(0, 0), (70, 0), (79.39, 54.19), (21, 68), (0, 40)],
                      "1 living, 1 dining, 1 kitchen, 3 bedroom, 2 bath, 1 garage", side_edge=4),
    "check5": example("Check 5: garage and gardens", rectangle(65, 100),
                      "1 living, 1 dining, 1 kitchen, 3 bedroom, 1 bath, 1 ensuite, 1 garage",
                      side_edge=3, garage_side=True, front_garden_depth=20, front_garden_width=30,
                      backyard_width=10, backyard_depth=8),
    "check7": example("Check 7: deliberate failure", rectangle(25, 35),
                      "1 living, 1 dining, 1 kitchen, 4 bedroom, 3 bath, 1 laundry, 1 garage",
                      floors=2, corridor=3, wall=0, stairs=False),
    "check9": example("Check 9: adjacency and privacy", rectangle(45, 80),
                      "1 living, 1 dining, 1 kitchen, 2 bedroom, 1 bath, 1 garage", plan="kitchen_dining"),
}

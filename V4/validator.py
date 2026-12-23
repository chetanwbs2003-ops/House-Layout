"""Independent rule check.

Works only from the exported coordinates and the request. It never uses the planner's own
calculations, so a mistake in the planner shows up here as a failed rule.
"""
import math
from collections import deque

import geometry as g
from config import (BEDS, DRIVEWAY, GARAGE_LIMITS, GARAGES, MIN_CORRIDOR, MIN_EXTERIOR_DOOR, MIN_INTERIOR_DOOR,
                    MIN_OPENING, MIN_VEHICLE_DOOR, ROOM_TYPES, WALKWAY)

TOL, AREA_TOL = 0.01, 0.05
PUBLIC = ("living", "family", "dining", "kitchen")
PASSAGE = PUBLIC + ("corridor", "courtyard")
TO_GARAGE = ("mudroom", "laundry", "utility", "storage", "workshop")


def validate(plot, cfg, layout):
    """Return a list of {rule, label, passed, detail}."""
    return Validator(plot, cfg, layout).run()


def middle(door):
    return (door["a"][0] + door["b"][0]) / 2, (door["a"][1] + door["b"][1]) / 2


class Validator:
    """Everything is turned so the front street runs along y = 0."""

    def __init__(self, plot, cfg, layout):
        self.cfg, self.results = cfg, []
        frame = g.Frame(plot, cfg.front_edge, False)
        turn = self.turn = lambda poly: [frame.to_local(tuple(p)) for p in poly]
        self.plot = turn(plot)
        self.sides = g.edges(self.plot)
        self.zone = g.inset(self.plot, [self.setback(i, a, b) for i, (a, b) in enumerate(self.sides)])
        self.outline = {f["floor"]: [turn(p) for p in f["footprint"]] for f in layout["floors"]}
        self.rooms = {r["id"]: {**r, "floor": f["floor"], "polygon": turn(r["polygon"])}
                      for f in layout["floors"] for r in f["rooms"] + f["corridors"]}
        every = [{**d, "a": frame.to_local(d["a"]), "b": frame.to_local(d["b"]), "floor": f["floor"]}
                 for f in layout["floors"] for d in f["doors"]]
        known = set(self.rooms) | {"outside"}
        self.doors = [d for d in every if {d["from"], d["to"]} <= known and d["from"] != "outside"]
        self.lost = [f"{d['id']} leads to a missing room" for d in every if d not in self.doors]
        self.site = {k: ([turn(p) for p in v] if isinstance(v[0][0], list) else [turn(v)])
                     for k, v in layout["site"].items() if v}

    def setback(self, i, a, b):
        cfg = self.cfg
        if i == cfg.front_edge:
            return cfg.setback_front
        # the front side runs left to right, so a rear side runs right to left
        return cfg.setback_rear if (b[0] - a[0]) / math.dist(a, b) < -0.7 else cfg.setback_side

    # ----- helpers

    def record(self, rule, label, problems):
        problems = [p for p in problems if p]
        self.results.append({"rule": rule, "label": label, "passed": not problems,
                             "detail": "; ".join(problems[:4])})

    def of_type(self, *kinds):
        return [r for r in self.rooms.values() if r["type"] in kinds]

    def of_kind(self, kind):
        return [d for d in self.doors if d["kind"] == kind]

    def neighbours(self, rid):
        """Rooms connected to this one by a door or opening."""
        return [self.rooms[d["to"] if d["from"] == rid else d["from"]] for d in self.doors
                if rid in (d["from"], d["to"]) and d["to"] != "outside"]

    def on_wall(self, door, polygon):
        """The door's full width lies along this polygon's wall, within one wall thickness."""
        reach = self.cfg.wall + TOL
        for a, b in g.edges(polygon):
            along = abs((door["b"][0] - door["a"][0]) * (b[1] - a[1]) -
                        (door["b"][1] - door["a"][1]) * (b[0] - a[0])) < 1e-2 * math.dist(a, b)
            if along and all(g.segment_distance(p, a, b) <= reach for p in (door["a"], door["b"])):
                return True
        return False

    def share_wall(self, p, q):
        """Two rooms face each other across one wall."""
        for a, b in g.edges(p):
            length = math.dist(a, b)
            for c, d in g.edges(q):
                dc, dd = -g.line_distance(c, a, b), -g.line_distance(d, a, b)
                if abs(dc - dd) > TOL or not -TOL <= dc <= self.cfg.wall + TOL:
                    continue
                s = sorted(((v[0] - a[0]) * (b[0] - a[0]) + (v[1] - a[1]) * (b[1] - a[1])) / length for v in (c, d))
                if min(s[1], length) - max(s[0], 0) > TOL:
                    return True
        return False

    def outward(self, door):
        """Which way an outside door faces, judged from the house outline."""
        (ax, ay), (bx, by) = door["a"], door["b"]
        nx, ny = (by - ay), -(bx - ax)
        size = math.hypot(nx, ny) or 1
        nx, ny = nx / size, ny / size
        mx, my = middle(door)
        step = self.cfg.wall + 0.3
        inside = lambda s: any(g.point_in_polygon((mx + nx * s, my + ny * s), p) for p in self.outline[door["floor"]])
        if inside(step) == inside(-step):
            return None
        return (-nx, -ny) if inside(step) else (nx, ny)

    def faces(self, door, side):
        out = self.outward(door)
        a, b = self.sides[side]
        length = math.dist(a, b)
        return out is not None and (out[0] * (b[1] - a[1]) - out[1] * (b[0] - a[0])) / length > 0.7

    # ----- rules

    def run(self):
        cfg = self.cfg
        self.inside_setback()
        self.program()
        self.sizes()
        self.overlaps()
        self.door_rules()
        self.swings()
        self.entrance()
        self.private_rooms()
        if cfg.plan != "closed" and self.of_type("kitchen") and self.of_type("dining"):
            self.open_plan()
        if cfg.garage():
            self.garage()
        self.paths()
        self.gardens()
        self.reachable()
        if not cfg.house_area and cfg.house_share == 100:
            self.coverage()
        return self.results

    def inside_setback(self):
        shapes = [p for loops in self.outline.values() for p in loops]
        ok = self.zone and all(g.contains(self.zone, s, TOL) for s in shapes)
        rooms = all(any(g.contains(o, r["polygon"], TOL) for o in self.outline[r["floor"]]) for r in self.rooms.values())
        self.record("setback", "House stays inside the setback lines",
                    [None if ok else "the outline crosses a setback", None if rooms else "a room is outside the outline"])

    def program(self):
        want = {r.id: r.type for r in self.cfg.all_rooms()}
        have = {r["id"]: r["type"] for r in self.rooms.values() if r["type"] != "corridor"}
        names = {r.id: r.name for r in self.cfg.all_rooms()}
        problems = [f"{names[i]} is missing" for i, t in want.items() if have.get(i) != t]
        problems += [f"{self.rooms[i]['label']} was not requested" for i in have if i not in want]
        for r in self.cfg.rooms:
            if r.floor and r.id in have and self.rooms[r.id]["floor"] != r.floor:
                problems.append(f"{r.name} is on the wrong floor")
        self.record("program", "Every requested room is present, with no extras", problems)

    def sizes(self):
        problems = []
        for r in self.rooms.values():
            if r["type"] == "corridor":
                # the narrowest straight run between facing walls
                if any(math.dist(a, b) < MIN_CORRIDOR - TOL for a, b in g.edges(r["polygon"])
                       if g.is_convex(r["polygon"]) and len(r["polygon"]) == 4 and abs(a[0] - b[0]) * abs(a[1] - b[1]) < 1e-6):
                    problems.append("a corridor is too narrow")
                continue
            a, b = ROOM_TYPES[r["type"]].low
            if not g.fits_rectangle(r["polygon"], a, b):
                problems.append(f"{r['label']} can't fit {a:g} x {b:g} ft")
        self.record("sizes", "Rooms and corridors meet minimum sizes", problems)

    def overlaps(self):
        problems, items = [], list(self.rooms.values())
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                if a["floor"] == b["floor"] and g.shape_overlap(a["polygon"], b["polygon"]) > AREA_TOL:
                    problems.append(f"{a['label']} overlaps {b['label']}")
        self.record("overlap", "No rooms or corridors overlap", problems)

    def door_rules(self):
        problems = list(self.lost)
        least = {"door": MIN_INTERIOR_DOOR, "opening": MIN_OPENING, "passage": 2.8, "garage_house": MIN_EXTERIOR_DOOR,
                 "main_entrance": MIN_EXTERIOR_DOOR, "back": MIN_EXTERIOR_DOOR, "garage_vehicle": MIN_VEHICLE_DOOR}
        for d in self.doors:
            for end in (d["from"], d["to"]):
                if end != "outside" and not self.on_wall(d, self.rooms[end]["polygon"]):
                    problems.append(f"{d['id']} is not on a wall of {self.rooms[end]['label']}")
            if math.dist(d["a"], d["b"]) < least[d["kind"]] - TOL:
                problems.append(f"{d['id']} is too narrow")
            if d["to"] == "outside" and self.outward(d) is None:
                problems.append(f"{d['id']} does not lead outside")
        for r in self.rooms.values():
            if not self.neighbours(r["id"]) and len(self.rooms) > 1:
                problems.append(f"{r['label']} has no door")
        self.record("doors", "Every room has a door on a shared wall", problems)

    def swings(self):
        """No door may hit another door or a wall when it opens."""
        problems, shapes = [], []
        for d in self.doors:
            if d.get("style") == "hinged":
                h, a, b = (self.turn([d["swing"][k]])[0] for k in ("hinge", "tip", "open"))
                r = math.dist(h, a)
                arc = [(h[0] + (a[0] - h[0]) * math.cos(k) + (b[0] - h[0]) * math.sin(k),
                        h[1] + (a[1] - h[1]) * math.cos(k) + (b[1] - h[1]) * math.sin(k))
                       for k in (math.pi / 2 * i / 8 for i in range(9))]
                if abs(math.dist(h, b) - r) > 0.02 or not g.contains(self.rooms[d["swing"]["room"]]["polygon"], [h] + arc, 0.05):
                    problems.append(f"{d['id']} opens into a wall")
                shapes.append((d, [h] + arc))
            elif d["kind"] in ("door", "garage_house") and d.get("style") != "pocket":
                problems.append(f"{d['id']} has no way to open")
        for i, (d, p) in enumerate(shapes):
            for e, q in shapes[i + 1:]:
                if d["floor"] == e["floor"] and g.shape_overlap(p, q) > 0.03:
                    problems.append(f"{d['id']} and {e['id']} hit each other")
        self.record("swings", "Doors open without hitting anything", problems)

    def entrance(self):
        doors, problems = self.of_kind("main_entrance"), []
        if len(doors) != 1:
            problems.append(f"{len(doors)} main entrances")
        for d in doors:
            if self.rooms[d["from"]]["type"] != "living":
                problems.append("does not open into the living room")
            if not self.faces(d, self.cfg.front_edge):
                problems.append("does not face the front street")
        living = {d["from"] for d in doors}
        extra = [d for d in self.of_kind("back") if d["from"] in living]
        if extra and not self.cfg.backyard_width:
            problems.append("the living room has a second outside door")
        self.record("entrance", "Main entrance faces the street and opens into the living room", problems)

    def private_rooms(self):
        problems = []
        hosts = {r.id: r.host for r in self.cfg.rooms if r.host}
        for r in self.rooms.values():
            near = self.neighbours(r["id"])
            if r["id"] in hosts:
                if [n["id"] for n in near] != [hosts[r["id"]]]:
                    problems.append(f"{r['label']} is not entered from its own room")
            elif r["type"] == "bath" and [n["type"] for n in near] != ["corridor"]:
                problems.append(f"{r['label']} does not open into a corridor")
            elif r["type"] in BEDS:
                others = [n for n in near if n["type"] != "corridor" and hosts.get(n["id"]) != r["id"]]
                if others or not any(n["type"] == "corridor" for n in near):
                    problems.append(f"{r['label']} does not open only into a corridor")
        self.record("privacy", "Bedrooms and shared bathrooms open into a corridor", problems)

    def open_plan(self):
        wide = [d for d in self.of_kind("opening")
                if {self.rooms[d["from"]]["type"], self.rooms[d["to"]]["type"]} == {"kitchen", "dining"}]
        need = min(len(self.of_type("kitchen")), len(self.of_type("dining")))
        problems = [] if len(wide) >= need else ["no 6 ft opening between them"]
        if self.cfg.plan == "kitchen_dining":
            problems += ["the kitchen opens into the living room" for r in self.of_type("kitchen")
                         for d in self.of_kind("opening") if r["id"] in (d["from"], d["to"])
                         and "living" in (self.rooms[d["from"]]["type"], self.rooms[d["to"]]["type"])]
        self.record("open_plan", "Kitchen is open to the dining room", problems)

    def garage(self):
        found = self.of_type(*GARAGES)
        if not found:
            return self.record("garage", "Garage has a house door and a street door", ["the garage is missing"])
        room, problems = found[0], []
        near = self.neighbours(room["id"])
        if not near or any(n["type"] not in PASSAGE + TO_GARAGE for n in near):
            problems.append("no suitable door into the house")
        vehicle = self.of_kind("garage_vehicle")
        street = self.cfg.side_edge if self.cfg.garage_side else self.cfg.front_edge
        if len(vehicle) != 1 or vehicle[0]["from"] != room["id"]:
            problems.append("no vehicle door")
        elif not self.faces(vehicle[0], street):
            problems.append("the vehicle door does not face the street")
        x0, y0, x1, y1 = g.bounds(room["polygon"])
        long, wide = (x1 - x0, y1 - y0) if self.cfg.garage_side else (y1 - y0, x1 - x0)
        if wide > GARAGE_LIMITS[room["type"]][0] + 1.6 or long < wide * (1.2 if room["type"] == "garage" else 0.85):
            problems.append("it does not run in the driving direction")
        self.record("garage", "Garage has a house door and a vehicle door facing the street", problems)
        self.record("garage_bedroom", "No bedroom shares a wall with the garage",
                    [r["label"] for r in self.of_type(*BEDS)
                     if r["floor"] == room["floor"] and self.share_wall(room["polygon"], r["polygon"])])
        if self.cfg.garage_side:
            x0, _, x1, top = g.bounds(room["polygon"])
            behind = [r["label"] for r in self.rooms.values() if r is not room and r["floor"] == 1
                      for b in [g.bounds(r["polygon"])]
                      if b[3] > top + TOL and min(b[2], x1) - max(b[0], x0) > TOL]
            self.record("garage_rear", "Garage is along the rear boundary", behind)

    def paths(self):
        problems, cfg = [], self.cfg
        jobs = [("walkway", WALKWAY, cfg.front_edge, "main_entrance")]
        if cfg.garage():
            jobs.append(("driveway", DRIVEWAY, cfg.side_edge if cfg.garage_side else cfg.front_edge, "garage_vehicle"))
        for name, need, street, kind in jobs:
            path = self.site.get(name, [None])[0]
            door = next(iter(self.of_kind(kind)), None)
            if path is None or door is None:
                problems.append(f"the {name} or its door is missing")
                continue
            if g.area(path) > 0.5 and not g.contains(self.plot, path, 0.02):
                problems.append(f"the {name} leaves the plot")
            if sum(abs(g.line_distance(p, *self.sides[street])) <= 0.02 for p in path) < 2:
                problems.append(f"the {name} does not reach the street")
            length = math.dist(door["a"], door["b"])
            u = [(door["b"][i] - door["a"][i]) / length for i in (0, 1)]
            spread = [p[0] * u[0] + p[1] * u[1] for p in path]
            ends = [p[0] * u[0] + p[1] * u[1] for p in (door["a"], door["b"])]
            if max(spread) - min(spread) < need - TOL:
                problems.append(f"the {name} is too narrow")
            if min(ends) < min(spread) - TOL or max(ends) > max(spread) + TOL or \
                    g.boundary_distance(door["a"], path) > cfg.wall / 2 + 0.02:
                problems.append(f"the {name} does not line up with its door")
            if any(g.shape_overlap(path, o) > AREA_TOL for o in self.outline[1]):
                problems.append(f"the {name} overlaps the house")
        if len(jobs) == 2 and {"walkway", "driveway"} <= set(self.site) and \
                g.shape_overlap(self.site["walkway"][0], self.site["driveway"][0]) > AREA_TOL:
            problems.append("the walkway and driveway overlap")
        self.record("paths", "Walkway and driveway are clear and reach the street", problems)

    def gardens(self):
        cfg = self.cfg
        front, back = self.site.get("front_garden", []), self.site.get("backyard", [])
        if cfg.front_garden_depth:
            house = min(p[1] for o in self.outline[1] for p in o)
            good = [p for p in front if min(q[1] for q in p) < TOL and max(q[1] for q in p) <= house + TOL
                    and self.holds(p, cfg.front_garden_width, cfg.front_garden_depth)]
            self.record("front_garden", "Front garden has its requested size, in front of the house",
                        [] if good else ["no part is large enough"])
        if cfg.backyard_width:
            problems, door = [], next(iter(self.of_kind("back")), None)
            yard = back[0] if back else None
            if not yard or not g.fits_rectangle(yard, cfg.backyard_width, cfg.backyard_depth):
                problems.append("too small")
            if door is None:
                problems.append("no door from the house")
            elif yard and g.boundary_distance(middle(door), yard) > cfg.wall / 2 + 0.02:
                problems.append("the back door does not open onto it")
            self.record("backyard", "Backyard has its requested size and a door from the house", problems)
        problems, spaces = [], front + back
        solid = self.outline[1] + [p for k in ("walkway", "driveway") for p in self.site.get(k, []) if g.area(p) > 0.5]
        for i, p in enumerate(spaces):
            if not g.contains(self.plot, p, 0.02):
                problems.append("a garden leaves the plot")
            if any(g.shape_overlap(p, q) > AREA_TOL for q in solid + spaces[i + 1:]):
                problems.append("a garden overlaps something")
        self.record("outdoor", "Gardens stay on the plot and overlap nothing", problems)

    @staticmethod
    def holds(poly, w, h):
        """A w wide by h deep rectangle fits against the street."""
        xs = {p[0] for p in poly} | {p[0] - w for p in poly}
        return any(g.contains(poly, g.corners((x, 0, x + w, h)), 0.02) for x in xs)

    def reachable(self):
        """Walk from the main entrance. On upper floors, start where the stairs arrive."""
        problems, reached = [], set()
        for f in self.outline:
            if f == 1:
                starts = [d["from"] for d in self.of_kind("main_entrance")]
            else:
                stairs = [r["id"] for r in self.of_type("stairs") if r["floor"] == f]
                starts = [n["id"] for s in stairs for n in self.neighbours(s)] if stairs else \
                    [r["id"] for r in self.of_type("corridor") if r["floor"] == f]
            queue = deque(starts)
            reached.update(starts)
            while queue:
                here = self.rooms[queue.popleft()]
                for n in self.neighbours(here["id"]):
                    own = n.get("host") == here["id"]
                    way = here["type"] in PASSAGE or own or (here["type"] in TO_GARAGE and n["type"] in GARAGES)
                    if way and n["id"] not in reached:
                        reached.add(n["id"])
                        queue.append(n["id"])
        problems = [f"{r['label']} can't be reached" for r in self.rooms.values() if r["id"] not in reached]
        self.record("connectivity", "Every room is reachable without crossing a private room", problems)

    def coverage(self):
        """The house and requested gardens together use the whole buildable area."""
        zone = g.area(self.zone)
        used = sum(g.area(p) for p in self.outline[1])
        cfg, yards = self.cfg, 0.0
        for on, polys in ((cfg.front_garden_depth, [p for k in ("front_garden", "walkway", "driveway") for p in self.site.get(k, [])]),
                          (cfg.backyard_width, self.site.get("backyard", []))):
            if on:
                yards += sum(g.shape_overlap(p, self.zone) for p in polys)
        share = min(1, (used + yards) / zone)
        self.record("coverage", "The whole buildable area is used", [] if share > 0.985 else [f"only {share:.0%} is used"])

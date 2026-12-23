"""Independent rule check.

Works only from the exported coordinates and the request. It never uses the planner's own
calculations, so a mistake in the planner shows up here as a failed rule.
"""
import math
from collections import Counter, deque

import geometry as g
from config import (DRIVEWAY, MIN_CORRIDOR, MIN_EXTERIOR_DOOR, MIN_INTERIOR_DOOR, MIN_OPENING,
                    MIN_VEHICLE_DOOR, ROOMS, WALKWAY)

TOL, AREA_TOL = 0.01, 0.01
BEDS = ("bedroom", "master")
NO_PASSAGE = BEDS + ("bath", "garage", "laundry", "stairs")


def validate(plot, cfg, layout):
    """Return a list of {rule, label, passed, detail}."""
    return Validator(plot, cfg, layout).run()


class Validator:
    def __init__(self, plot, cfg, layout):
        self.plot, self.cfg, self.layout = plot, cfg, layout
        self.zone = g.inset(plot, [cfg.setback] * len(plot))
        self.floors = layout["floors"]
        self.rooms = {r["id"]: {**r, "floor": f["floor"], "polygon": [tuple(p) for p in r["polygon"]]}
                      for f in self.floors for r in f["rooms"] + f["corridors"]}
        every = [{**d, "a": tuple(d["a"]), "b": tuple(d["b"])} for f in self.floors for d in f["doors"]]
        known = set(self.rooms) | {"outside"}
        self.doors = [d for d in every if {d["from"], d["to"]} <= known and d["from"] != "outside"]
        self.orphans = [f"{d['id']} leads to a missing room" for d in every if d not in self.doors]
        self.site = {k: [tuple(p) for p in v] for k, v in layout["site"].items()
                     if k not in ("courtyard", "parking")}
        self.extra = [[tuple(p) for p in poly] for k in ("courtyard", "parking")
                      for poly in layout["site"].get(k, [])]
        n = len(plot)
        self.front = (plot[cfg.front_edge], plot[(cfg.front_edge + 1) % n])
        self.side = (plot[cfg.side_edge], plot[(cfg.side_edge + 1) % n]) if cfg.side_edge >= 0 else None
        self.results = []

    # ----- helpers

    def record(self, rule, label, problems):
        problems = [p for p in problems if p]
        self.results.append({"rule": rule, "label": label, "passed": not problems,
                             "detail": "; ".join(problems[:4])})

    def of_type(self, *kinds):
        return [r for r in self.rooms.values() if r["type"] in kinds]

    def of_kind(self, kind):
        return [d for d in self.doors if d["kind"] == kind]

    def links(self, room_id):
        return [d for d in self.doors if room_id in (d["from"], d["to"]) and "outside" not in (d["from"], d["to"])]

    def sizes(self, room):
        p = room["polygon"]
        return sorted((math.dist(p[0], p[1]), math.dist(p[1], p[2])))

    def footprint(self, floor=None):
        """Room and corridor shapes grown by the wall thickness."""
        t, out = self.cfg.wall, []
        for r in self.rooms.values():
            if floor in (None, r["floor"]):
                p = r["polygon"]
                sides = []
                for a, b in g.edges(p):
                    length = math.dist(a, b)
                    nx, ny = (b[1] - a[1]) / length * t, -(b[0] - a[0]) / length * t
                    sides.append(((a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)))
                out.append([g.intersect_lines(*sides[i - 1], *sides[i]) for i in range(4)])
        return out

    def on_wall(self, door, polygon):
        """The door's full width lies along this polygon's wall."""
        reach = self.cfg.wall / 2 + TOL
        for a, b in g.edges(polygon):
            along = abs((door["b"][0] - door["a"][0]) * (b[1] - a[1]) -
                        (door["b"][1] - door["a"][1]) * (b[0] - a[0])) < 1e-2 * math.dist(a, b)
            if along and all(g.segment_distance(p, a, b) <= reach for p in (door["a"], door["b"])):
                return True
        return False

    def share_wall(self, p, q):
        """Two rooms face each other across one wall for more than the tolerance."""
        t = self.cfg.wall
        for a, b in g.edges(p):
            length = math.dist(a, b)
            for c, d in g.edges(q):
                dc, dd = -g.line_distance(c, a, b), -g.line_distance(d, a, b)
                if abs(dc - dd) > TOL or not -TOL <= dc <= t + TOL:
                    continue
                s = sorted(((v[0] - a[0]) * (b[0] - a[0]) + (v[1] - a[1]) * (b[1] - a[1])) / length for v in (c, d))
                if min(s[1], length) - max(s[0], 0) > TOL:
                    return True
        return False

    def faces(self, door, room, street):
        """The door is on the outer side of the room that points toward this street."""
        mx, my = (door["a"][0] + door["b"][0]) / 2, (door["a"][1] + door["b"][1]) / 2
        cx = sum(p[0] for p in room["polygon"]) / 4
        cy = sum(p[1] for p in room["polygon"]) / 4
        wx, wy = door["b"][0] - door["a"][0], door["b"][1] - door["a"][1]
        nx, ny = wy, -wx
        if nx * (mx - cx) + ny * (my - cy) < 0:
            nx, ny = -nx, -ny
        a, b = street
        ox, oy = b[1] - a[1], -(b[0] - a[0])
        return (nx * ox + ny * oy) / (math.hypot(nx, ny) * math.hypot(ox, oy)) > 0.7

    def door_width_ok(self, door, minimum):
        return math.dist(door["a"], door["b"]) >= minimum - TOL

    def side_lengths(self, poly):
        return sorted((math.dist(poly[0], poly[1]), math.dist(poly[1], poly[2])))

    def reachable(self, start, blocked):
        """Spaces reachable from start without passing through a blocked type."""
        seen, queue = {start}, deque([start])
        while queue:
            here = queue.popleft()
            if here != start and self.rooms[here]["type"] in blocked:
                continue
            for d in self.links(here):
                other = d["to"] if d["from"] == here else d["from"]
                if other not in seen:
                    seen.add(other)
                    queue.append(other)
        return seen

    # ----- rules

    def run(self):
        cfg = self.cfg
        self.setback()
        self.program()
        self.sizes_rule()
        self.overlaps()
        self.door_rule()
        self.entrance()
        if cfg.bath or cfg.private_bath:
            self.bathrooms()
        self.private_zone()
        if cfg.open_kitchen:
            self.kitchen()
        if cfg.garage:
            self.garage()
        self.site_rules()
        self.connectivity()
        return self.results

    def setback(self):
        shapes = self.footprint()
        for f in self.floors:
            shapes += [[tuple(p) for p in poly] for poly in f["footprint"]]
        bad = [s for s in shapes if not self.zone or not g.contains(self.zone, s, TOL)]
        self.record("setback", "House stays inside the setback line", ["footprint crosses the setback"] if bad else [])

    def program(self):
        built = Counter(r["type"] for r in self.rooms.values() if r["type"] != "corridor")
        want = Counter(self.cfg.requested())
        self.record("program", "Every requested room is present, with no extras",
                    [f"{ROOMS[k][0]}: {built[k]} of {want[k]}" for k in ROOMS if built[k] != want[k]])

    def sizes_rule(self):
        bad = []
        for r in self.rooms.values():
            short, long = self.sizes(r)
            low = (MIN_CORRIDOR, 0) if r["type"] == "corridor" else ROOMS[r["type"]][1]
            if short < low[0] - TOL or long < low[1] - TOL:
                bad.append(f"{r['label']} is {short:.1f} x {long:.1f} ft")
        self.record("sizes", "Rooms and corridors meet minimum sizes", bad)

    def overlaps(self):
        bad, items = [], list(self.rooms.values())
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                if a["floor"] == b["floor"] and g.overlap_area(a["polygon"], b["polygon"]) > AREA_TOL:
                    bad.append(f"{a['label']} overlaps {b['label']}")
        self.record("overlap", "No rooms or corridors overlap", bad)

    def door_rule(self):
        bad = list(self.orphans)
        for d in self.doors:
            for end in (d["from"], d["to"]):
                if end != "outside" and not self.on_wall(d, self.rooms[end]["polygon"]):
                    bad.append(f"{d['id']} is not on a wall of {self.rooms[end]['label']}")
            if d["kind"] in ("door", "opening") and not self.door_width_ok(d, MIN_INTERIOR_DOOR):
                bad.append(f"{d['id']} is too narrow")
            if d["to"] == "outside":                      # nothing may stand just outside the door
                room = self.rooms[d["from"]]
                mid = ((d["a"][0] + d["b"][0]) / 2, (d["a"][1] + d["b"][1]) / 2)
                if any(o is not room and o["floor"] == room["floor"] and self.on_wall(d, o["polygon"])
                       for o in self.rooms.values()):
                    bad.append(f"{d['id']} opens into another room at {mid}")
        for r in self.rooms.values():
            if not self.links(r["id"]) and len(self.rooms) > 1 and r["type"] != "corridor":
                bad.append(f"{r['label']} has no door")
        self.record("doors", "Every room has a door on a shared wall", bad)

    def entrance(self):
        doors, bad = self.of_kind("main_entrance"), []
        if len(doors) != 1:
            bad.append(f"{len(doors)} main entrances")
        for d in doors:
            room = self.rooms[d["from"]]
            if room["type"] != "living":
                bad.append("does not open into the living room")
            if not self.faces(d, room, self.front):
                bad.append("does not face the front street")
            if not self.door_width_ok(d, MIN_EXTERIOR_DOOR):
                bad.append("too narrow")
        self.record("entrance", "Main entrance faces the street and opens into the living room", bad)

    def bathrooms(self):
        bad = []
        private = [r for r in self.of_type("bath") if r.get("private")]
        if len(private) != self.cfg.private_bath:
            bad.append(f"{len(private)} private bathrooms, {self.cfg.private_bath} requested")
        for r in self.of_type("bath"):
            links = self.links(r["id"])
            others = [self.rooms[d["to"] if d["from"] == r["id"] else d["from"]]["type"] for d in links]
            allowed = BEDS if r.get("private") else ("corridor",)
            if len(others) != 1 or others[0] not in allowed:
                bad.append(f"{r['label']} opens into {', '.join(others) or 'nothing'}")
        self.record("bathrooms", "Shared bathrooms open into a corridor, private ones into a bedroom", bad)

    def private_zone(self):
        bad, halls = [], {}
        for r in self.of_type(*BEDS):
            types = []
            for d in self.links(r["id"]):
                other = self.rooms[d["to"] if d["from"] == r["id"] else d["from"]]
                types.append(other["type"])
                if other["type"] == "corridor":
                    halls[r["id"]] = other["id"]
            if [t for t in types if t not in ("corridor", "bath")]:
                bad.append(f"{r['label']} opens into {', '.join(types)}")
            if r["id"] not in halls:
                bad.append(f"{r['label']} has no corridor door")
        self.record("bedrooms", "Bedrooms open only into a corridor or their own bathroom", bad)
        if self.cfg.floors == 1 and self.cfg.bath and not self.cfg.private_bath:
            bath_halls = {d["to"] if d["from"] == r["id"] else d["from"]
                          for r in self.of_type("bath") for d in self.links(r["id"])}
            self.record("same_corridor", "Bedrooms reach the shared bathroom through one corridor",
                        [self.rooms[b]["label"] for b, h in halls.items() if h not in bath_halls])

    def kitchen(self):
        bad = []
        openings = self.of_kind("opening")
        wide = [d for d in openings
                if {self.rooms[d["from"]]["type"], self.rooms[d["to"]]["type"]} == {"kitchen", "dining"}
                and self.door_width_ok(d, MIN_OPENING)]
        if len(wide) < min(self.cfg.kitchen, self.cfg.dining):
            bad.append("no 6 ft opening to the dining area")
        for k in self.of_type("kitchen"):
            for d in self.links(k["id"]):
                if "living" in (self.rooms[d["from"]]["type"], self.rooms[d["to"]]["type"]):
                    bad.append("opens into the living room")
        self.record("kitchen", "Kitchen is open to the dining area only", bad)

    def garage(self):
        garages = self.of_type("garage")
        if not garages:
            return self.record("garage", "Garage has a house door and a vehicle door", ["garage is missing"])
        gar, bad = garages[0], []
        house = [d for d in self.of_kind("garage_house") if gar["id"] in (d["from"], d["to"])]
        if len(house) != 1 or not self.door_width_ok(house[0], MIN_EXTERIOR_DOOR):
            bad.append("no valid door into the house")
        for d in self.links(gar["id"]):
            other = self.rooms[d["to"] if d["from"] == gar["id"] else d["from"]]
            if other["type"] in BEDS + ("bath",):
                bad.append(f"door opens into {other['label']}")
        street = self.side if self.cfg.garage_side else self.front
        vehicle = self.of_kind("garage_vehicle")
        if len(vehicle) != 1 or not self.door_width_ok(vehicle[0], MIN_VEHICLE_DOOR):
            bad.append("no valid vehicle door")
        elif not self.faces(vehicle[0], gar, street):
            bad.append("vehicle door does not face the street")
        self.record("garage", "Garage has a house door and a vehicle door facing the street", bad)
        self.record("garage_bedroom", "No bedroom shares a wall with the garage",
                    [r["label"] for r in self.of_type(*BEDS)
                     if r["floor"] == gar["floor"] and self.share_wall(gar["polygon"], r["polygon"])])
        if self.cfg.garage_side:                          # nothing between the garage and the rear line
            # rearward is the direction pointing away from the front street
            depth = lambda p: g.line_distance(p, *self.front)
            along = lambda p: ((p[0] - self.front[0][0]) * (self.front[1][0] - self.front[0][0]) +
                               (p[1] - self.front[0][1]) * (self.front[1][1] - self.front[0][1])) / math.dist(*self.front)
            rear = max(map(depth, gar["polygon"]))
            lo, hi = min(map(along, gar["polygon"])), max(map(along, gar["polygon"]))
            behind = [r["label"] for r in self.rooms.values() if r is not gar
                      and max(map(depth, r["polygon"])) > rear + TOL
                      and min(hi, max(map(along, r["polygon"]))) - max(lo, min(map(along, r["polygon"]))) > TOL]
            self.record("garage_rear", "Garage is the rearmost space, along the rear boundary", behind)

    def site_rules(self):
        cfg, solids = self.cfg, self.footprint(1)
        walk, drive = self.site.get("walkway"), self.site.get("driveway")
        bad = []
        for name, poly, need, street, kind in (("walkway", walk, WALKWAY, self.front, "main_entrance"),
                                               ("driveway", drive, DRIVEWAY,
                                                self.side if cfg.garage_side else self.front, "garage_vehicle")):
            if name == "driveway" and not cfg.garage:
                continue
            if not poly:
                bad.append(f"{name} is missing")
                continue
            if g.area(poly) > AREA_TOL and not g.contains(self.plot, poly, TOL):
                bad.append(f"{name} leaves the plot")
            if sum(abs(g.line_distance(p, *street)) <= TOL for p in poly) < 2:
                bad.append(f"{name} does not reach the street")
            door = next(iter(self.of_kind(kind)), None)
            if door is None:
                bad.append(f"{name} has no door to lead to")
                continue
            u = [(door["b"][i] - door["a"][i]) / math.dist(door["a"], door["b"]) for i in (0, 1)]
            spread = [p[0] * u[0] + p[1] * u[1] for p in poly]
            ends = [p[0] * u[0] + p[1] * u[1] for p in (door["a"], door["b"])]
            if max(spread) - min(spread) < need - TOL:
                bad.append(f"{name} is too narrow")
            if min(ends) < min(spread) - TOL or max(ends) > max(spread) + TOL or \
                    min(g.segment_distance(door["a"], a, b) for a, b in g.edges(poly)) > cfg.wall / 2 + TOL:
                bad.append(f"{name} does not line up with its door")
            if any(g.overlap_area(poly, s) > AREA_TOL for s in solids):
                bad.append(f"{name} overlaps the house")
        if walk and drive and g.overlap_area(walk, drive) > AREA_TOL:
            bad.append("walkway overlaps the driveway")
        self.record("paths", "Walkway and driveway are clear and reach the street", bad)

        front, yard = self.site.get("front_garden"), self.site.get("backyard")
        depth = lambda p: g.line_distance(p, *self.front)
        if cfg.front_garden_depth:
            bad = ["missing"] if not front else []
            if front:
                along = math.dist(front[0], front[1]), math.dist(front[1], front[2])
                deep = max(map(depth, front)) - min(map(depth, front))
                wide = along[0] if abs(along[1] - deep) < TOL else along[1]
                if deep < cfg.front_garden_depth - TOL or wide < cfg.front_garden_width - TOL:
                    bad.append(f"only {deep:.1f} ft deep x {wide:.1f} ft wide")
                if min(map(depth, front)) > TOL:
                    bad.append("does not start at the front plot line")
                if max(map(depth, front)) > min(depth(p) for s in solids for p in s) + TOL:
                    bad.append("not entirely in front of the house")
                if walk and not self.touch(front, walk):
                    bad.append("does not adjoin the walkway")
            self.record("front_garden", "Front garden meets its size and position", bad)
        if cfg.backyard_width:
            bad = ["missing"] if not yard else []
            if yard:
                have, want = self.side_lengths(yard), sorted((cfg.backyard_width, cfg.backyard_depth))
                if have[0] < want[0] - TOL or have[1] < want[1] - TOL:
                    bad.append(f"only {have[0]:.1f} x {have[1]:.1f} ft")
                doors = self.of_kind("back")
                if len(doors) != 1 or not self.door_width_ok(doors[0], MIN_EXTERIOR_DOOR):
                    bad.append("no valid backyard door")
                else:
                    if self.rooms[doors[0]["from"]]["type"] not in ("corridor", "kitchen", "dining", "living"):
                        bad.append("backyard door is in the wrong room")
                    if not self.on_wall(doors[0], yard):
                        bad.append("backyard door does not open onto the backyard")
                # every room that stands in line with the yard must be in front of it
                u = [(self.front[1][i] - self.front[0][i]) / math.dist(*self.front) for i in (0, 1)]
                along = lambda p: p[0] * u[0] + p[1] * u[1]
                lo, hi = min(map(along, yard)), max(map(along, yard))
                facing = [r for r in self.rooms.values() if r["floor"] == 1 and r["type"] != "garage"
                          and min(hi, max(map(along, r["polygon"]))) - max(lo, min(map(along, r["polygon"]))) > TOL]
                if not facing or any(max(map(depth, r["polygon"])) > min(map(depth, yard)) + TOL for r in facing):
                    bad.append("not behind the house")
            self.record("backyard", "Backyard meets its size and has a door from the house", bad)

        gardens = [p for p in (front, yard) if p] + self.extra
        others = solids + [p for p in (walk, drive) if p and g.area(p) > AREA_TOL]
        bad = []
        for i, poly in enumerate(gardens):
            if not g.contains(self.plot, poly, TOL):
                bad.append("an outdoor space leaves the plot")
            if any(g.overlap_area(poly, o) > AREA_TOL for o in others + gardens[i + 1:]):
                bad.append("an outdoor space overlaps something")
        if gardens:
            self.record("outdoor", "Outdoor spaces stay on the plot and overlap nothing", bad)

    def touch(self, p, q):
        return any(self.segments_touch(a, b, c, d) for a, b in g.edges(p) for c, d in g.edges(q))

    @staticmethod
    def segments_touch(a, b, c, d):
        if math.dist(a, b) < TOL or math.dist(c, d) < TOL:
            return False
        if abs(g.line_distance(c, a, b)) > TOL or abs(g.line_distance(d, a, b)) > TOL:
            return False
        length = math.dist(a, b)
        s = sorted(((v[0] - a[0]) * (b[0] - a[0]) + (v[1] - a[1]) * (b[1] - a[1])) / length for v in (c, d))
        return min(s[1], length) - max(s[0], 0) > 1

    def connectivity(self):
        """Start at the main entrance, and on upper floors at the corridor the stairs open into."""
        bad = [] if self.of_kind("main_entrance") else ["no main entrance"]
        reached = set()
        for d in self.of_kind("main_entrance"):
            reached |= self.reachable(d["from"], NO_PASSAGE)
        for f in range(2, self.cfg.floors + 1):
            halls = [r["id"] for r in self.of_type("corridor") if r["floor"] == f]
            for stairs in (r["id"] for r in self.of_type("stairs") if r["floor"] == f):
                halls = [h for h in halls if h in self.reachable(stairs, NO_PASSAGE)]
            for hall in halls:
                reached |= self.reachable(hall, NO_PASSAGE)
        for r in self.rooms.values():
            if r["id"] in reached:
                continue
            around = [d["to"] if d["from"] == r["id"] else d["from"] for d in self.links(r["id"])]
            if r.get("private") and any(b in reached and self.rooms[b]["type"] in BEDS for b in around):
                continue
            bad.append(f"{r['label']} can't be reached")
        self.record("connectivity", "Every room is reachable without crossing a bedroom, bathroom or garage", bad)

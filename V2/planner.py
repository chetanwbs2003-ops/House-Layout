"""House layout engine.

Every floor uses one central corridor with rooms stacked on each side, so each room can
have its own corridor door and no route has to pass through a bedroom. The engine tries
comfortable room sizes first and moves toward the minimum sizes only when space is tight.
If the program does not fit, it stops and explains why.
"""
import math
import time
from collections import Counter
from dataclasses import replace
from functools import lru_cache
from itertools import combinations_with_replacement, product

import geometry as g
from config import (CORRIDOR_ALLOWANCE, DRIVEWAY, MIN_EXTERIOR_DOOR, MIN_INTERIOR_DOOR,
                    MIN_OPENING, ROOMS, WALKWAY)

BEDS = ("bedroom", "master")
SEARCH_SECONDS, ADVICE_SECONDS, FORCED_SECONDS = 8, 5, 12   # time limits
LEVELS = (1.0, 0.7, 0.4, 0.2, 0.0)       # 1 = preferred sizes, 0 = minimum sizes
INNER_DOOR, OUTER_DOOR, VEHICLE_DOOR = 2.5, 3.0, 9.0
BACK_DOOR_STRIP = 4.0                    # corridor length exposed for the backyard door


def size_of(kind, level, shrink=1.0):
    _, low, high = ROOMS[kind]
    return tuple((a + (b - a) * level) * shrink for a, b in zip(low, high))


@lru_cache(maxsize=None)
def depth_in(kind, width, level, shrink):
    """Depth a room needs in a column of the given width, or None if it can't fit."""
    short, long = size_of(kind, level, shrink)
    if width >= long - 1e-9:
        return short
    return long if width >= short - 1e-9 else None


def min_area(counts):
    return sum(ROOMS[t][1][0] * ROOMS[t][1][1] * n for t, n in counts.items())


# ---------------------------------------------------------------- grouping rooms

def make_units(cfg):
    """Rooms grouped into units that must stay next to each other, public spaces first."""
    public, sleeping = [], []
    pairs = min(cfg.kitchen, cfg.dining)
    public += [("kitchen", "dining")] * pairs
    public += [("kitchen",)] * (cfg.kitchen - pairs) + [("dining",)] * (cfg.dining - pairs)
    public += [("living",)] * (cfg.living - 1) + [("laundry",)] * cfg.laundry
    if cfg.floors == 1:
        public += [("stairs",)] * cfg.stairs
    beds = ["master"] * cfg.master + ["bedroom"] * cfg.bedroom
    sleeping += [("bath",)] * cfg.bath
    for i, bed in enumerate(beds):
        sleeping.append((bed, "private_bath") if i < cfg.private_bath else (bed,))
    return public, sleeping


def rank(unit):
    if unit[0] in BEDS:
        return 2
    return 1 if unit == ("bath",) else 0


def kind_of(room):
    return "bath" if room == "private_bath" else room


def stack(units, garage_end):
    """Order one column. garage_end is 'start', 'end' or None: no bedroom may touch it."""
    ordered = sorted(units, key=rank)
    if garage_end == "end":
        ordered.reverse()
    rooms = [list(u) for u in ordered]
    if garage_end and rooms:
        index = 0 if garage_end == "start" else -1
        if rooms[index][index] in BEDS:
            if len(rooms[index]) == 1:
                return None
            rooms[index].reverse()
    return [r for unit in rooms for r in unit]


def splits(units, bins):
    """All distinct ways to share units between columns. Identical units are interchangeable."""
    counts = list(Counter(units).items())
    options = [[c for c in product(range(n + 1), repeat=bins) if sum(c) == n] for _, n in counts]
    for choice in product(*options):
        yield [[u for (u, _), c in zip(counts, choice) for _ in range(c[b])] for b in range(bins)]


def column_length(rooms, width, level, shrink, wall):
    depths = [depth_in(kind_of(r), width, level, shrink) for r in rooms]
    if None in depths:
        return None, None
    return depths, sum(depths) + wall * max(0, len(depths) - 1)


def stretch(depths, slack):
    """Use up small gaps at the end of a column by deepening its rooms."""
    if not depths or slack <= 0 or slack > 0.35 * sum(depths):
        return depths
    factor = 1 + slack / sum(depths)
    return [d * factor for d in depths]


# ---------------------------------------------------------------- drawing one house

class House:
    """Rooms, corridors and doors in house coordinates: living room front at y = 0."""

    def __init__(self, wall):
        self.wall, self.rooms, self.doors, self.footprint = wall, [], [], []
        self.counter = Counter()

    def add(self, kind, rect, floor=1, private=False):
        self.counter[kind] += 1
        label = "Corridor" if kind == "corridor" else ROOMS[kind][0]
        if private:
            label = "Private Bathroom"
        room = {"id": f"{kind}-{self.counter[kind]}", "type": kind, "label": label,
                "rect": rect, "floor": floor}
        if private:
            room["private"] = True
        self.rooms.append(room)
        self.footprint.append((floor, g.expand(rect, self.wall)))
        return room

    def door(self, kind, a, b, width, near=None):
        """Put a door on the wall shared by two rooms, or on the given outer side of one."""
        ra, half = a["rect"], self.wall / 2
        if isinstance(b, str):
            other = {"front": (ra[0], -math.inf, ra[2], ra[1] - self.wall),
                     "rear": (ra[0], ra[3] + self.wall, ra[2], math.inf),
                     "left": (-math.inf, ra[1], ra[0] - self.wall, ra[3]),
                     "right": (ra[2] + self.wall, ra[1], math.inf, ra[3])}[b]
            to = "outside"
        else:
            other, to = b["rect"], b["id"]
        x0, x1 = max(ra[0], other[0]), min(ra[2], other[2])
        y0, y1 = max(ra[1], other[1]), min(ra[3], other[3])
        if x1 - x0 > y1 - y0:                                    # horizontal wall
            lo, hi = x0, x1
            across = ra[3] + half if other[1] >= ra[3] - 1e-6 else ra[1] - half
        else:
            lo, hi = y0, y1
            across = ra[2] + half if other[0] >= ra[2] - 1e-6 else ra[0] - half
        if hi - lo < width - 1e-9:
            return False
        mid = (lo + hi) / 2 if near is None else min(max(near, lo + width / 2 + 0.5), hi - width / 2 - 0.5)
        if hi - lo < width + 1:
            mid = (lo + hi) / 2
        s, e = mid - width / 2, mid + width / 2
        horizontal = x1 - x0 > y1 - y0
        self.doors.append({"id": f"door-{len(self.doors) + 1}", "kind": kind, "from": a["id"],
                           "to": to, "floor": a["floor"], "width": width,
                           "a": (s, across) if horizontal else (across, s),
                           "b": (e, across) if horizontal else (across, e)})
        return True

    def fill_column(self, names, depths, x0, x1, y, floor):
        out = []
        for name, depth in zip(names, depths):
            out.append(self.add(kind_of(name), (x0, y, x1, y + depth), floor, name == "private_bath"))
            y += depth + self.wall
        return out

    def connect_column(self, rooms, corridor, open_kitchen):
        for i, room in enumerate(rooms):
            near = [rooms[j] for j in (i - 1, i + 1) if 0 <= j < len(rooms)]
            if room.get("private"):
                bed = next(r for r in near if r["type"] in BEDS and not r.get("bath"))
                bed["bath"] = True
                if not self.door("door", bed, room, INNER_DOOR):
                    return False
                continue
            if room["type"] == "kitchen" and open_kitchen:
                table = next((r for r in near if r["type"] == "dining"), None)
                if table:
                    span = room["rect"][2] - room["rect"][0]
                    if span < MIN_OPENING:
                        return False
                    if not self.door("opening", room, table, min(8.0, span)):
                        return False
                    continue
            if not self.door("door", room, corridor, INNER_DOOR):
                return False
        return True


def build_house(cfg, wl, wr, left, right, uppers, level, shrink):
    """Turn a room assignment into geometry. x = 0 is the corridor's left face."""
    t, c = cfg.wall, cfg.corridor
    h = House(t)
    garage_front = cfg.garage and not cfg.garage_side
    garage_rear = cfg.garage and cfg.garage_side
    gw, gd = size_of("garage", level, shrink)
    x_right = c + t + wr if wr else c
    x_left = 0 if garage_front or not wl else -t - wl

    living_depth = depth_in("living", x_right - x_left, level, shrink)
    if living_depth is None:
        return None
    base = living_depth + t                         # where the corridor starts
    left_start = max(base, gd + t) if garage_front else base

    dl, ll = column_length(left, wl, level, shrink, t) if left else ([], 0)
    dr, lr = column_length(right, wr, level, shrink, t) if right else ([], 0)
    if dl is None or dr is None:
        return None
    strip = BACK_DOOR_STRIP + t if garage_rear and cfg.backyard_width else 0
    top = max(left_start + ll if left else 0, base + lr + strip if right else base + strip,
              base + cfg.corridor)
    if left:
        dl = stretch(dl, top - left_start - ll)
    if right:
        dr = stretch(dr, top - strip - base - lr)

    living = h.add("living", (x_left, 0, x_right, living_depth))
    hall = h.add("corridor", (0, base, c, top))
    left_rooms = h.fill_column(left, dl, -t - wl, -t, left_start, 1)
    right_rooms = h.fill_column(right, dr, c + t, c + t + wr, base, 1)
    ok = h.door("door", living, hall, INNER_DOOR)
    ok = ok and h.connect_column(left_rooms, hall, cfg.open_kitchen)
    ok = ok and h.connect_column(right_rooms, hall, cfg.open_kitchen)

    if garage_front:
        garage = h.add("garage", (-t - gw, 0, -t, gd))
        ok = ok and h.door("garage_house", garage, hall, OUTER_DOOR if gd - base >= OUTER_DOOR else MIN_EXTERIOR_DOOR)
        ok = ok and h.door("garage_vehicle", garage, "front", min(VEHICLE_DOOR, gw))
    if garage_rear:
        garage = h.add("garage", (c - gd, top + t, c, top + t + gw))
        ok = ok and h.door("garage_house", garage, hall, OUTER_DOOR if c >= OUTER_DOOR else MIN_EXTERIOR_DOOR)
        ok = ok and h.door("garage_vehicle", garage, "left", min(VEHICLE_DOOR, gw))
    if cfg.backyard_width:
        if garage_rear:
            ok = ok and h.door("back", hall, "right", OUTER_DOOR, near=top)
        else:
            ok = ok and h.door("back", hall, "rear", OUTER_DOOR if c >= OUTER_DOOR else MIN_EXTERIOR_DOOR)
    if not ok:
        return None
    h.entry_span = (living["rect"][0], living["rect"][2])

    for floor, (below, above, across) in enumerate(uppers, start=2):
        rooms_l = below + (["stairs"] if cfg.stairs else []) + above
        d_all, _ = column_length(rooms_l, wl, level, shrink, t) if rooms_l else ([], 0)
        d_r, len_r = column_length(across, wr, level, shrink, t) if across else ([], 0)
        if d_all is None or d_r is None:
            return None
        start = 0.0
        if cfg.stairs:                              # keep the staircase in line with the ground floor
            d_all[len(below)] = dl[0]
            start = left_start - sum(d_all[:len(below)]) - t * len(below)
            if start < -1e-9:
                return None
        end_l = start + sum(d_all) + t * max(0, len(d_all) - 1)
        end = max(end_l, len_r, c)
        upper = h.add("corridor", (0, start if not across else 0.0, c, end), floor)
        rl = h.fill_column(rooms_l, d_all, -t - wl, -t, start, floor)
        rr = h.fill_column(across, d_r, c + t, c + t + wr, 0.0, floor)
        if not (h.connect_column(rl, upper, cfg.open_kitchen) and
                h.connect_column(rr, upper, cfg.open_kitchen)):
            return None
    return h


def candidates(cfg, level, shrink, max_width, max_depth, deadline):
    """Possible houses for one comfort level, best first."""
    public, sleeping = make_units(cfg)
    units = public + sorted(sleeping, key=rank)
    t, c = cfg.wall, cfg.corridor
    wide = (11, 12, 13, 14) if level >= 0.7 else (5, 7, 8, 9, 10, 11, 12, 13)
    widths = [0] + sorted({w * shrink for w in wide})
    garage_end = None
    if cfg.garage:
        garage_end = "end" if cfg.garage_side else "start"

    n = len(units)
    ground_sizes = [n] if cfg.floors == 1 else sorted(range(n + 1), key=lambda m: abs(m - len(public)))
    found = []
    for m in ground_sizes[:5]:
        ground, rest = units[:m], units[m:]
        shares = [rest[i::cfg.floors - 1] for i in range(cfg.floors - 1)] if cfg.floors > 1 else []
        for wl, wr in product(widths, widths):
            if time.monotonic() > deadline:
                break
            total = c + (wl + t if wl else 0) + (wr + t if wr else 0) + 2 * t
            if total > max_width + 1e-6 or not (wl or wr):
                continue
            if cfg.stairs and cfg.floors > 1 and not wl:
                continue
            best_uppers = [best_upper(s, cfg, wl, wr, level, shrink) for s in shares]
            if None in best_uppers:
                continue
            for left, right in splits(ground, 2):
                if (left and not wl) or (right and not wr):
                    continue
                if cfg.floors == 1 and ((wl and not left) or (wr and not right)):
                    continue
                l_rooms = stack(left, garage_end)
                r_rooms = stack(right, None)
                if l_rooms is None:
                    continue
                if cfg.stairs and cfg.floors > 1:
                    l_rooms = ["stairs"] + l_rooms
                house = build_house(cfg, wl, wr, l_rooms, r_rooms, best_uppers, level, shrink)
                if house is None:
                    continue
                rects = [r for _, r in house.footprint]
                x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
                x1, y1 = max(r[2] for r in rects), max(r[3] for r in rects)
                if x1 - x0 > max_width + 1e-6 or y1 - y0 > max_depth + 1e-6:
                    continue
                ground_top = max(r[3] for f, r in house.footprint if f == 1)
                overhang = max(0, y1 - ground_top)
                score = (x1 - x0) * (y1 - y0) + 4 * max(0, (y1 - y0) - 1.8 * (x1 - x0)) ** 2 + 200 * overhang
                found.append((score, len(found), house))
    found.sort(key=lambda f: f[:2])
    return [f[2] for f in found[:40]]


def best_upper(units, cfg, wl, wr, level, shrink):
    """Shortest arrangement of one upper floor: (left front, left rear, right)."""
    best = None
    bins = 3 if cfg.stairs else 2
    for parts in splits(units, bins):
        below, above, across = parts if bins == 3 else ([], parts[0], parts[1])
        if ((below or above) and not wl) or (across and not wr):
            continue
        cols = [stack(p, None) for p in (below, above, across)]
        lb = column_length(cols[0], wl, level, shrink, cfg.wall)[1] if cols[0] else 0
        la = column_length(cols[1], wl, level, shrink, cfg.wall)[1] if cols[1] else 0
        lr = column_length(cols[2], wr, level, shrink, cfg.wall)[1] if cols[2] else 0
        if None in (lb, la, lr):
            continue
        front = size_of("garage", level, shrink)[1] if cfg.garage and not cfg.garage_side \
            else size_of("living", level, shrink)[0]
        if lb > front:
            continue
        length = max(la + (front + 11 if cfg.stairs else 0), lr)
        if best is None or length < best[0]:
            best = (length, tuple(cols))
    return best[1] if best else None


# ---------------------------------------------------------------- placing it on the plot

def steps(lo, hi, step=1):
    if hi < lo - 1e-6:
        return []
    hi = max(lo, hi)
    return sorted({round(lo + i * step, 6) for i in range(int((hi - lo) / step) + 1)} | {round(hi, 6), round((lo + hi) / 2, 6)})


def positions(house, zone, cfg):
    """Offsets that keep the whole footprint inside the buildable zone."""
    rects = [r for _, r in house.footprint]
    pts = [p for r in rects for p in g.corners(r)]
    x0, y0, x1, y1 = g.bounds(pts)
    bx0, by0, bx1, by1 = g.bounds(zone)
    step = 1 if g.is_convex(zone) else 3
    xs, ys = steps(bx0 - x0, bx1 - x1, step), steps(by0 - y0, by1 - y1, step)
    if not xs or not ys:
        return []
    if cfg.front_garden_depth:
        need = cfg.front_garden_depth + cfg.wall
        ys = [y for y in ys + [need] if by0 - y0 - 1e-6 <= y <= by1 - y1 + 1e-6 and y >= need - 1e-9]
    if cfg.garage and cfg.garage_side:
        target_y = by1 - y1                                    # garage along the rear
    elif cfg.garage:
        target_y = 20 + cfg.wall                               # room to park on the driveway
    else:
        target_y = cfg.front_garden_depth + cfg.wall
    target_x = (xs[0] + xs[-1]) / 2
    spots = sorted(product(xs, ys), key=lambda d: 3 * abs(d[1] - target_y) + abs(d[0] - target_x))
    if g.is_convex(zone):
        limits = []
        for a, b in g.edges(zone):
            limits.append((a, b, min(g.line_distance(p, a, b) for p in pts)))
        def fits(d):
            for a, b, low in limits:
                length = math.dist(a, b)
                move = (-(b[1] - a[1]) * d[0] + (b[0] - a[0]) * d[1]) / length
                if low + move < -1e-6:
                    return False
            return True
    else:
        def fits(d):
            return all(g.contains(zone, g.corners(g.shift(r, *d))) for r in rects)
    out = []
    for d in spots:
        if fits(d):
            out.append(d)
            if len(out) >= 30:
                break
    return out


def grow(rect, plot, blocked):
    """Enlarge a garden one foot at a time while it stays clear."""
    def free(r):
        return g.contains(plot, g.corners(r)) and not any(g.rects_overlap(r, b) for b in blocked)
    if not free(rect):
        return None
    rect, moving = list(rect), [True] * 4
    for amount in (1.0, 0.25):
        moving = [True] * 4
        while any(moving):
            for i, sign in enumerate((-1, -1, 1, 1)):
                if moving[i]:
                    trial = rect[:]
                    trial[i] += sign * amount
                    if free(trial):
                        rect = trial
                    else:
                        moving[i] = False
    return tuple(rect)


def place_site(house, offset, plot, frame, side, cfg):
    """Walkway, driveway and outdoor spaces. Returns None if any of them can't fit."""
    dx, dy = offset
    solid = [g.shift(r, dx, dy) for _, r in house.footprint]
    ground = [g.shift(r, dx, dy) for f, r in house.footprint if f == 1]
    rooms = {r["id"]: g.shift(r["rect"], dx, dy) for r in house.rooms}
    face = dy - cfg.wall
    paved, site = [], {}

    vehicle = next((d for d in house.doors if d["kind"] == "garage_vehicle"), None)
    if vehicle:
        gx0, gy0, gx1, gy1 = g.expand(rooms["garage-1"], cfg.wall)
        if cfg.garage_side:
            mid, (a, b) = (gy0 + gy1) / 2, side
            y0, y1 = mid - DRIVEWAY / 2, mid + DRIVEWAY / 2
            if abs(b[1] - a[1]) < 1e-6 or not min(a[1], b[1]) - 1e-6 <= y0 <= y1 <= max(a[1], b[1]) + 1e-6:
                return None
            at = lambda y: a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            drive = [(at(y0), y0), (gx0, y0), (gx0, y1), (at(y1), y1)]
            box = (min(at(y0), at(y1)), y0, gx0, y1)
            if at(y0) > gx0 or at(y1) > gx0:
                return None
        else:
            mid = (gx0 + gx1) / 2
            box = (mid - DRIVEWAY / 2, 0, mid + DRIVEWAY / 2, face)
            drive = g.corners(box)
            if box[0] < -1e-6 or box[2] > frame.length + 1e-6:
                return None
        if (g.area(drive) > 1e-6 and not g.contains(plot, drive)) or any(g.rects_overlap(box, r) for r in solid):
            return None
        site["driveway"] = drive
        paved.append(box)

    lo, hi = house.entry_span
    lo, hi = lo + dx + OUTER_DOOR / 2 + 0.5, hi + dx - OUTER_DOOR / 2 - 0.5
    lo, hi = max(lo, WALKWAY / 2), min(hi, frame.length - WALKWAY / 2)
    if lo > hi:
        return None
    options = [(lo + hi) / 2, lo, hi]
    fd, fw = cfg.front_garden_depth, cfg.front_garden_width
    best = None
    for x in options:
        walk = (x - WALKWAY / 2, 0, x + WALKWAY / 2, face)
        if face > 1e-6 and not g.contains(plot, g.corners(walk)):
            continue
        if any(g.rects_overlap(walk, r) for r in paved + solid):
            continue
        garden = None
        if fd:
            seeds = [(walk[2], 0, walk[2] + fw, fd), (walk[0] - fw, 0, walk[0], fd)]
            # keep the garden in front of the house, not down its sides
            limit = [(-1e6, face, 1e6, 1e6)]
            grown = [r for r in (grow(s, plot, paved + solid + [walk] + limit) for s in seeds) if r]
            if not grown:
                continue
            garden = max(grown, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        size = (garden[2] - garden[0]) * (garden[3] - garden[1]) if garden else 0
        if best is None or size > best[0]:
            best = (size, x, walk, garden)
    if best is None:
        return None
    _, x, walk, garden = best
    living = next(r for r in house.rooms if r["type"] == "living")
    entrance = {"id": "door-main", "kind": "main_entrance", "from": living["id"], "to": "outside",
                "floor": 1, "width": OUTER_DOOR, "a": (x - OUTER_DOOR / 2, dy - cfg.wall / 2),
                "b": (x + OUTER_DOOR / 2, dy - cfg.wall / 2)}
    site["walkway"] = g.corners(walk)
    paved.append(walk)
    taken = paved + solid
    if garden:
        site["front_garden"] = g.corners(garden)
        taken = taken + [garden]

    if cfg.backyard_width:
        hall = rooms["corridor-1"]
        w, d = cfg.backyard_width, cfg.backyard_depth
        # rear wall of the house beside the corridor, not counting the garage
        beside = [rooms[r["id"]][3] + cfg.wall for r in house.rooms
                  if r["floor"] == 1 and r["type"] != "garage" and rooms[r["id"]][2] > hall[2] + 1e-6]
        back = max(beside) if beside else hall[1]
        yard = None
        for sw, sd in ((w, d), (d, w)):
            if cfg.garage_side and cfg.garage:
                seed = (hall[2] + cfg.wall, back, hall[2] + cfg.wall + sw, back + sd)
                if back + sd < hall[3]:
                    seed = (seed[0], back, seed[2], hall[3])
            else:
                mid = (hall[0] + hall[2]) / 2
                y = hall[3] + cfg.wall
                seed = (mid - sw / 2, y, mid + sw / 2, y + sd)
            floor_line = [(-1e6, -1e6, 1e6, seed[1])]
            yard = grow(seed, plot, taken + floor_line)
            if yard:
                break
        if not yard:
            return None
        site["backyard"] = g.corners(yard)
        taken = taken + [yard]

    for kind, count, w, d in (("courtyard", cfg.courtyard, 8, 8), ("parking", cfg.parking, 9, 18)):
        spots = []
        for _ in range(count):
            spot = free_spot(plot, taken, w, d, frame.length if kind == "parking" else None)
            if spot is None:
                return None
            taken = taken + [spot]
            spots.append(g.corners(spot))
        if spots:
            site[kind] = spots
    return site, entrance


def free_spot(plot, taken, w, d, street=None):
    """First clear rectangle on the plot. Parking must touch the front street."""
    x0, y0, x1, y1 = g.bounds(plot)
    for sw, sd in ((w, d), (d, w)):
        for y in ([0.0] if street else steps(y0, y1 - sd)[::-1]):
            for x in steps(0 if street else x0, (street or x1) - sw):
                r = (x, y, x + sw, y + sd)
                if not any(g.rects_overlap(r, t) for t in taken) and g.contains(plot, g.corners(r)):
                    return r
    return None


# ---------------------------------------------------------------- search

def buildable(plot, setback):
    return g.inset(plot, [setback] * len(plot))


def search(plot, cfg, levels=LEVELS, shrink=1.0, variant=0, deadline=None):
    """Find a layout, or None. `variant` skips that many results, for the Regenerate button."""
    zone_world = buildable(plot, cfg.setback)
    if not zone_world:
        return None
    if shrink == 1.0 and min_area(cfg.requested()) > g.area(zone_world) * cfg.floors + 1e-6:
        return None
    start = time.monotonic()
    final = deadline or start + SEARCH_SECONDS
    results = []
    for i, level in enumerate(levels):
        # every size level gets its share, so minimum sizes are always tried
        deadline = start + (final - start) * (i + 1) / len(levels)
        for mirror in ([None] if cfg.garage and cfg.garage_side else [False, True]):
            if mirror is None:                      # put the side street on the left
                probe = g.Frame(plot, cfg.front_edge, False)
                a, b = (probe.to_local(p) for p in g.edges(plot)[cfg.side_edge])
                mirror = -(a[1] - b[1]) > 0          # side runs upward: street is on the right
            frame = g.Frame(plot, cfg.front_edge, mirror)
            local, zone = frame.poly_to_local(plot), frame.poly_to_local(zone_world)
            side = None
            if cfg.side_edge >= 0:
                side = [frame.to_local(p) for p in g.edges(plot)[cfg.side_edge]]
            x0, y0, x1, y1 = g.bounds(zone)
            for house in candidates(cfg, level, shrink, x1 - x0, y1 - y0, deadline):
                if time.monotonic() > deadline:
                    break
                for offset in positions(house, zone, cfg):
                    placed = place_site(house, offset, local, frame, side, cfg)
                    if placed:
                        results.append((house, offset, placed, frame))
                        if len(results) > variant:
                            return export(plot, zone_world, cfg, *results[-1])
                        break
        if results and variant:
            return export(plot, zone_world, cfg, *results[variant % len(results)])
    return export(plot, zone_world, cfg, *results[variant % len(results)]) if results else None


def export(plot, zone, cfg, house, offset, placed, frame):
    """Convert the chosen house to plot coordinates."""
    site, entrance = placed
    rounded = lambda poly: [[round(x, 4), round(y, 4)] for x, y in poly]
    world = lambda poly: rounded(frame.poly_to_world(poly))
    floors = []
    names = Counter(r["label"] for r in house.rooms if r["type"] != "corridor")
    seen = Counter()
    for f in range(1, cfg.floors + 1):
        spaces = {"rooms": [], "corridors": []}
        for r in (r for r in house.rooms if r["floor"] == f):
            x0, y0, x1, y1 = g.shift(r["rect"], *offset)
            label = r["label"]
            if names[label] > 1:
                seen[label] += 1
                label = f"{label} {seen[label]}"
            item = {"id": r["id"], "type": r["type"], "label": label,
                    "polygon": world(g.corners((x0, y0, x1, y1))),
                    "width": round(x1 - x0, 4), "depth": round(y1 - y0, 4),
                    "area": round((x1 - x0) * (y1 - y0), 2)}
            if r.get("private"):
                item["private"] = True
            spaces["corridors" if r["type"] == "corridor" else "rooms"].append(item)
        doors = []
        for d in house.doors:
            if d["floor"] == f:
                a, b = ((p[0] + offset[0], p[1] + offset[1]) for p in (d["a"], d["b"]))
                doors.append({**d, "a": a, "b": b})
        if f == 1:
            doors.insert(0, entrance)
        for d in doors:
            d["a"], d["b"] = rounded([frame.to_world(d["a"]), frame.to_world(d["b"])])
            d["width"] = round(d["width"], 4)
        outline = g.union_outline([g.shift(r, *offset) for ff, r in house.footprint if ff == f])
        floors.append({"floor": f, "footprint": [world(p) for p in outline], **spaces, "doors": doors})
    out_site = {k: [world(p) for p in v] if k in ("courtyard", "parking") else world(v)
                for k, v in site.items()}
    return {"units": "ft", "plot": rounded(plot), "plot_area": round(g.area(plot), 2),
            "buildable": {"polygon": rounded(zone), "area": round(g.area(zone), 2)},
            "floors": floors, "site": out_site}


# ---------------------------------------------------------------- public entry point

def normalize(points, cfg):
    """Check the plot and make it counter-clockwise, keeping the chosen street sides."""
    plot = [(float(x), float(y)) for x, y in points]
    if len(plot) < 3 or not all(math.isfinite(v) for p in plot for v in p):
        raise ValueError("The plot needs at least three valid corner points.")
    if any(math.dist(a, b) < 1e-6 for a, b in g.edges(plot)):
        raise ValueError("Two plot corners are in the same place.")
    if not g.is_simple(plot) or g.area(plot) < 1:
        raise ValueError("The plot boundary crosses itself or has no area.")
    if g.signed_area(plot) < 0:
        n = len(plot)
        plot = plot[::-1]
        flip = lambda i: (n - 2 - i) % n if i >= 0 else -1
        cfg = replace(cfg, front_edge=flip(cfg.front_edge), side_edge=flip(cfg.side_edge))
    return plot, cfg


def generate(points, cfg, force=False, variant=0):
    """Create a layout, or stop and explain. force=True means the user accepted non-compliance."""
    plot, cfg = normalize(points, cfg)
    layout = search(plot, cfg, variant=variant)
    if layout:
        return {"status": "ok", "layout": layout, "notices": notices(cfg)}, plot, cfg
    if not force:
        return {"status": "infeasible", "report": explain(plot, cfg)}, plot, cfg
    layout, missing = forced(plot, cfg)
    if layout is None:
        return {"status": "impossible", "report": {
            "message": "No layout could be found here, even with smaller or fewer rooms."}}, plot, cfg
    return {"status": "non_compliant", "layout": layout,
            "deviations": deviations(cfg, layout, missing), "notices": notices(cfg)}, plot, cfg


def notices(cfg):
    out = []
    if cfg.floors > 1 and not cfg.stairs:
        out.append("No staircase was requested, so the floors are not connected.")
    return out


# ---------------------------------------------------------------- when it does not fit

def explain(plot, cfg):
    zone = buildable(plot, cfg.setback)
    per_floor = g.area(zone) if zone else 0.0
    available = per_floor * cfg.floors
    counts = cfg.requested()
    required = min_area(counts)
    x0, y0, x1, y1 = g.bounds(zone) if zone else (0, 0, 0, 0)
    w, d = x1 - x0, y1 - y0
    rectangular = zone and abs(w * d - per_floor) < 0.01
    footprint = f"{w:g} x {d:g} ft" if rectangular else "an irregular shape"
    proven = required > available + 1e-6
    spaces = [{"type": t, "label": ROOMS[t][0], "count": n,
               "minimum": "{:g} x {:g} ft".format(*ROOMS[t][1]),
               "area": ROOMS[t][1][0] * ROOMS[t][1][1] * n} for t, n in counts.items()]
    lines = []
    if proven:
        message = "The requested program does not fit on this plot. No layout was generated."
        lines.append(f"The rooms need at least {required:g} sq ft, but only {available:g} sq ft is "
                     f"available, so the program is {required - available:g} sq ft over.")
        lines.append("Corridors need additional area on top of this total.")
    else:
        message = "No compliant layout was found, so no layout was generated."
        lines.append(f"The rooms need at least {required:g} sq ft and {available:g} sq ft is available, "
                     "so the area may be enough. The generator could not arrange the rooms with "
                     "corridors, doors, walls and outdoor spaces. This is not proof that no layout exists.")
    if cfg.garage and per_floor:
        lines.append(f"The garage alone uses 240 of the {per_floor:g} sq ft on the ground floor.")
    return {"message": message, "proven": proven, "footprint": footprint,
            "per_floor": round(per_floor, 2), "floors": cfg.floors, "available": round(available, 2),
            "required": required, "space_count": sum(counts.values()), "spaces": spaces,
            "constraints": lines, "recommendations": recommend(plot, cfg, available),
            "question": "Do you still want to continue? The layout would not comply with the "
                        "requirements: some rooms may be smaller than the minimum or left out."}


def recommend(plot, cfg, available):
    """Suggested changes. Each one is calculated, and tried in the generator."""
    deadline = time.monotonic() + ADVICE_SECONDS

    def assess(text, new_cfg, new_plot=None):
        area_now = available if new_plot is None else g.area(buildable(new_plot, cfg.setback)) * cfg.floors
        need = min_area(new_cfg.requested()) * (1 + CORRIDOR_ALLOWANCE)
        fits_area = need <= area_now + 1e-6
        found = fits_area and search(new_plot or plot, new_cfg, levels=(0.0,), deadline=deadline) is not None
        numbers = f"{need:.0f} sq ft needed with 10% for corridors, {area_now:.0f} sq ft available"
        if found:
            note = f"Solves it: the generator found a layout ({numbers})."
        elif fits_area:
            note = f"Enough area ({numbers}), but the generator did not find an arrangement."
        else:
            note = f"Not enough on its own ({numbers})."
        return {"text": text, "note": note, "fits_area": fits_area, "confirmed": bool(found)}

    out = []
    if cfg.garage:
        out.append(assess("Remove the garage.", replace(cfg, garage=0, garage_side=False)))
    if not any(r["confirmed"] for r in out):
        smaller = fewest_removals(plot, cfg, available, deadline - ADVICE_SECONDS / 2)
        if smaller:
            out.append(assess(*smaller))
    x0, y0, x1, y1 = g.bounds(plot)
    for i in range(1, 21):
        if time.monotonic() > deadline:
            break
        k = 1 + i / 10
        bigger = [(x * k, y * k) for x, y in plot]
        if min_area(cfg.requested()) * (1 + CORRIDOR_ALLOWANCE) > g.area(buildable(bigger, cfg.setback) or [(0, 0)] * 3) * cfg.floors:
            continue
        result = assess(f"Increase the plot to about {(x1 - x0) * k:.0f} x {(y1 - y0) * k:.0f} ft "
                        "and keep every room.", cfg, bigger)
        if result["confirmed"]:
            out.append(result)
            break
    return out


def fewest_removals(plot, cfg, available, deadline):
    """Smallest set of spaces to remove so that a compliant layout exists."""
    names = {"garage": "garage", "laundry": "laundry room", "bath": "bathroom",
             "bedroom": "bedroom", "dining": "dining room"}
    for count in range(1, 7):
        for drop in combinations_with_replacement(names, count):
            if time.monotonic() > deadline:
                return None
            tally = Counter(drop)
            left = {k: getattr(cfg, k) - n for k, n in tally.items()}
            if any(n < (1 if k in ("bath", "bedroom") else 0) for k, n in left.items()):
                continue
            trial = replace(cfg, **left)
            if not trial.garage:
                trial = replace(trial, garage_side=False)
            if trial.private_bath > trial.bedroom + trial.master or \
                    (trial.open_kitchen and not trial.dining):
                continue
            if min_area(trial.requested()) * (1 + CORRIDOR_ALLOWANCE) > available:
                continue
            if search(plot, trial, levels=(0.0,), deadline=deadline):
                words = [f"{n} {names[k]}s" if n > 1 else f"1 {names[k]}" if getattr(cfg, k) > 1
                         else f"the {names[k]}" for k, n in tally.items()]
                text = " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)
                return f"Remove {text}.", trial
    return None


def forced(plot, cfg):
    """Best non-compliant layout: drop as few spaces as possible, then shrink as little as possible."""
    simple = replace(cfg, courtyard=0, parking=0, front_garden_depth=0, front_garden_width=0,
                     backyard_width=0, backyard_depth=0)
    order = ["garage", "laundry", "bath", "bedroom", "dining", "private_bath", "master", "kitchen", "stairs"]
    zone = buildable(plot, cfg.setback)
    if not zone:
        return None, []
    space = g.area(zone) * cfg.floors
    deadline = time.monotonic() + FORCED_SECONDS
    for count in range(0, 9):
        for drop in combinations_with_replacement(order, count):
            tally = Counter(drop)
            if any(getattr(simple, k) < n for k, n in tally.items()):
                continue
            trial = replace(simple, **{k: getattr(simple, k) - n for k, n in tally.items()})
            if trial.private_bath > trial.bedroom + trial.master or \
                    (trial.open_kitchen and not (trial.kitchen and trial.dining)):
                continue
            if not trial.garage:
                trial = replace(trial, garage_side=False)
            for shrink in (1.0, 0.9, 0.8, 0.7):
                if min_area(trial.requested()) * shrink ** 2 > space:
                    continue
                layout = search(plot, trial, levels=(0.0,), shrink=shrink, deadline=deadline)
                if layout:
                    return layout, tally
                if time.monotonic() > deadline:
                    return None, []
    return None, []


def deviations(cfg, layout, missing):
    """Every undersized or omitted space, with required and actual sizes."""
    out = []
    for floor in layout["floors"]:
        for r in floor["rooms"]:
            low = ROOMS[r["type"]][1]
            size = sorted((r["width"], r["depth"]))
            if size[0] < low[0] - 0.01 or size[1] < low[1] - 0.01:
                out.append({"space": r["label"], "problem": "undersized",
                            "required": f"{low[0]:g} x {low[1]:g} ft",
                            "actual": f"{size[0]:.1f} x {size[1]:.1f} ft"})
    built = Counter(r["type"] for f in layout["floors"] for r in f["rooms"])
    for kind, count in cfg.requested().items():
        for _ in range(count - built[kind]):
            low = ROOMS[kind][1]
            out.append({"space": ROOMS[kind][0], "problem": "omitted",
                        "required": f"{low[0]:g} x {low[1]:g} ft", "actual": "none"})
    outdoor = [("Front garden", cfg.front_garden_depth, cfg.front_garden_width, "front_garden"),
               ("Backyard", cfg.backyard_width, cfg.backyard_depth, "backyard"),
               ("Courtyard", 8 * bool(cfg.courtyard), 8, "courtyard"),
               ("Parking space", 9 * bool(cfg.parking), 18, "parking")]
    for label, a, b, key in outdoor:
        if a and key not in layout["site"]:
            out.append({"space": label, "problem": "omitted", "required": f"{a:g} x {b:g} ft", "actual": "none"})
    return out

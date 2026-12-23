"""Divides a buildable shape into rooms.

A plan is a small recipe, not coordinates. It says which way the corridor runs and which
rooms stand where along it:

    start | A band | corridor | B band | end

`realize` turns a recipe into geometry by cutting the whole shape into pieces sized by each
room's target area. Because it only ever cuts, the rooms always cover the shape exactly, for
any plot. `Search` tries many recipes, scores them like a designer would (sizes, proportions,
daylight, privacy, kitchen next to dining) and improves the best ones.

A floor can also have a "bar": a corridor across the house in front of the end rooms, which
makes the corridor T-shaped.

A column is {"r": [rooms from the corridor outward], "n": [small rooms notched into a corner
of the first room], "s": which side the notch is on}.
"""
import math
import random
import time

import geometry as g
from config import BEDS, COMFORT, GARAGE_LIMITS, GARAGES

PUBLIC = ("living", "family", "dining", "kitchen")
PASSAGE = ("corridor",) + PUBLIC + ("courtyard",)
DOOR = 2.5
ELASTIC = {"public": 1.15, "private": 1.0, "flex": 1.0, "service": 0.45, "attached": 0.55,
           "garage": 0.35, "outdoor": 1.1, "core": 0.0}
ASPECT = {"service": 1.9, "attached": 2.0, "core": 9}
YARD = "yard"
BANDS = ("start", "A0", "A", "B", "end")


class Layout:
    """Geometry of one realized plan, in local coordinates (front street along y = 0)."""

    def __init__(self):
        self.cells = []          # [room id, floor, region]
        self.problems = []       # reasons the plan is not allowed
        self.cost = 0.0
        self.doors = []
        self.voids = []          # uncovered regions on upper floors

    def fail(self, reason, amount=1.0):
        self.problems.append(reason)
        self.cost += 200 + 100 * min(amount, 20)


class Engine:
    def __init__(self, cfg, zone, shrink=1.0):
        self.cfg, self.zone, self.shrink = cfg, g.simplify(zone), shrink
        self.rooms = {r.id: r for r in cfg.all_rooms()}
        self.garage = cfg.garage()
        self.rear_garage = bool(self.garage and cfg.garage_side)
        self.has_yard = self.rear_garage and cfg.backyard_width > 0
        self.bounds = g.region_bounds(self.zone)
        self.zone_area = g.region_area(self.zone)
        w, h = self.bounds[2] - self.bounds[0], self.bounds[3] - self.bounds[1]
        self.width, self.height = w, h
        self.inner = ([], [])                   # coordinates of inward corners of the shape
        if not isinstance(self.zone, tuple):
            z = self.zone
            for i, p in enumerate(z):
                if g.cross(z[i - 1], p, z[(i + 1) % len(z)]) < -1e-6:
                    self.inner[0].append(p[0])
                    self.inner[1].append(p[1])
        self.side_dir = None                    # set by the planner for corner plots
        self._targets = {}
        self.kinds = {rid: r.type for rid, r in self.rooms.items()}
        self.kinds[YARD] = YARD
        for f in range(1, cfg.floors + 1):
            self.kinds[f"hall-{f}"] = "corridor"

    # ------------------------------------------------------------ sizes

    def type(self, rid):
        return rid if rid in ("corridor", YARD) else self.rooms[rid].type

    def low(self, rid):
        if rid == YARD:
            a, b = sorted((self.cfg.backyard_width, self.cfg.backyard_depth))
            return max(4.0, a - self.cfg.setback_rear), b
        a, b = self.rooms[rid].kind.low
        return a * self.shrink, b * self.shrink

    def targets(self, ids):
        """Share the floor area between rooms. Living spaces stretch most, bathrooms least."""
        key = frozenset(ids)
        if key in self._targets:
            return self._targets[key]
        area = max(50.0, self.zone_area - self.cfg.corridor * 0.55 * max(self.width, self.height)) * 0.92
        info = []
        for rid in ids:
            if rid == YARD:
                base = self.cfg.backyard_width * self.cfg.backyard_depth
                info.append((rid, base * 1.5, base * 0.5, base * 6, 1.1, 1.0))
                continue
            room, kind = self.rooms[rid], self.rooms[rid].kind
            a, b = self.low(rid)
            boost = room.weight / kind.pref
            grows = 1.0 if kind.group in ("public", "private", "flex", "outdoor") else 0.0
            info.append((rid, room.weight, a * b, max(kind.high * max(1, boost), a * b), ELASTIC[kind.group], grows))

        def share(k):
            return {rid: min(high, max(low, w * k ** e)) for rid, w, low, high, e, _ in info}

        lo, hi = 0.05, 30.0
        for _ in range(30):
            mid = math.sqrt(lo * hi)
            if sum(share(mid).values()) < area:
                lo = mid
            else:
                hi = mid
        out = share(hi)
        spare = area - sum(out.values())
        total = sum(w for _, w, _, _, _, grows in info if grows)
        if spare > 1 and total:
            for rid, w, _, _, _, grows in info:
                if grows:
                    out[rid] += spare * w / total
        self._targets[key] = out
        return out

    def need(self, rid, axis, other):
        """Smallest net length along an axis when the room is `other` long the other way."""
        a, b = self.low(rid)
        if self.type(rid) in GARAGES:
            return b if axis == self.drive_axis() else a
        return a if other >= b - 1e-6 else b

    def drive_axis(self):
        """The way the car drives in: 1 = from the front street, 0 = from the side street."""
        return 0 if self.cfg.garage_side else 1

    def most(self, rooms, axis):
        """Longest sensible net length of a column of rooms along an axis. Only garages have one."""
        for r in rooms:
            if self.type(r) in GARAGES:
                wide, long = GARAGE_LIMITS[self.type(r)]
                return long if axis == self.drive_axis() else wide
        return 1e9

    # ------------------------------------------------------------ cutting

    @staticmethod
    def position(region, axis, area):
        """Where to cut so the low part has this area."""
        box = g.region_bounds(region)
        lo, hi = box[axis], box[axis + 2]
        if isinstance(region, tuple):
            across = max(1e-6, region[3 - axis] - region[1 - axis])
            return min(hi, lo + area / across)
        x0, x1, f0, f1 = lo, hi, -area, g.region_area(region) - area
        if f1 <= 0:
            return hi
        x = lo
        for _ in range(9):
            x = (x0 * f1 - x1 * f0) / (f1 - f0) if f1 - f0 > 1e-9 else (x0 + x1) / 2
            x = min(max(x, x0 + (x1 - x0) * 0.02), x1 - (x1 - x0) * 0.02)
            f = g.region_area(g.cut(region, axis, x)[0]) - area
            if abs(f) < 0.5:
                break
            if f < 0:
                x0, f0 = x, f
            else:
                x1, f1 = x, f
        return x

    def align(self, pos, axis, lo, hi, offset=0.0):
        """Move a cut to a nearby inward corner of the plot, which keeps rooms rectangular."""
        for c in self.inner[axis]:
            if abs(c - offset - pos) < 0.16 * (hi - lo) and lo + 3 < c - offset < hi - 3:
                return c - offset
        return pos

    @staticmethod
    def snap(pos, origin):
        return round(origin + round((pos - origin) * 12) / 12, 6)

    def divide(self, region, axis, items):
        """Cut a region into consecutive pieces. items = [(area weight, minimum, maximum length)]."""
        out = []
        for i, (weight, least, most) in enumerate(items[:-1]):
            box = g.region_bounds(region)
            lo, hi = box[axis], box[axis + 2]
            rest = items[i + 1:]
            total = weight + sum(r[0] for r in rest)
            pos = self.position(region, axis, g.region_area(region) * weight / total) if total else lo
            tail = sum(r[1] for r in rest)
            pos = self.align(pos, axis, lo, hi)
            pos = min(max(pos, hi - sum(r[2] for r in rest)), lo + most)
            pos = max(lo + least, min(pos, hi - tail))
            corner = pos in self.inner[axis]
            if hi - lo < least + tail:                          # too tight: share the shortage
                pos = lo + (hi - lo) * least / max(1e-6, least + tail)
                corner = False
            if not corner:
                pos = self.snap(pos, lo)
            piece, region = g.cut(region, axis, pos)
            out.append(piece)
        out.append(region)
        return out

    def split(self, region, axis, from_high, area, least, most=None):
        """Take one piece off an end. Returns (piece, rest)."""
        box = g.region_bounds(region)
        lo, hi = box[axis], box[axis + 2]
        whole = g.region_area(region)
        pos = self.position(region, axis, whole - area if from_high else area)
        length = min(max(hi - pos if from_high else pos - lo, least), most or 1e9, hi - lo)
        pos = self.snap(hi - length if from_high else lo + length, lo)
        if most is None:
            better = self.align(pos, axis, lo, hi)
            if (hi - better if from_high else better - lo) >= least:
                pos = better
        low, high = g.cut(region, axis, pos)
        return (high, low) if from_high else (low, high)

    # ------------------------------------------------------------ plan -> geometry

    def realize(self, plan):
        lay = Layout()
        core = {}
        for index, floor in enumerate(plan["floors"], start=1):
            self.floor_geometry(lay, plan, floor, index, core)
        self.judge(lay)
        return lay

    def floor_geometry(self, lay, plan, floor, index, core):
        cfg, t = self.cfg, self.cfg.wall
        u = 1 if plan["axis"] == "V" else 0             # corridor direction
        v = 1 - u
        flip = plan["flip"]
        cols = {k: floor[k] for k in ("start", "end", "A0", "A", "B")}
        ids = [r for band in cols.values() for c in band for r in c["r"] + c["n"]]
        T = self.targets(ids + ([f"stairs-{index}"] if f"stairs-{index}" in self.rooms else []))
        W = {k: sum(T[r] for c in band for r in c["r"] + c["n"]) for k, band in cols.items()}
        total = sum(W.values()) or 1
        zone, box = self.zone, self.bounds
        usable = self.zone_area - cfg.corridor * 0.55 * (box[u + 2] - box[u])

        for name, at_start in (("start", True), ("end", False)):
            band = cols[name]
            if not band:
                continue
            width = (box[v + 2] - box[v]) / len(band)
            least = max(sum(self.need(r, u, width) + t for r in c["r"]) for c in band) + t / 2
            from_high = flip if at_start else not flip
            alone = [c for c in band if len(c["r"]) == 1 and self.type(c["r"][0]) in GARAGES]
            most = min((self.most(c["r"], u) + 1.5 * t for c in alone), default=1e9)
            piece, zone = self.split(zone, u, from_high, min(usable * W[name] / total, most * (box[v + 2] - box[v])), least)
            depth = g.region_bounds(piece)
            depth = depth[u + 2] - depth[u] - 1.5 * t
            items = [(sum(T[r] for r in c["r"]), self.along(c, v, depth, T) + self.ends(i, band),
                      self.most(c["r"], v) + self.ends(i, band)) for i, c in enumerate(band)]
            for col, part in zip(band, self.divide(piece, v, items)):
                # the corridor is on the inner side of the piece
                self.stack(lay, index, col, part, u, inner_high=not from_high, T=T)

        bar = None
        if floor.get("bar") and cols["end"]:
            wide = max(cfg.corridor + t, 3 + 2 * t)
            bar, zone = self.split(zone, u, not flip, 0, wide, wide)
        middle = g.region_bounds(zone)
        length = middle[u + 2] - middle[u]
        lo, hi = middle[v], middle[v + 2]
        if index == 1:
            wa, wb = W["A"], W["B"]
            edge = not (cols["A"] and cols["B"])
            gross = max(cfg.corridor + (1.5 if edge else 1.0) * t, 3 + 2 * t)
            core["hall"] = gross
            if not cols["A"]:
                pos = lo
            elif not cols["B"]:
                pos = hi - gross
            else:
                free = max(1.0, g.region_area(zone) - gross * length)
                pos = self.position(zone, v, free * wa / (wa + wb))
                least = [max(sum(self.low(r)[0] for r in c["r"]) + len(c["r"]) * t for c in cols[k]) + t / 2
                         for k in ("A", "B")]
                if "stairs-1" in self.rooms:
                    least[0] = max(least[0], self.low("stairs-1")[0] + 1.5 * t)
                pos = max(lo + least[0], min(pos, hi - gross - least[1]))
                for shift in (0.0, gross):
                    better = self.align(pos, v, lo, hi, shift)
                    if better != pos and lo + least[0] <= better <= hi - gross - least[1]:
                        pos = better
                        break
            core["at"] = max(lo, pos) if pos in self.inner[v] or pos + gross in self.inner[v] else self.snap(max(lo, pos), lo)
            core["from"] = middle[u + 2] if flip else middle[u]
        at = core["at"]
        below, rest = g.cut(zone, v, at)
        hall, above = g.cut(rest, v, at + core["hall"])
        if g.region_area(hall) < 6:
            return lay.fail("no room for a corridor", 5)
        halls = [hall] + ([bar] if bar else [])

        has_stairs = f"stairs-{index}" in self.rooms
        before = None
        if index > 1 and not flip and core["from"] > middle[u] + 0.1:
            before, below = g.cut(below, u, core["from"])
        elif index > 1 and flip and core["from"] < middle[u + 2] - 0.1:
            below, before = g.cut(below, u, core["from"])
        if before is not None:
            if not has_stairs:                                   # nothing to line up with
                below, before = g.simplify(g.merge([below, before])[0]), None
                cols["A"] = cols["A0"] + cols["A"]
            else:
                self.band(lay, index, cols["A0"], before, u, flip, True, T, None)
        elif cols["A0"]:
            cols["A"] = cols["A0"] + cols["A"]
        self.band(lay, index, cols["A"], below, u, flip, True, T, core if has_stairs else None, halls)
        self.band(lay, index, cols["B"], above, u, flip, False, T, None)
        loops = g.merge(halls) if len(halls) > 1 else [hall]
        if len(loops) != 1:
            lay.fail("the corridor is in two parts", 3)
        lay.cells.append([f"hall-{index}", index, g.simplify(loops[0])])

    def ends(self, i, items):
        """Wall allowance: pieces at either end also carry the thicker outside wall."""
        t = self.cfg.wall
        return t * (1 + 0.5 * (i == 0) + 0.5 * (i == len(items) - 1))

    def along(self, col, axis, depth, T):
        """Minimum net length of a column along the corridor."""
        total = sum(T[r] for r in col["r"])
        best = 0
        for r in col["r"]:
            share = depth * T[r] / total if len(col["r"]) > 1 else depth
            best = max(best, self.need(r, axis, share))
        if col["n"]:
            best = max(best, sum(self.low(r)[0] + self.cfg.wall for r in col["n"]) + DOOR + 1)
        return best

    def band(self, lay, index, band, region, u, flip, inner_high, T, core, halls=None):
        """Rooms along one side of the corridor. `core` adds the staircase at the start."""
        t, v = self.cfg.wall, 1 - u
        box = g.region_bounds(region) if g.region_area(region) > 1 else None
        if box is None:
            if band or core:
                lay.fail("a room has no space beside the corridor", 5)
            return
        depth = box[v + 2] - box[v]
        stair_size = None
        if core is not None:
            sid = f"stairs-{index}"
            a, b = self.low(sid)
            if "stairs" not in core:
                notch = depth - (a + t) >= 5 + 1.5 * t
                core["stairs"] = (b + 1.5 * t, a + t, True) if notch else \
                    ((a if depth - 1.5 * t >= b else b) + 1.5 * t, depth, False)
            along, deep, notch = core["stairs"]
            if not notch or not band:
                piece, region = self.split(region, u, flip, 0, along, along)
                lay.cells.append([sid, index, piece])
                if notch:
                    lay.fail("nothing fits beside the staircase", 3)
            else:
                stair_size = (sid, along, deep)
        if not band:
            if halls is not None and 0 < g.region_area(region) < 70:
                halls.append(region)                         # a small leftover becomes a landing
            elif g.region_area(region) > 0.5:
                lay.voids.append((index, region))
            return
        items = []
        for i, col in enumerate(band):
            least = self.along(col, u, depth - 1.5 * t, T) + self.ends(i, band)
            weight = sum(T[r] for r in col["r"] + col["n"])
            if i == 0 and stair_size:
                least = max(least, stair_size[1] + DOOR + 1 + t)
                weight += stair_size[1] * stair_size[2]
            items.append((weight, least, self.most(col["r"], u) + self.ends(i, band)))
        if flip:
            band, items = band[::-1], items[::-1]
        for col, part in zip(band, self.divide(region, u, items)):
            stairs = stair_size if stair_size and col is (band[-1] if flip else band[0]) else None
            self.stack(lay, index, col, part, v, inner_high, T, stairs, flip)

    def stack(self, lay, index, col, region, axis, inner_high, T, stairs=None, flip=False):
        """Fill one column from the corridor outward, with optional corner notches."""
        t, u = self.cfg.wall, 1 - axis
        if g.region_area(region) < 1:
            return lay.fail("a room has no space", 5)
        if col["n"] or stairs:
            if len(col["r"]) > 1:
                return lay.fail("two rooms compete for one corner", 3)
            return self.notch(lay, index, col, region, axis, inner_high, T, stairs, flip)
        box = g.region_bounds(region)
        width = box[u + 2] - box[u] - 1.25 * t
        order = col["r"][::-1] if inner_high else col["r"]
        outer = 0 if inner_high else len(order) - 1
        items = [(T[r], self.need(r, axis, width) + (1.5 if i == outer else 1) * t,
                  self.most([r], axis) + (1.5 if i == outer else 1) * t if len(order) > 1 else 1e9)
                 for i, r in enumerate(order)]
        for rid, piece in zip(order, self.divide(region, axis, items)):
            lay.cells.append([rid, index, piece])

    def notch(self, lay, index, col, region, axis, inner_high, T, stairs, flip):
        """Cut small rooms out of the corridor corner of a bigger room."""
        t, u = self.cfg.wall, 1 - axis
        main, rest = col["r"][0], region
        jobs = []
        if stairs:
            jobs.append((stairs[0], stairs[1], stairs[2], flip))
        if col["n"]:
            box = g.region_bounds(region)
            smalls = col["n"]
            area = sum(T[r] for r in smalls)
            tall = max(self.low(r)[1] for r in smalls) + t
            deep = max(tall, math.sqrt(area / len(smalls) * 1.25))
            deep = min(deep, max(tall, box[axis + 2] - box[axis] - self.low(main)[0] - 1.5 * t))
            long = max(sum(self.low(r)[0] + 1.25 * t for r in smalls), area / deep)
            long = min(long, box[u + 2] - box[u] - DOOR - 1 - t - (stairs[1] if stairs else 0))
            jobs.append((None, long, deep, not flip if stairs else bool(col["s"]) != flip))
        parts = []
        for rid, long, deep, high_side in jobs:
            box = g.region_bounds(rest)
            pos = self.snap(box[u + 2] - long if high_side else box[u] + long, box[u])
            low, high = g.cut(rest, u, pos)
            slab, rest = (high, low) if high_side else (low, high)
            box = g.region_bounds(slab)
            pos = self.snap(box[axis + 2] - deep if inner_high else box[axis] + deep, box[axis])
            low, high = g.cut(slab, axis, pos)
            corner, behind = (high, low) if inner_high else (low, high)
            parts.append(behind)
            if rid:
                lay.cells.append([rid, index, corner])
            else:
                smalls = col["n"]
                items = [(T[r], self.low(r)[0] + 1.1 * t, 1e9) for r in smalls]
                for r, piece in zip(smalls, self.divide(corner, u, items)):
                    lay.cells.append([r, index, piece])
        left = [p for p in parts + [rest] if g.region_area(p) > 0.5]
        loops = g.union_outline(left) if all(isinstance(p, tuple) for p in left) else g.merge(left)
        if len(loops) != 1:
            return lay.fail("a room would be split in two", 4)
        lay.cells.append([main, index, g.simplify(loops[0])])

    # ------------------------------------------------------------ judging

    def judge(self, lay):
        """Score a layout. Problems are broken rules, cost is a matter of taste."""
        t, cfg = self.cfg.wall, self.cfg
        for cell in lay.cells:
            if not isinstance(cell[2], tuple):
                loops = g.merge([cell[2]])
                if len(loops) != 1:
                    lay.fail("a room would be split in two", 4)
                    lay.contacts, lay.outside = {}, {}
                    return
                cell[2] = g.simplify(loops[0])
        lay.region = {c[0]: c[2] for c in lay.cells}
        lay.floor = {c[0]: c[1] for c in lay.cells}
        self.find_contacts(lay)
        targets = {}
        for f in range(1, cfg.floors + 1):
            ids = [c[0] for c in lay.cells if c[1] == f and not c[0].startswith("hall")]
            targets.update(self.targets(ids))

        for rid, floor, region in lay.cells:
            box = g.region_bounds(region)
            outside = lay.outside[rid]
            w = box[2] - box[0] - t - t / 2 * (("left" in outside) + ("right" in outside))
            h = box[3] - box[1] - t - t / 2 * (("front" in outside) + ("rear" in outside))
            area = g.region_area(region)
            if rid.startswith("hall"):
                if min(w, h) < cfg.corridor - 0.05:
                    lay.fail("the corridor is too narrow")
                lay.cost += 45 * area / self.zone_area
                continue
            kind = None if rid == YARD else self.rooms[rid].kind
            if not isinstance(region, tuple):
                full = area / max(1e-6, (box[2] - box[0]) * (box[3] - box[1]))
                lay.cost += (8 if kind and kind.group == "private" else 3) + 110 * max(0, 0.72 - full)
                w, h = self.main_part(region, w, h, full)
            name = "The backyard" if rid == YARD else self.rooms[rid].name
            if self.type(rid) in GARAGES:
                short = max(0, self.need(rid, 0, 0) - w) + max(0, self.need(rid, 1, 0) - h)
                long, wide = (h, w) if self.drive_axis() == 1 else (w, h)
                limit = GARAGE_LIMITS[self.type(rid)]
                if wide > limit[0] + 1:
                    lay.fail("the garage is wider than it needs to be", (wide - limit[0]) / 3)
                if long < wide * (1.25 if self.type(rid) == "garage" else 0.9):
                    lay.fail("the garage is not long enough in the driving direction", 1)
                lay.cost += 8 * max(0, long - limit[1])
            else:
                a, b = self.low(rid)
                lo, hi = min(w, h), max(w, h)
                short = max(0, a - lo) + max(0, b - hi)
            if short > 0.01:
                lay.fail(f"{name} is too small", short)
            if rid == YARD:
                continue
            ratio = max(w, h) / max(0.5, min(w, h))
            if kind.group != "garage":
                limit = ASPECT.get(kind.group, 1.6)
                tight = COMFORT.get(self.type(rid), 0) * self.shrink - min(w, h)
                if tight > 0:
                    lay.cost += (9 if kind.group in ("public", "private", "flex") else 4) * tight ** 1.2
                lay.cost += (26 if kind.group in ("private", "service") else 18) * max(0, ratio - limit) ** 1.3
            off = math.log(max(1, area * 0.92) / targets[rid])
            lay.cost += (25 if kind.group == "garage" else 9) * off * off * (2.2 if off < 0 else 1)
            if kind.light and self.light(lay, rid) < 3 + t:
                lay.cost += 45 if kind.group == "private" else 22
        for _, region in lay.voids:
            lay.cost += 40 + 150 * g.region_area(region) / self.zone_area
        if len(lay.problems) > 6:                              # hopeless: skip the slower checks
            lay.cost += 1500
            return
        self.connect(lay)
        self.relations(lay)

    @staticmethod
    def main_part(region, w, h, full):
        """Usable size of an L-shaped or clipped room."""
        if g.is_convex(region):
            k = max(0.55, 2 * full - 1) ** 0.5
            return w * k, h * k
        best = (0, 0)
        box = g.region_bounds(region)
        loss_w, loss_h = box[2] - box[0] - w, box[3] - box[1] - h
        for p in region:                                       # try the cuts at each inner corner
            for axis in (0, 1):
                for part in g.cut(region, axis, p[axis]):
                    if len(part) < 3:
                        continue
                    b = g.bounds(part)
                    pw, ph = b[2] - b[0], b[3] - b[1]
                    if pw * ph and g.area(part) / (pw * ph) > 0.97 and pw * ph > best[0] * best[1]:
                        best = (pw, ph)
        return (best[0] - loss_w, best[1] - loss_h) if best[0] else (w * full, h * full)

    def light(self, lay, rid):
        total = sum(length for d in lay.outside[rid].values() for length, _, _ in d)
        for other in lay.region:
            if other == YARD or self.kind(other) in ("courtyard", "patio"):
                total += lay.contacts.get((rid, other), (0,))[0]
        return total

    def kind(self, rid):
        return self.kinds[rid]

    def find_contacts(self, lay):
        """Shared walls between rooms, and each room's walls on the outside of the house."""
        lines, lay.contacts = {}, {}
        lay.outside = {c[0]: {} for c in lay.cells}
        for rid, floor, region in lay.cells:
            for a, b in g.edges(g.as_polygon(region)):
                dx, dy = b[0] - a[0], b[1] - a[1]
                if abs(dx) < 1e-6:
                    lines.setdefault((floor, 0, round(a[0], 3)), ([], []))[dy > 0].append((min(a[1], b[1]), max(a[1], b[1]), rid))
                elif abs(dy) < 1e-6:
                    lines.setdefault((floor, 1, round(a[1], 3)), ([], []))[dx > 0].append((min(a[0], b[0]), max(a[0], b[0]), rid))
                side = self.outside_direction(a, b, dx, dy)
                if side:
                    length = math.hypot(dx, dy)
                    lay.outside[rid].setdefault(side, []).append((length, a, b))
        for (floor, axis, pos), (down, up) in lines.items():
            for a0, a1, i in down:
                for b0, b1, j in up:
                    s, e = max(a0, b0), min(a1, b1)
                    if e - s > 0.05 and i != j and e - s > lay.contacts.get((i, j), (0,))[0]:
                        lay.contacts[(i, j)] = lay.contacts[(j, i)] = (e - s, axis, pos, s, e)

    def outside_direction(self, a, b, dx, dy):
        zone = self.zone
        if isinstance(zone, tuple):
            if abs(dy) < 1e-6:
                if abs(a[1] - zone[1]) < 2e-3:
                    return "front"
                return "rear" if abs(a[1] - zone[3]) < 2e-3 else None
            if abs(a[0] - zone[0]) < 2e-3:
                return "left"
            return "right" if abs(a[0] - zone[2]) < 2e-3 else None
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if g.boundary_distance(mid, zone) > 5e-3:
            return None
        nx, ny = dy, -dx
        if abs(ny) > abs(nx):
            return "rear" if ny > 0 else "front"
        return "right" if nx > 0 else "left"

    def touch(self, lay, i, j):
        return lay.contacts.get((i, j), (0,))[0]

    def opening(self, lay, i, j):
        """Rooms that are open to each other share almost the whole wall."""
        return max(6.0, self.touch(lay, i, j) - 2 * self.cfg.wall - 0.4)

    def passage(self, lay, i, j):
        """A wide doorway without a door, or 0 if there is no room for one."""
        width = min(5.0, self.touch(lay, i, j) - self.cfg.wall - 0.1)
        return width if width >= 2.9 else 0

    def connect(self, lay):
        """Choose doors so every room is reached from the entrance without crossing private rooms."""
        t, cfg = self.cfg.wall, self.cfg
        room_door = DOOR + t + 0.25
        reached, doors = set(), lay.doors

        def link(kind, a, b, width):
            doors.append((kind, a, b, width, lay.contacts[(a, b)]))

        for f in range(1, cfg.floors + 1):
            here = [c[0] for c in lay.cells if c[1] == f and c[0] != YARD]
            hall = f"hall-{f}"
            if f == 1:
                living = next(r for r in self.rooms if self.rooms[r].type == "living")
                reached.add(living)
            else:
                reached.add(hall)
            open_types = {"open": PUBLIC, "kitchen_dining": ("kitchen", "dining")}.get(cfg.plan, ())
            waiting = [r for r in here if r not in reached]
            waiting.sort(key=lambda r: (r != hall, self.kind(r) not in PUBLIC, self.kind(r) in GARAGES))
            changed = True
            while waiting and changed:
                changed = False
                for rid in list(waiting):
                    kind, host = self.kind(rid), None
                    if rid in self.rooms and self.rooms[rid].host:
                        options = [self.rooms[rid].host]
                    elif kind in BEDS + ("bath", "stairs"):
                        options = [hall]
                    elif kind in GARAGES:
                        options = [r for r in here if self.kind(r) in ("mudroom", "laundry", "utility", "storage", "workshop")] + \
                                  [hall] + [r for r in here if self.kind(r) in ("kitchen", "family", "dining")] + \
                                  [r for r in here if self.kind(r) == "living"]
                    else:
                        options = [hall] + sorted((r for r in here if self.kind(r) in PASSAGE and r != hall),
                                                  key=lambda r: self.kind(r) == "living")
                        if kind in open_types:           # an open side makes a separate door pointless
                            options.sort(key=lambda r: not (self.kind(r) in open_types and
                                                            self.touch(lay, rid, r) >= 6 + t + 0.1))
                    for o in options:
                        if o in reached and o != rid and self.touch(lay, rid, o) >= room_door:
                            host = o
                            break
                    if host is None:
                        continue
                    both = {kind, self.kind(host)}
                    if both <= set(open_types) and self.touch(lay, rid, host) >= 6 + t + 0.1:
                        link("opening", host, rid, self.opening(lay, rid, host))
                    elif both <= set(PUBLIC) | {"corridor"} and self.passage(lay, rid, host) and \
                            not (cfg.plan == "closed" and "kitchen" in both):
                        link("passage", host, rid, self.passage(lay, rid, host))
                    else:
                        wide = 3.0 if kind in GARAGES and self.touch(lay, rid, host) >= 3.25 + t else \
                            (32 / 12 if kind in GARAGES else DOOR)
                        link("garage_house" if kind in GARAGES else "door", host, rid, wide)
                    if self.kind(host) == "living":              # keep the living room calm
                        lay.cost += 40 if kind in GARAGES else 16 if kind not in PUBLIC + ("corridor", "office") else 0
                    elif kind in ("laundry", "bath", "powder", "storage", "utility") and self.kind(host) in ("dining", "family"):
                        lay.cost += 9
                    reached.add(rid)
                    waiting.remove(rid)
                    changed = True
            for rid in waiting:
                name = "The corridor" if rid == hall else self.rooms[rid].name
                lay.fail(f"{name} has no suitable door", 1.5)
            linked = {frozenset(d[1:3]) for d in doors}
            public = [r for r in here if self.kind(r) in PUBLIC]
            for i, a in enumerate(public):                     # extra links between living spaces
                for b in public[i + 1:]:
                    length, both = self.touch(lay, a, b), {self.kind(a), self.kind(b)}
                    if frozenset((a, b)) in linked:
                        continue
                    if both <= set(open_types) and length >= 6 + t + 0.1:
                        link("opening", a, b, self.opening(lay, a, b))
                    elif both == {"kitchen", "dining"} and length >= room_door:
                        link("door", a, b, DOOR)

    def relations(self, lay):
        """Rules and preferences about what sits next to what."""
        cfg, t = self.cfg, self.cfg.wall
        ground = [c[0] for c in lay.cells if c[1] == 1]
        living = next((r for r in ground if self.kind(r) == "living"), None)
        if living is None:
            return lay.fail("the living room must be on the ground floor", 5)
        front = max((length for length, _, _ in lay.outside[living].get("front", [])), default=0)
        if front < 5 + 2 * t:
            lay.fail("the living room does not reach the front of the house", 2)
        if self.garage:
            gid = self.garage.id
            if gid not in ground:
                lay.fail("the garage must be on the ground floor", 5)
            else:
                want = self.side_dir if cfg.garage_side else "front"
                wide = 16 if self.garage.type == "garage2" else 8
                face = max((length for length, _, _ in lay.outside[gid].get(want, [])), default=0)
                if face < min(wide, self.low(gid)[0]) + 2 * t:
                    lay.fail("the garage door does not face the street", 2)
                if self.rear_garage and not lay.outside[gid].get("rear"):
                    lay.fail("the garage is not along the rear boundary", 2)
                for r in ground:
                    if self.kind(r) in BEDS and self.touch(lay, r, gid) > 0.05:
                        lay.fail(f"{self.rooms[r].name} shares a wall with the garage", 1)
        if cfg.backyard_width:
            back = self.back_door(lay)
            if back is None:
                lay.fail("nothing opens onto the backyard", 1.5)
            if self.has_yard and not lay.outside.get(YARD, {}).get("rear"):
                lay.fail("the backyard is not at the rear", 2)
        elif self.back_door(lay) is None:
            lay.cost += 6

        by_kind = {}
        for r in lay.region:
            by_kind.setdefault(self.kinds[r], []).append(r)
        kitchens, dinings = by_kind.get("kitchen", []), by_kind.get("dining", [])
        by_kind["garage"] = by_kind.get("garage", []) + by_kind.get("garage2", [])
        for k, d in zip(kitchens, dinings):
            length = self.touch(lay, k, d)
            if cfg.plan != "closed" and length < 6 + t + 0.1:
                lay.fail("the kitchen and dining room are not open to each other", 1)
            elif length < 4:
                lay.cost += 18
        if cfg.plan == "open":                               # the living room must really be open to the others
            wide = 6 + t + 0.1
            if (kitchens or dinings) and not any(self.touch(lay, living, r) >= wide for r in kitchens + dinings):
                lay.cost += 45
        for a, b, cost in (("dining", "living", 12 if cfg.plan == "open" else 5), ("kitchen", "living", 12 if cfg.plan == "open" else 4),
                           ("laundry", "kitchen", 1.5), ("mudroom", "garage", 6), ("laundry", "garage", 2), ("kitchen", "garage", 4)):
            pairs = [(x, y) for x in by_kind.get(a, ()) for y in by_kind.get(b, ())]
            if cost and pairs and not any(self.touch(lay, *p) > 3 for p in pairs):
                lay.cost += cost
        # bedrooms away from the entrance, living spaces close to it
        box = g.region_bounds(lay.region[living])
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        reach = math.hypot(self.width, self.height)
        for rid, floor, region in lay.cells:
            kind = self.kind(rid)
            if rid not in self.rooms or floor > 1:
                if floor > 1 and kind in PUBLIC + GARAGES:
                    lay.cost += 25 if not self.rooms[rid].floor else 0
                continue
            b = g.region_bounds(region)
            far = math.hypot((b[0] + b[2]) / 2 - cx, (b[1] + b[3]) / 2 - cy) / reach
            if kind in BEDS:
                lay.cost += 9 * (1 - far) * (1 - far)
                lay.cost += 5 if self.touch(lay, rid, living) > 1 else 0
                lay.cost += 6 if any(self.touch(lay, rid, k) > 1 for k in kitchens) else 0
            elif kind in ("dining", "kitchen", "family", "powder"):
                lay.cost += 26 * far * far
        # bedrooms together in one quiet part of the house, with a bathroom close by
        middle = {c[0]: centre(c[2]) for c in lay.cells}
        for f in range(1, cfg.floors + 1):
            beds = [r for r in middle if self.kinds[r] in BEDS and lay.floor[r] == f]
            baths = [r for r in middle if self.kinds[r] == "bath" and lay.floor[r] == f]
            for i, a in enumerate(beds):
                if len(beds) > 1:
                    lay.cost += 9 * min(math.dist(middle[a], middle[b]) for b in beds if b != a) / reach
                if baths:
                    lay.cost += 9 * min(math.dist(middle[a], middle[b]) for b in baths) / reach

    def back_door(self, lay):
        """(room, wall segment) for the best door to the backyard, or None."""
        t = self.cfg.wall
        asked = self.cfg.backyard_width > 0
        # the living room already has the main entrance, so it only gets a second one as a last resort
        for kinds in (("family", "dining"), ("kitchen",), ("corridor",), ("living",) if asked else ("mudroom", "laundry")):
            for rid, floor, _ in lay.cells:
                if floor != 1 or rid == YARD or self.kind(rid) not in kinds:
                    continue
                if self.has_yard:
                    c = lay.contacts.get((rid, YARD))
                    if c and c[0] >= 3.2 + t:
                        return rid, c
                else:
                    for length, a, b in lay.outside[rid].get("rear", []):
                        if length >= 3.2 + 2 * t:
                            return rid, (a, b)
        return None


# ---------------------------------------------------------------- search

def centre(region):
    x0, y0, x1, y1 = g.region_bounds(region)
    return (x0 + x1) / 2, (y0 + y1) / 2


def column(*rooms, notch=()):
    return {"r": list(rooms), "n": list(notch), "s": 0}


class Search:
    """Random starts followed by hill climbing."""

    def __init__(self, engine, seed=0):
        self.e, self.rng = engine, random.Random(seed)
        self.pool = {}
        self.count = 0

    # ----- building a random plan

    def assign_floors(self):
        """Living spaces downstairs, bedrooms upstairs, balanced by area."""
        rng, e = self.rng, self.e
        n = e.cfg.floors
        floors = [[] for _ in range(n)]
        groups = {}
        for r in e.cfg.rooms:
            groups.setdefault(r.host or r.id, []).append(r)
        load, free = [0.0] * n, []
        for rooms in groups.values():
            weight = sum(max(r.weight, r.kind.low[0] * r.kind.low[1]) for r in rooms)
            fixed = next((r.floor for r in rooms if r.floor), 0)
            main = next((r for r in rooms if not r.host), rooms[0])
            if not fixed and main.type in ("living", "garage", "garage2"):
                fixed = 1
            if fixed:
                floors[fixed - 1] += rooms
                load[fixed - 1] += weight
            else:
                rank = 0 if main.type in PUBLIC + ("powder", "mudroom", "patio", "courtyard") else \
                    1 if main.type in ("laundry", "office", "guest", "utility", "storage") else 2
                free.append((rank + rng.random() * 0.8, weight, rooms))
        total = sum(load) + sum(w for _, w, _ in free)
        free.sort(key=lambda f: f[0])
        for i, (rank, weight, rooms) in enumerate(free):
            f = 0
            while f < n - 1 and load[f] + weight * 0.5 > total / n * rng.uniform(0.95, 1.2):
                f += 1
            floors[f] += rooms
            load[f] += weight
        for f in range(1, n):                                # no floor may be empty
            if not floors[f]:
                donor = max(range(f), key=lambda i: len(floors[i]))
                movable = [r for r in floors[donor] if r.type not in ("living",) + GARAGES and not r.host and not r.floor]
                if movable:
                    move = movable[-1]
                    group = [r for r in floors[donor] if r.id == move.id or r.host == move.id]
                    floors[f] += group
                    floors[donor] = [r for r in floors[donor] if r not in group]
        return floors

    def columns(self, rooms):
        """Group rooms into columns, keeping private bathrooms and closets beside their bedroom."""
        rng = self.rng
        hosted = {}
        for r in rooms:
            if r.host:
                hosted.setdefault(r.host, []).append(r.id)
        small = [r for r in rooms if r.kind.group == "service"]
        rng.shuffle(small)
        groups, notched = [], []
        for r in rooms:
            if r.host or r.kind.group == "service":
                continue
            group, extra = [column(r.id)], hosted.get(r.id, [])
            if len(extra) >= 2:
                rng.shuffle(extra)
                group.append(column(*extra))
            elif extra:
                way = rng.random()
                if way < 0.35 and small:
                    group.append(column(small.pop().id, extra[0]))
                elif way < 0.7:
                    group.append(column(extra[0]))
                else:
                    group[0]["n"] = extra
            if rng.random() < 0.5:
                group.reverse()
            if not group[0]["n"] and len(group) == 1 and r.type not in GARAGES:
                notched.append(group[0])
            groups.append((r, group))
        garage = next((group for r, group in groups if r.type in GARAGES), None)
        behind = [r for r in small if r.type in ("mudroom", "laundry", "utility", "storage")]
        if garage and behind and rng.random() < 0.6:            # a drop zone between garage and house
            pick = next((r for r in behind if r.type == "mudroom"), behind[0])
            garage[0]["r"].insert(0, pick.id)
            small.remove(pick)
        for r in small:
            if notched and rng.random() < 0.6:
                host = rng.choice(notched)
                if len(host["n"]) < 2:
                    host["n"].append(r.id)
                    host["s"] = rng.randint(0, 1)
                    continue
            groups.append((r, [column(r.id)]))
        return groups

    def random_plan(self):
        rng, e = self.rng, self.e
        aspect = e.width / max(1, e.height)
        axis = "V" if rng.random() < 0.5 / max(0.25, aspect) else "H"
        plan = {"axis": axis, "flip": axis == "H" and rng.random() < 0.5, "floors": []}
        for index, rooms in enumerate(self.assign_floors(), start=1):
            floor = {k: [] for k in BANDS}
            floor["bar"] = rng.random() < 0.35
            groups = self.columns(rooms)

            def rank(item):
                r = item[0]
                base = 0 if r.type in PUBLIC else 2 if r.type in BEDS else 1
                return base + rng.random() * 1.3
            groups.sort(key=rank)
            sides = ["A", "B"] if index == 1 or axis == "H" else ["A0", "A", "B", "B"]
            for r, group in groups:
                where = None
                if index == 1:
                    if r.type == "living":
                        where = "start" if axis == "V" or rng.random() < 0.6 else "A"
                    elif r.type in GARAGES:
                        if e.rear_garage:
                            where = "end" if axis == "V" else "B"
                        else:
                            where = "start" if axis == "V" else "A"
                    elif r.type in PUBLIC and rng.random() < 0.35:
                        where = "start"
                if where is None and floor["bar"] and (r.type in BEDS and rng.random() < 0.55 or rng.random() < 0.15):
                    where = "end"
                if where is None and r.type in ("primary", "family") and not floor["end"] and rng.random() < 0.15:
                    where = "end"
                if where is None:
                    weights = {s: sum(e.rooms[i].weight for c in floor[s] for i in c["r"] + c["n"]) for s in sides}
                    where = min(sides, key=lambda s: weights[s] * rng.uniform(0.6, 1.5))
                if where in ("start", "end"):
                    for c in group:
                        c["r"], c["n"] = c["r"] + c["n"], []
                if where == "start" and rng.random() < 0.5:
                    floor[where] = group + floor[where]
                else:
                    floor[where] += group
            if index == 1 and e.has_yard:
                floor["end" if axis == "V" else "B"].append(column(YARD))
            plan["floors"].append(floor)
        return plan

    # ----- changing a plan

    def clusters(self, band):
        """Consecutive columns that belong together."""
        out, rooms = [], self.e.rooms
        for col in band:
            mine = {rooms[r].host or r if r in rooms else r for r in col["r"] + col["n"]}
            if out and out[-1][1] & mine:
                out[-1][0].append(col)
                out[-1][1] |= mine
            else:
                out.append([[col], set(mine)])
        return [c for c, _ in out]

    def mutate(self, plan):
        rng = self.rng
        plan = copy_plan(plan)
        for _ in range(1 if rng.random() < 0.7 else 2):
            f = rng.randrange(len(plan["floors"]))
            floor = plan["floors"][f]
            names = [k for k in BANDS if floor[k]]
            op = rng.random()
            grouped = {k: self.clusters(floor[k]) if rng.random() < 0.75 else [[c] for c in floor[k]] for k in BANDS}
            flat = [(k, i) for k in names for i in range(len(grouped[k]))]
            if not flat:
                continue
            if rng.random() < 0.05:
                floor["bar"] = not floor["bar"]
            if op < 0.30 and len(flat) > 1:                                  # swap two groups
                (a, i), (b, j) = rng.sample(flat, 2)
                grouped[a][i], grouped[b][j] = grouped[b][j], grouped[a][i]
                self.regroup(floor, grouped)
            elif op < 0.55:                                                  # move a group
                a, i = rng.choice(flat)
                group = grouped[a].pop(i)
                choices = ["start", "A", "B", "A", "B", "end"] if f == 0 else ["A0", "A", "B", "B", "end"]
                b = rng.choice(choices)
                grouped[b].insert(rng.randint(0, len(grouped[b])), group)
                self.regroup(floor, grouped)
            elif op < 0.62:                                                  # turn a group around
                a, i = rng.choice(flat)
                grouped[a][i] = grouped[a][i][::-1]
                self.regroup(floor, grouped)
            elif op < 0.80:                                                  # move a small room
                self.move_small(floor)
            elif op < 0.87:                                                  # flip details in a column
                k, _ = rng.choice(flat)
                col = rng.choice(floor[k])
                col["s"] = 1 - col["s"]
                if rng.random() < 0.6:
                    col["r"].reverse()
                    col["n"].reverse()
            elif op < 0.92:                                                  # stack or unstack rooms
                self.restack(floor)
            elif op < 0.96 and len(plan["floors"]) > 1:                      # move a group between floors
                other = plan["floors"][rng.choice([i for i in range(len(plan["floors"])) if i != f])]
                a, i = rng.choice(flat)
                group = grouped[a][i]
                ids = [r for c in group for r in c["r"] + c["n"]]
                if all(r in self.e.rooms and not self.e.rooms[r].floor and
                       self.e.rooms[r].type not in ("living",) + GARAGES for r in ids):
                    grouped[a].pop(i)
                    self.regroup(floor, grouped)
                    other[rng.choice(["A", "B"])] += group
            else:                                                            # turn the corridor
                if rng.random() < 0.5 and plan["axis"] == "H":
                    plan["flip"] = not plan["flip"]
                else:
                    plan["axis"] = "H" if plan["axis"] == "V" else "V"
                    plan["flip"] = False
        for floor in plan["floors"]:
            for k in ("start", "end"):
                for c in floor[k]:
                    if c["n"]:
                        c["r"], c["n"] = c["r"] + c["n"], []
        return plan

    @staticmethod
    def regroup(floor, grouped):
        for k in BANDS:
            floor[k] = [c for group in grouped[k] for c in group]

    def move_small(self, floor):
        rng, rooms = self.rng, self.e.rooms
        cols = [c for k in BANDS for c in floor[k]]
        small = [(c, key, r) for c in cols for key in ("r", "n") for r in c[key]
                 if r in rooms and rooms[r].kind.group in ("service", "attached") and len(c["r"] + c["n"]) > (key == "r")]
        if not small:
            return
        c, key, r = rng.choice(small)
        c[key].remove(r)
        if not c["r"]:
            c["r"], c["n"] = c["n"], []
        host = rooms[r].host
        way = rng.random()
        if way < 0.45:                                   # into the corner of another room
            hosts = [x for k in ("A0", "A", "B") for x in floor[k] if len(x["r"]) == 1 and len(x["n"]) < 2 and x["r"]
                     and x["r"][0] in rooms and rooms[x["r"][0]].kind.group in ("public", "private", "flex")
                     and (not host or x["r"][0] == host)]
            if hosts:
                x = rng.choice(hosts)
                x["n"].insert(rng.randint(0, len(x["n"])), r)
                x["s"] = rng.randint(0, 1)
                r = None
        elif way < 0.7:                                  # behind or in front of another small room
            hosts = [x for k in BANDS for x in floor[k] if len(x["r"]) == 1 and not x["n"] and
                     x["r"][0] in rooms and rooms[x["r"][0]].kind.group in ("service", "attached")]
            if hosts:
                x = rng.choice(hosts)
                x["r"].insert(rng.randint(0, 1), r)
                r = None
        if r is not None:
            spots = [(floor[k], i) for k in BANDS for i, x in enumerate(floor[k])
                     if x["r"] and (not host or host in x["r"])]
            if spots:
                band, i = rng.choice(spots)
                band.insert(i + rng.randint(0, 1), column(r))
            else:
                floor[rng.choice(["A", "B"])].append(column(r))
        for k in BANDS:
            floor[k] = [x for x in floor[k] if x["r"]]

    def restack(self, floor):
        rng = self.rng
        band = floor[rng.choice([k for k in BANDS if floor[k]])]
        i = rng.randrange(len(band))
        if len(band[i]["r"]) > 1:
            band.insert(i + rng.randint(0, 1), column(band[i]["r"].pop(rng.randrange(len(band[i]["r"])))))
        elif len(band) > 1:
            j = i + 1 if i + 1 < len(band) else i - 1
            if not band[i]["n"] and not band[j]["n"] and len(band[j]["r"]) < 3:
                band[j]["r"].insert(rng.randint(0, len(band[j]["r"])), band[i]["r"][0])
                band.pop(i)

    # ----- running

    def score(self, plan):
        self.count += 1
        try:
            lay = self.e.realize(plan)
        except (ZeroDivisionError, ValueError, IndexError):      # degenerate slivers on odd plots
            return None
        return lay

    def keep(self, plan, lay):
        key = signature(plan)
        if key not in self.pool or lay.cost < self.pool[key][0]:
            self.pool[key] = (lay.cost, plan, lay)

    def climb(self, plan, lay, until, patience=140, heat=3.0):
        best = (lay.cost, plan, lay)
        cost, stale = lay.cost, 0
        while stale < patience and time.monotonic() < until:
            trial = self.mutate(plan)
            new = self.score(trial)
            stale += 1
            if new is None:
                continue
            if not new.problems:
                self.keep(trial, new)
            if new.cost < cost or self.rng.random() < math.exp(-(new.cost - cost) / heat):
                plan, cost = trial, new.cost
                if cost < best[0] - 0.01:
                    best, stale = (cost, trial, new), 0
        return best

    def run(self, seconds, stop_early=False):
        """Best plans found, cheapest first, as (cost, plan, layout)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            starts = []
            while len(starts) < 40 and time.monotonic() < end:
                plan = self.random_plan()
                lay = self.score(plan)
                if lay:
                    starts.append((lay.cost, len(starts), plan, lay))
                    if not lay.problems:
                        self.keep(plan, lay)
            starts.sort(key=lambda s: s[:2])
            for cost, _, plan, lay in starts[:4]:
                self.climb(plan, lay, end)
                if stop_early and self.pool:
                    return self.results()
        return self.results()

    def results(self):
        return sorted(self.pool.values(), key=lambda p: p[0])


def copy_plan(plan):
    floors = []
    for floor in plan["floors"]:
        new = {k: [{"r": c["r"][:], "n": c["n"][:], "s": c["s"]} for c in floor[k]] for k in BANDS}
        new["bar"] = floor["bar"]
        floors.append(new)
    return {"axis": plan["axis"], "flip": plan["flip"], "floors": floors}


def signature(plan):
    """What makes two plans look different to a person: which big rooms go where."""
    out = [plan["axis"], plan["flip"]]
    for floor in plan["floors"]:
        out.append(bool(floor["bar"] and floor["end"]))
        for k in BANDS:
            out.append(k)
            out += [c["r"][0] for c in floor[k]]
    return tuple(out)

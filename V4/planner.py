"""Turns a plot, a room list and settings into finished house layouts.

    generate(points, cfg)      several options, or a report explaining why nothing fits
    edit(points, cfg, plan)    re-draws one option after a change to its rooms
"""
import math
import os
import signal
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import geometry as g
from config import (BEDS, CORRIDOR_ALLOWANCE, DRIVEWAY, GARAGES, ROOM_TYPES, WALKWAY, assign_hosts)
from doors import hang
from furnish import furnish_floor
from engine import BANDS, PUBLIC, YARD, Engine, Search, centre, copy_plan

SEARCH_SECONDS, FALLBACK_SECONDS, ADVICE_SECONDS, FORCED_SECONDS, REPAIR_SECONDS = 4.0, 5.0, 8.0, 12.0, 2.0
MAIN_DOOR = 3.0


# ---------------------------------------------------------------- the plot

class Site:
    """The plot in local axes, and the shape the house may fill."""

    def __init__(self, plot, cfg):
        self.plot, self.cfg = plot, cfg
        self.frame = g.Frame(plot, cfg.front_edge, False)
        self.local = [self.frame.to_local(p) for p in plot]
        self.buildable = g.inset(plot, side_setbacks(plot, cfg))
        self.zone = self.house_zone()
        self.side = None
        self.partial = False                 # True when only part of an awkward shape is used
        if cfg.side_edge >= 0:
            a, b = g.edges(self.local)[cfg.side_edge]
            self.side = "left" if b[1] < a[1] else "right"

    def house_zone(self):
        """Buildable area, less any requested gardens, less anything above the target house size."""
        if not self.buildable:
            return None
        cfg, zone = self.cfg, [self.frame.to_local(p) for p in self.buildable]
        if cfg.front_garden_depth:
            zone = g.cut(zone, 1, cfg.front_garden_depth)[1]
        side_garage = cfg.garage() is not None and cfg.garage_side
        if cfg.backyard_width and not side_garage:
            lo, hi = 0.0, max(p[1] for p in self.local)
            for _ in range(30):                          # as far back as the backyard allows
                mid = (lo + hi) / 2
                rear = g.cut(self.local, 1, mid)[1]
                if len(rear) > 2 and g.fits_rectangle(g.clean(rear), cfg.backyard_width, cfg.backyard_depth, 0):
                    lo = mid
                else:
                    hi = mid
            zone = g.cut(zone, 1, lo)[0]
        if len(zone) < 3 or g.area(zone) < 20:
            return None
        whole = g.area(zone)
        wanted = cfg.house_area or whole * cfg.house_share / 100
        if wanted < whole * 0.999:
            x0, y0, x1, y1 = g.bounds(zone)

            def smaller(f):
                w, h = (x1 - x0) * f, (y1 - y0) * f
                if side_garage:                          # stay in the corner by the side street
                    left = self.local[cfg.side_edge][0] < (x0 + x1) / 2
                    a, b, c, d = (x0, x0 + w, y1 - h, y1) if left else (x1 - w, x1, y1 - h, y1)
                else:
                    a, b, c, d = (x0 + x1 - w) / 2, (x0 + x1 + w) / 2, y0, y0 + h
                part = g.cut(g.cut(zone, 0, a)[1], 0, b)[0]
                return g.cut(g.cut(part, 1, c)[1], 1, d)[0]
            lo, hi = 0.05, 1.0
            for _ in range(30):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if g.region_area(smaller(mid)) < wanted else (lo, mid)
            zone = smaller(hi)
        loops = g.merge([zone])
        return max(loops, key=g.area) if loops else None

    def simplified(self):
        """The same site, with the house limited to the largest rectangle in its shape."""
        (cx, cy), (w, h) = label_spot(self.zone)
        other = object.__new__(Site)
        other.__dict__.update(self.__dict__)
        other.zone = g.corners((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
        other.partial = True
        return other

    def world(self, poly):
        return [[round(x, 4), round(y, 4)] for x, y in (self.frame.to_world(p) for p in poly)]


def side_setbacks(plot, cfg):
    """Front, side or rear setback for each plot side, judged from where it faces."""
    a, b = g.edges(plot)[cfg.front_edge]
    out = ((b[1] - a[1]) / math.dist(a, b), -(b[0] - a[0]) / math.dist(a, b))
    result = []
    for i, (p, q) in enumerate(g.edges(plot)):
        facing = ((q[1] - p[1]) * out[0] - (q[0] - p[0]) * out[1]) / math.dist(p, q)
        result.append(cfg.setback_front if i == cfg.front_edge else
                      cfg.setback_rear if facing < -0.7 else cfg.setback_side)
    return result


def normalize(points, cfg):
    """Check the plot and make it counter-clockwise, keeping the chosen street sides."""
    plot = [(float(x), float(y)) for x, y in points]
    if len(plot) < 3 or not all(math.isfinite(v) and abs(v) < 1e6 for p in plot for v in p):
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


# ---------------------------------------------------------------- finished drawing

def finish(site, engine, plan, lay):
    """Coordinates, doors, windows and outdoor spaces for one layout. None if something can't fit."""
    cfg, t = site.cfg, site.cfg.wall
    outlines, nets = {}, {}
    for f in range(1, cfg.floors + 1):
        shapes = [c[2] for c in lay.cells if c[1] == f and c[0] != YARD]
        outlines[f] = g.merge(shapes)
        for rid, floor, region in lay.cells:
            if floor == f and rid != YARD:
                net = net_shape(g.as_polygon(region), outlines[f], t)
                if net is None:
                    return None
                nets[rid] = net
    for rid, net in nets.items():
        if rid not in engine.rooms:
            continue
        if engine.type(rid) in GARAGES:                      # the car's direction matters
            if not g.fits_rectangle(net, engine.need(rid, 0, 0), engine.need(rid, 1, 0), turn=False):
                return None
        elif not g.fits_rectangle(net, *engine.low(rid)):
            return None

    outdoor = place_site(site, engine, lay, outlines[1])
    if outdoor is None:
        return None
    entrance, vehicle, back, spaces = outdoor
    doors = {f: [] for f in outlines}
    fixed = lambda d, into, style: {**{k: d[k] for k in ("kind", "from", "to")}, "width": math.dist(d["a"], d["b"]),
                                    "spots": [(d["a"], d["b"])], "into": into, "style": style}
    doors[1].append(fixed(entrance, [entrance["from"]], "hinged"))
    if vehicle:
        doors[1].append(fixed(vehicle, [], "vehicle"))
    if back:
        doors[1].append(fixed(back, [], "sliding"))
    for kind, a, b, width, (length, axis, pos, s, e) in lay.doors:
        spots = []
        for mid in door_spots(kind, s, e, width, t):
            ends = [(pos, mid - width / 2), (pos, mid + width / 2)] if axis == 0 else \
                [(mid - width / 2, pos), (mid + width / 2, pos)]
            if all(against(nets[r], ends, t) for r in (a, b)):
                spots.append(tuple(ends))
        if not spots:
            return None
        hinged = kind in ("door", "garage_house")
        into = [] if not hinged else [a, b] if kind == "garage_house" and not a.startswith("hall") else [b]
        doors[lay.floor[a]].append({"kind": kind, "from": a, "to": b, "width": width, "spots": spots,
                                    "into": into, "style": "opening"})
    for f in outlines:
        if not hang(doors[f], nets, t):
            return None

    floors = []
    n = 0
    for f in outlines:
        rooms, corridors, boxes = [], [], {}
        for rid, floor, region in lay.cells:
            if floor != f or rid == YARD:
                continue
            x0, y0, x1, y1 = g.bounds(nets[rid])
            spot, size = label_spot(nets[rid])
            boxes[rid] = (spot[0] - size[0] / 2, spot[1] - size[1] / 2, spot[0] + size[0] / 2, spot[1] + size[1] / 2)
            item = {"id": rid, "polygon": site.world(nets[rid]), "width": round(size[0], 2),
                    "depth": round(size[1], 2), "label_at": site.world([spot])[0], "regular": len(nets[rid]) == 4 and
                    abs((x1 - x0) * (y1 - y0) - g.area(nets[rid])) < 0.1, "area": round(g.area(nets[rid]), 1)}
            if rid.startswith("hall"):
                corridors.append({**item, "type": "corridor", "label": "Corridor"})
            else:
                room = engine.rooms[rid]
                rooms.append({**item, "type": room.type, "label": room.name,
                              **({"host": room.host} if room.host else {})})
        glass = windows(lay, f, engine, doors[f], site)
        pieces_in = furnish_floor({r["id"]: r["type"] for r in rooms}, nets, boxes, doors[f], glass, t, engine.drive_axis())
        for r in rooms:
            r["furniture"] = [{**p, "at": site.world([p["at"]])[0]} for p in pieces_in[r["id"]]]
        for d in doors[f]:
            n += 1
            d["id"] = f"door-{n}"
            d["width"] = round(math.dist(d["a"], d["b"]), 4)
            d["a"], d["b"] = site.world([d["a"], d["b"]])
            if "swing" in d:
                d["swing"] = {k: v if k == "room" else site.world([v])[0] for k, v in d["swing"].items()}
        floors.append({"floor": f, "footprint": [site.world(p) for p in outlines[f]], "rooms": rooms,
                       "corridors": corridors, "doors": doors[f],
                       "windows": [site.world(w) for w in glass]})
    out = {k: site.world(v) for k, v in spaces.items() if not isinstance(v[0], list)}
    out.update({k: [site.world(p) for p in v] for k, v in spaces.items() if isinstance(v[0], list)})
    house = sum(g.area(p) for p in outlines[1])
    indoor = sum(r["area"] for f in floors for r in f["rooms"])
    zone_all = g.area(site.buildable)
    return {"units": "ft", "plot": [list(p) for p in site.plot], "plot_area": round(g.area(site.plot), 1),
            "buildable": {"polygon": [[round(x, 4), round(y, 4)] for x, y in site.buildable],
                          "area": round(zone_all, 1)},
            "angle": round(math.degrees(math.atan2(site.frame.u[1], site.frame.u[0])), 4),
            "floors": floors, "site": out, "plan": plan, "partial": site.partial, "cost": round(lay.cost, 1),
            "stats": {"ground": round(house, 1), "coverage": round(100 * house / zone_all, 1),
                      "total": round(sum(g.area(p) for f in outlines for p in outlines[f]), 1),
                      "rooms": round(indoor, 1)}}


def label_spot(poly):
    """Middle and size of the largest upright rectangle found inside a room."""
    x0, y0, x1, y1 = g.bounds(poly)
    if abs((x1 - x0) * (y1 - y0) - g.area(poly)) < 0.1:
        return ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0, y1 - y0)
    xs = sorted({round(p[0], 4) for p in poly} | {x0 + (x1 - x0) * i / 8 for i in range(9)})
    ys = sorted({round(p[1], 4) for p in poly} | {y0 + (y1 - y0) * i / 8 for i in range(9)})
    best = (0, ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0, y1 - y0))
    for i, a in enumerate(xs):
        for c in xs[i + 1:]:
            for j, b in enumerate(ys):
                for d in ys[j + 1:]:
                    size = (c - a) * (d - b)
                    if size > best[0] and g.contains(poly, g.corners((a, b, c, d)), 0.01):
                        best = (size, ((a + c) / 2, (b + d) / 2), (c - a, d - b))
    return best[1], best[2]


def net_shape(cell, outline, t):
    """Room shape between wall faces: half a wall inside, a full wall on the outside."""
    if t == 0:
        return cell
    insets = []
    for a, b in g.edges(cell):
        outer = False
        for loop in outline:
            for c, d in g.edges(loop):
                if abs(g.line_distance(a, c, d)) < 5e-3 and abs(g.line_distance(b, c, d)) < 5e-3:
                    length = math.dist(c, d)
                    s = sorted(((p[0] - c[0]) * (d[0] - c[0]) + (p[1] - c[1]) * (d[1] - c[1])) / length for p in (a, b))
                    if min(s[1], length) - max(s[0], 0) > 0.02:
                        outer = True
        insets.append(t if outer else t / 2)
    try:
        return g.inset(cell, insets) or None
    except ValueError:
        return None


def against(net, ends, t):
    """A door stands fully along one wall of a room."""
    return any(all(g.segment_distance(p, *wall) <= t + 0.005 for p in ends) for wall in g.edges(net))


def door_spots(kind, s, e, width, t):
    """Positions to try along a shared wall: near its corners for doors, centred for wide openings."""
    lo, hi = s + t / 2 + width / 2 + 0.25, e - t / 2 - width / 2 - 0.25
    middle = (s + e) / 2
    if kind in ("opening", "passage") or hi <= lo:
        return [middle, lo, hi] if hi > lo else [middle]
    return [lo, hi, *(lo + (hi - lo) * k / 6 for k in range(1, 6)), middle]


def windows(lay, floor, engine, doors, site):
    """Windows centred on outside walls of rooms that want daylight."""
    out, t = [], site.cfg.wall
    taken = [(d["a"], d["b"]) for d in doors if d["to"] == "outside"]
    for rid, f, _ in lay.cells:
        if f != floor or rid == YARD or rid.startswith("hall") or engine.type(rid) in GARAGES:
            continue
        light = engine.rooms[rid].kind.light
        if engine.rooms[rid].kind.group == "outdoor" or not (light or engine.type(rid) in ("bath", "ensuite", "laundry")):
            continue
        for walls in lay.outside[rid].values():
            for length, a, b in walls:
                size = min(6.0, length - 2 * t - 2) if light else 2.0
                if size < 1.9 or length < size + 2 * t + 1:
                    continue
                ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
                blocked = []
                for p, q in taken:
                    if max(g.segment_distance(p, a, b), g.segment_distance(q, a, b)) < t + 0.1:
                        s = sorted(((v[0] - a[0]) * ux + (v[1] - a[1]) * uy) for v in (p, q))
                        blocked.append((s[0] - 0.7, s[1] + 0.7))
                for mid in (length / 2, length * 0.27, length * 0.73):
                    lo, hi = mid - size / 2, mid + size / 2
                    if lo > t + 0.3 and hi < length - t - 0.3 and not any(lo < e and hi > s for s, e in blocked):
                        nx, ny = -uy * t / 2, ux * t / 2
                        out.append([(a[0] + ux * k + nx, a[1] + uy * k + ny) for k in (lo, hi)])
                        break
    return out


def place_site(site, engine, lay, outline):
    """Main entrance, garage door, backyard door, paths and gardens. None if they can't fit."""
    cfg, t, plot = site.cfg, site.cfg.wall, site.local
    spaces = {}
    house_tris = [tri for p in outline for tri in g.triangulate(p)]

    def clear(poly):
        return all(g.overlap_area(poly, tri) < 0.02 for tri in house_tris)

    vehicle = drive_box = None
    if engine.garage:
        gid = engine.garage.id
        want = site.side if cfg.garage_side else "front"
        length, a, b = max(lay.outside[gid][want], key=lambda w: w[0])
        width = min(16.0 if engine.garage.type == "garage2" else 9.0, length - 2 * t - 0.2)
        if width < 8:
            return None
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        nx, ny = uy, -ux                                        # outward from the house
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        at = lambda k, out: (mid[0] + ux * k + nx * out, mid[1] + uy * k + ny * out)
        vehicle = {"kind": "garage_vehicle", "from": gid, "to": "outside",
                   "a": at(-width / 2, -t / 2), "b": at(width / 2, -t / 2)}
        half = max(DRIVEWAY, width + 1) / 2
        half = min(half, length / 2) if length / 2 >= DRIVEWAY / 2 else DRIVEWAY / 2
        edge = g.edges(plot)[cfg.side_edge if cfg.garage_side else cfg.front_edge]
        ends = []
        for k in (-half, half):
            p = at(k, 0)
            ends.append((p, g.intersect_lines(p, at(k, 1), *edge)))
        drive = [ends[0][0], ends[0][1], ends[1][1], ends[1][0]]
        drive = drive if g.signed_area(drive) > 0 else drive[::-1]
        if g.area(drive) > 0.5:
            if not g.contains(plot, drive, 0.01) or not clear(drive):
                return None
        spaces["driveway"] = drive
        drive_box = g.bounds(drive)

    living = next(r for r in engine.rooms if engine.type(r) == "living")
    length, a, b = max(lay.outside[living]["front"], key=lambda w: w[0])
    face = min(a[1], b[1])
    lo, hi = min(a[0], b[0]) + t + MAIN_DOOR / 2 + 0.4, max(a[0], b[0]) - t - MAIN_DOOR / 2 - 0.4
    lo, hi = max(lo, WALKWAY / 2), min(hi, site.frame.length - WALKWAY / 2)
    if lo > hi:
        return None
    best = None
    spots = [(lo + hi) / 2, lo, hi]
    front = g.cut(plot, 1, face)[0] if face > 0.3 else []
    for x in spots:
        walk = (x - WALKWAY / 2, 0, x + WALKWAY / 2, face)
        if face > 0.01 and (not g.contains(plot, g.corners(walk), 0.01) or not clear(g.corners(walk))):
            continue
        if drive_box and not cfg.garage_side and min(walk[2], drive_box[2]) - max(walk[0], drive_box[0]) > 0.01:
            continue
        paved = [walk] + ([drive_box] if drive_box and drive_box[1] < face else [])
        lawns = pieces(front, paved)
        biggest = max((g.area(p) for p in lawns), default=0)
        fits = not cfg.front_garden_depth or any(
            g.fits_rectangle(p, 1, 1) and garden_fits(p, cfg) and touches_walk(p, walk) for p in lawns)
        # without a garden request, a central door looks best
        value = (fits, biggest if cfg.front_garden_depth else -spots.index(x))
        if best is None or value > best[0]:
            best = (value, x, walk, lawns)
    if best is None or not best[0][0]:
        return None
    _, x, walk, lawns = best
    entrance = {"kind": "main_entrance", "from": living, "to": "outside",
                "a": (x - MAIN_DOOR / 2, face + t / 2), "b": (x + MAIN_DOOR / 2, face + t / 2)}
    spaces["walkway"] = g.corners(walk)
    lawns = [p for p in lawns if g.area(p) > 15]
    if lawns:
        lawns.sort(key=lambda p: (not (cfg.front_garden_depth and garden_fits(p, cfg) and touches_walk(p, walk)), -g.area(p)))
        spaces["front_garden"] = lawns

    back = None
    found = engine.back_door(lay)
    if engine.has_yard:
        box = g.region_bounds(lay.region[YARD])
        yard = g.cut(plot, 1, box[1])[1]
        if not lay.outside[YARD].get("right"):
            yard = g.cut(yard, 0, box[2])[0]
        if not lay.outside[YARD].get("left"):
            yard = g.cut(yard, 0, box[0])[1]
        yard = g.clean(yard)
        if not clear_shape(yard, outline) or ("driveway" in spaces and g.shape_overlap(yard, spaces["driveway"]) > 0.02):
            return None
    else:
        rear = max(p[1] for loop in outline for p in loop)
        yard = g.clean(g.cut(plot, 1, rear)[1])
        yard = yard if len(yard) > 2 and g.area(yard) > 15 else None
        if yard and "driveway" in spaces and g.shape_overlap(yard, spaces["driveway"]) > 0.02:
            yard = None
    if cfg.backyard_width and (not yard or not g.fits_rectangle(yard, cfg.backyard_width, cfg.backyard_depth)):
        return None
    if yard:
        spaces["backyard"] = yard
    if found:
        rid, wall = found
        if engine.has_yard:
            _, axis, pos, s, e = wall
            mid, at = (s + e) / 2, (lambda k: (pos, k)) if axis == 0 else (lambda k: (k, pos))
            # the yard side of this wall is an outside wall, so the door sits in its middle
            shift = t / 2 if (axis == 0 and g.region_bounds(lay.region[rid])[0] >= pos - 0.01) or \
                (axis == 1 and g.region_bounds(lay.region[rid])[1] >= pos - 0.01) else -t / 2
            half = glass(engine, rid, e - s, t)
            pa, pb = at(mid - half), at(mid + half)
            move = (lambda p: (p[0] + shift, p[1])) if axis == 0 else (lambda p: (p[0], p[1] + shift))
            back = {"kind": "back", "from": rid, "to": "outside", "a": move(pa), "b": move(pb)}
        else:
            a, b = wall
            length = math.dist(a, b)
            half = glass(engine, rid, length, t)
            ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            m = ((a[0] + b[0]) / 2 - uy * t / 2, (a[1] + b[1]) / 2 + ux * t / 2)
            back = {"kind": "back", "from": rid, "to": "outside",
                    "a": (m[0] - ux * half, m[1] - uy * half), "b": (m[0] + ux * half, m[1] + uy * half)}
            if cfg.backyard_width and min(g.segment_distance(p, *w) for p in (back["a"],) for w in g.edges(yard)) > t:
                return None
    return entrance, vehicle, back, spaces


def glass(engine, rid, length, t):
    """Half the width of the sliding door to the backyard: wide from living spaces, narrow from a corridor."""
    return min(4.0 if engine.kind(rid) in PUBLIC else 1.4, (length - 2 * t - 0.4) / 2)


def pieces(front, paved):
    """Parts of the front yard left between the paths."""
    if len(front) < 3:
        return []
    out, rest = [], front
    for box in sorted(paved):
        left, rest = g.cut(rest, 0, box[0])
        rest = g.cut(rest, 0, box[2])[1]
        out.append(left)
    out.append(rest)
    out = [g.clean(p) for p in out if len(p) > 2]
    return [p for p in out if len(p) > 2 and g.area(p) > 1]


def garden_fits(poly, cfg):
    x0, y0, x1, y1 = g.bounds(poly)
    if y1 - y0 < cfg.front_garden_depth - 0.01:
        return False
    w, h = cfg.front_garden_width, cfg.front_garden_depth
    xs = {p[0] for p in poly} | {p[0] - w for p in poly}
    return any(g.contains(poly, g.corners((x, y0, x + w, y0 + h)), 0.01) for x in xs)


def touches_walk(poly, walk):
    x0, _, x1, _ = g.bounds(poly)
    return abs(x0 - walk[2]) < 0.01 or abs(x1 - walk[0]) < 0.01


def clear_shape(poly, outline):
    return all(g.shape_overlap(poly, p) < 0.05 for p in outline)


# ---------------------------------------------------------------- public functions

def generate(points, cfg, seed=0, force=False, count=6):
    """Several layouts for one request, or a clear explanation of why there are none."""
    plot, cfg = normalize(points, cfg)
    site = Site(plot, cfg)
    options = []
    if site.zone and minimum_area(cfg) <= g.area(site.zone) * cfg.floors + 1e-6:
        options = search(site, cfg, seed, SEARCH_SECONDS, count)
        if not options and len(site.zone) != 4:
            simple = site.simplified()
            if minimum_area(cfg) <= g.area(simple.zone) * cfg.floors:
                options = search(simple, cfg, seed, SEARCH_SECONDS, count)
        if not options:
            options = search(site, cfg, seed + 1000, FALLBACK_SECONDS, count)
    if options:
        return {"status": "ok", "options": options, "advice": advice(cfg, options[0])}, plot, cfg
    if not force:
        return {"status": "infeasible", "report": explain(site, cfg)}, plot, cfg
    return forced(site, cfg), plot, cfg


def make_engine(site, cfg, shrink=1.0):
    engine = Engine(cfg, site.zone, shrink)
    engine.side_dir = site.side
    return engine


WORKERS = min(6, max(1, (os.cpu_count() or 1) - 1))
_pool = None


def ignore_interrupt():
    """Let the main program handle Ctrl+C."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def stop_workers():
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)


def start_workers():
    """Search on several processor cores at once. Optional: everything also works without it."""
    global _pool
    if WORKERS > 1 and _pool is None:
        try:
            _pool = ProcessPoolExecutor(WORKERS, initializer=ignore_interrupt)
            list(_pool.map(abs, range(WORKERS)))
        except Exception:                                # some systems don't allow extra processes
            _pool = None


def explore(site, cfg, seed, seconds, shrink, stop_early):
    """One worker's search. Returns its best plans."""
    engine = make_engine(site, cfg, shrink)
    return [plan for _, plan, _ in Search(engine, seed).run(seconds, stop_early)[:150]]


def search(site, cfg, seed, seconds, count, shrink=1.0, stop_early=False):
    global _pool
    engine = make_engine(site, cfg, shrink)
    found = None
    if _pool is not None and not stop_early:
        try:
            jobs = [_pool.submit(explore, site, cfg, seed * 100 + i, seconds, shrink, stop_early)
                    for i in range(WORKERS)]
            plans = [p for job in jobs for p in job.result(timeout=seconds + 30)]
            found = sorted(((lay.cost, i, p, lay) for i, p in enumerate(plans) for lay in [engine.realize(p)]
                            if not lay.problems), key=lambda f: f[:2])
            found = [(cost, p, lay) for cost, _, p, lay in found]
        except Exception:
            _pool = found = None
    if found is None:
        found = Search(engine, seed).run(seconds, stop_early)
    return choose(site, engine, found, count)


def choose(site, engine, found, count):
    """Best layouts that also look different from each other."""
    chosen, shapes = [], []
    limit = time.monotonic() + 3
    for gap, slack in ((0.30, 26), (0.16, 26), (0.16, 50), (0.06, 26)):
        for cost, plan, lay in found[:400]:
            if len(chosen) >= count or time.monotonic() > limit:
                break
            if chosen and cost > chosen[0]["cost"] + slack:
                break
            spots = {rid: centre(region) for rid, _, region in lay.cells}
            if any(difference(spots, other, engine) < gap for other in shapes):
                continue
            drawn = finish(site, engine, plan, lay)
            if drawn:
                chosen.append(drawn)
                shapes.append(spots)
    chosen.sort(key=lambda d: d["cost"])
    return chosen


def difference(a, b, engine):
    """How far rooms of the same type moved between two layouts, 0 to 1."""
    size = math.hypot(engine.width, engine.height)
    mirrored = {k: (engine.bounds[0] + engine.bounds[2] - x, y) for k, (x, y) in a.items()}
    return min(moved(a, b, engine, size), moved(mirrored, b, engine, size) + 0.1)


def moved(a, b, engine, size):
    total = weight = 0.0
    kinds = {}
    for rid in a:
        if rid in engine.rooms:
            kinds.setdefault(engine.type(rid), []).append(rid)
    for kind, ids in kinds.items():
        w = 2.0 if kind in PUBLIC + GARAGES + ("primary",) else 1.0
        for rid in ids:
            nearest = min(math.dist(a[rid], b[o]) for o in ids if o in b) if any(o in b for o in ids) else size
            total += w * min(1, 2 * nearest / size)
            weight += w
    return total / weight if weight else 0


def edit(points, cfg, plan, partial=False, seed=0):
    """Re-draw one plan after a change to sizes, names or room positions.

    If the exact arrangement no longer works, nearby arrangements are tried."""
    plot, cfg = normalize(points, cfg)
    site = Site(plot, cfg)
    if not site.zone:
        raise ValueError("There is no buildable area left on this plot.")
    if partial:
        site = site.simplified()
    engine = make_engine(site, cfg)
    plan = check_plan(plan, engine)
    lay = engine.realize(plan)
    if not lay.problems:
        drawn = finish(site, engine, plan, lay)
        if drawn:
            return {"status": "ok", "options": [drawn], "advice": advice(cfg, drawn), "moved": False}, plot, cfg
    finder = Search(engine, seed)
    finder.climb(plan, lay, time.monotonic() + REPAIR_SECONDS, patience=4000, heat=1.0)
    start = {rid: centre(region) for rid, _, region in lay.cells}
    near = sorted(finder.results(), key=lambda p: p[0] + 60 * difference(
        {rid: centre(region) for rid, _, region in p[2].cells}, start, engine))
    for _, new_plan, new in near[:60]:
        drawn = finish(site, engine, new_plan, new)
        if drawn:
            return {"status": "ok", "options": [drawn], "advice": advice(cfg, drawn), "moved": True}, plot, cfg
    reasons = list(dict.fromkeys(lay.problems))[:3] or ["the paths or gardens no longer fit"]
    return {"status": "rejected", "reason": "That change doesn't work: " + "; ".join(reasons) + "."}, plot, cfg


def check_plan(plan, engine):
    """Rebuild a plan sent by the page, so only known rooms and values get through."""
    try:
        clean = {"axis": "H" if plan["axis"] == "H" else "V", "flip": bool(plan["flip"]), "floors": []}
        clean["flip"] = clean["flip"] and clean["axis"] == "H"
        known, seen = set(engine.rooms) | ({YARD} if engine.has_yard else set()), set()
        for floor in plan["floors"][:engine.cfg.floors]:
            out = {}
            for key in BANDS:
                out[key] = []
                for col in floor[key]:
                    rooms = [r for r in col["r"] if r in known and r not in seen]
                    seen.update(rooms)
                    small = [r for r in col["n"] if r in known and r not in seen and r != YARD]
                    seen.update(small)
                    if not rooms:
                        rooms, small = small, []
                    if rooms:
                        out[key].append({"r": rooms, "n": small, "s": 1 if col["s"] else 0})
            out["bar"] = bool(floor.get("bar"))
            clean["floors"].append(out)
    except (KeyError, TypeError, AttributeError):
        raise ValueError("This layout can't be edited. Generate it again.") from None
    missing = [r for r in known - seen if not r.startswith("stairs")]
    if missing or len(clean["floors"]) != engine.cfg.floors:
        raise ValueError("The room list has changed since this layout was made. Generate it again.")
    return clean


def swap(plan, first, second):
    """Exchange two rooms in a plan."""
    plan = copy_plan(plan)
    other = {first: second, second: first}
    for floor in plan["floors"]:
        for name in BANDS:
            for col in floor[name]:
                for key in ("r", "n"):
                    col[key] = [other.get(r, r) for r in col[key]]
    return plan


# ---------------------------------------------------------------- advice and failure

def advice(cfg, layout):
    """Useful warnings about a layout that is otherwise fine."""
    out, big = [], []
    for floor in layout["floors"]:
        for r in floor["rooms"]:
            kind = ROOM_TYPES[r["type"]]
            if kind.group in ("public", "private", "flex") and r["area"] > kind.high * 1.12:
                big.append((r["label"], r["area"] - kind.high))
    if big:
        spare = sum(b[1] for b in big)
        have = {r.type for r in cfg.rooms}
        ideas = [t for t in ("family", "office", "guest", "pantry", "closet", "mudroom", "media", "gym", "storage")
                 if t not in have]
        if "closet" in ideas and not have & set(BEDS):
            ideas.remove("closet")
        if "pantry" in ideas and "kitchen" not in have:
            ideas.remove("pantry")
        out.append({"text": f"The house fills the buildable area, so {len(big)} room{'s are' if len(big) > 1 else ' is'} "
                            f"larger than usual (about {spare:.0f} sq ft in total). Add rooms to use the space "
                            "better, or set a smaller house size.", "add": ideas[:5]})
    if layout.get("partial"):
        out.append({"text": f"This plot's shape could not be filled completely with these rooms, so the house uses the "
                            f"largest rectangle inside it ({layout['stats']['coverage']:.0f}% of the buildable area)."})
    drive = layout["site"].get("driveway")
    if drive:
        length = min(math.dist(drive[0], drive[1]), math.dist(drive[2], drive[3]),
                     key=lambda v: -v)
        if length < 18:
            out.append({"text": f"The driveway is only {length:.0f} ft long, too short to park on. "
                                f"A {'side' if cfg.garage_side else 'front'} setback of about 20 ft would fix that."})
    if cfg.floors > 1 and not cfg.stairs:
        out.append({"text": "No staircase was requested, so the floors are not connected."})
    return out


def minimum_area(cfg):
    return sum(r.kind.low[0] * r.kind.low[1] for r in cfg.all_rooms())


def explain(site, cfg):
    per_floor = g.area(site.buildable) if site.buildable else 0.0
    usable = g.area(site.zone) if site.zone else 0.0
    available, required = usable * cfg.floors, minimum_area(cfg)
    x0, y0, x1, y1 = g.bounds([site.frame.to_local(p) for p in site.buildable]) if site.buildable else (0, 0, 0, 0)
    w, d = x1 - x0, y1 - y0
    shape = "none" if not per_floor else f"{w:g} x {d:g} ft" if abs(w * d - per_floor) < 0.01 else "an irregular shape"
    proven = required > available + 1e-6
    tally, spaces = Counter(r.type for r in cfg.all_rooms()), []
    for kind, n in tally.items():
        a, b = ROOM_TYPES[kind].low
        spaces.append({"type": kind, "label": ROOM_TYPES[kind].label, "count": n,
                       "minimum": f"{a:g} x {b:g} ft", "area": a * b * n})
    lines = []
    if proven:
        message = "The requested rooms do not fit on this plot. No layout was generated."
        lines.append(f"The rooms need at least {required:g} sq ft, but only {available:.0f} sq ft is available, "
                     f"so it is {required - available:.0f} sq ft too much.")
        lines.append("Corridors need additional area on top of this total.")
    else:
        message = "No layout that follows every rule was found, so no layout was generated."
        lines.append(f"The rooms need at least {required:g} sq ft and {available:.0f} sq ft is available, so the "
                     "area may be enough, but no arrangement with proper corridors and doors was found. "
                     "This is not proof that none exists.")
    garage = cfg.garage()
    if garage and per_floor:
        size = garage.kind.low[0] * garage.kind.low[1]
        lines.append(f"The garage alone uses {size:g} of the {per_floor:g} sq ft on the ground floor.")
    return {"message": message, "proven": proven, "footprint": shape, "per_floor": round(per_floor, 1),
            "floors": cfg.floors, "available": round(available, 1), "required": required,
            "space_count": sum(tally.values()), "spaces": spaces, "constraints": lines,
            "recommendations": recommend(site, cfg, available),
            "question": "Do you still want to continue? The layout would not comply with the requirements: "
                        "some rooms may be smaller than the minimum or left out."}


def without(cfg, ids):
    """The same request with some rooms removed, along with anything entered through them."""
    rooms = [replace(r, host="") for r in cfg.rooms if r.id not in ids and r.host not in ids]
    new = replace(cfg, rooms=rooms)
    if not new.garage():
        new = replace(new, garage_side=False)
    assign_hosts(new.rooms)
    return new


REMOVAL_ORDER = ("garage2", "garage", "gym", "media", "playroom", "workshop", "storage", "prayer", "utility",
                 "mudroom", "office", "courtyard", "patio", "family", "closet", "pantry", "guest", "laundry",
                 "powder", "bath", "bedroom", "ensuite", "dining", "primary")


def removal_sequence(cfg):
    """Rooms to give up, least essential first, always keeping one bedroom and one bathroom."""
    out, rooms = [], list(cfg.rooms)
    order = sorted(rooms, key=lambda r: REMOVAL_ORDER.index(r.type) if r.type in REMOVAL_ORDER else 99)
    beds = sum(r.type in BEDS for r in rooms)
    baths = sum(r.type in ("bath", "ensuite", "powder") for r in rooms)
    singles = [r for r in order if r.type in REMOVAL_ORDER]
    while singles:                                       # take turns between bathrooms and bedrooms
        r = singles.pop(0)
        if r.type in BEDS:
            if beds <= 1:
                continue
            beds -= 1
        if r.type in ("bath", "ensuite", "powder"):
            if baths <= 1:
                continue
            baths -= 1
        out.append(r)
    return out


def recommend(site, cfg, available):
    """Suggested changes. Each one is calculated and then tried in the generator."""
    deadline = time.monotonic() + ADVICE_SECONDS

    def assess(text, new_cfg, new_plot=None):
        try:
            place = Site(new_plot or site.plot, new_cfg)
        except ValueError:
            return None
        if not place.zone:
            return None
        have = g.area(place.zone) * new_cfg.floors
        need = minimum_area(new_cfg) * (1 + CORRIDOR_ALLOWANCE)
        enough, found = need <= have + 1e-6, False
        left = deadline - time.monotonic()
        if enough and left > 0.1:
            found = bool(search(place, new_cfg, 5, min(1.2, left), 1, stop_early=True))
        numbers = f"{need:.0f} sq ft needed with 10% for corridors, {have:.0f} sq ft available"
        note = f"Solves it: a layout was found ({numbers})." if found else \
            f"Enough area ({numbers}), but no arrangement was found." if enough else \
            f"Not enough on its own ({numbers})."
        return {"text": text, "note": note, "fits_area": enough, "confirmed": found}

    out = []
    garage = cfg.garage()
    if garage:
        out.append(assess("Remove the garage.", without(cfg, {garage.id})))
    x0, y0, x1, y1 = g.bounds(site.plot)
    for i in range(1, 21):
        k = 1 + i / 10
        if time.monotonic() > deadline:
            break
        bigger = [(x * k, y * k) for x, y in site.plot]
        try:
            room = g.area(Site(bigger, cfg).zone or [(0, 0)] * 3) * cfg.floors
        except ValueError:
            continue
        if room < minimum_area(cfg) * 1.25:                  # too tight to be worth trying
            continue
        result = assess(f"Use a lot of about {(x1 - x0) * k:.0f} x {(y1 - y0) * k:.0f} ft and keep every room.",
                        cfg, bigger)
        if result and result["confirmed"]:
            out.append(result)
            break
    if not (garage and out[0] and out[0]["confirmed"]):
        gone = []
        for room in removal_sequence(cfg):
            gone.append(room)
            smaller = without(cfg, {r.id for r in gone})
            if len(gone) < 2 and garage or minimum_area(smaller) * (1 + CORRIDOR_ALLOWANCE) > available:
                continue
            result = assess(f"Remove {names(gone)}.", smaller)
            if result and result["confirmed"]:
                out.append(result)
                break
            if time.monotonic() > deadline - ADVICE_SECONDS * 0.2:
                break
    if cfg.floors < 3:
        out.append(assess("Add another floor with a staircase.", replace(cfg, floors=cfg.floors + 1, stairs=True)))
    return [r for r in out if r]


def names(rooms):
    tally = Counter(r.kind.label.lower() for r in rooms)
    words = [f"{n} {k}s" if n > 1 else f"1 {k}" for k, n in tally.items()]
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def forced(site, cfg):
    """After the user accepts non-compliance: shrink rooms first, then leave out as few as possible."""
    failure = {"status": "impossible", "report": {
        "message": "No layout could be found here, even with smaller or fewer rooms."}}
    simple = replace(cfg, front_garden_depth=0, front_garden_width=0, backyard_width=0, backyard_depth=0)
    place = Site(site.plot, simple)
    if not place.zone:
        return failure
    deadline = time.monotonic() + FORCED_SECONDS
    space, gone = g.area(place.zone) * cfg.floors, []
    for room in [None] + removal_sequence(cfg):
        if room:
            gone.append(room)
        trial = without(simple, {r.id for r in gone})
        for shrink in (1.0, 0.9, 0.8, 0.7):
            if minimum_area(trial) * shrink ** 2 * 1.04 > space or time.monotonic() > deadline:
                continue
            options = search(place, trial, 3, min(1.2, deadline - time.monotonic()), 1, shrink, stop_early=True)
            if options:
                return {"status": "non_compliant", "options": options, "advice": advice(cfg, options[0]),
                        "deviations": deviations(cfg, options[0])}
    return failure


def deviations(cfg, layout):
    """Every undersized or omitted space, with required and actual sizes."""
    out, built = [], set()
    for floor in layout["floors"]:
        for r in floor["rooms"]:
            built.add(r["id"])
            a, b = ROOM_TYPES[r["type"]].low
            lo, hi = sorted((r["width"], r["depth"]))
            if lo < a - 0.01 or hi < b - 0.01:
                out.append({"space": r["label"], "problem": "undersized", "required": f"{a:g} x {b:g} ft",
                            "actual": f"{lo:.1f} x {hi:.1f} ft"})
    for r in cfg.rooms:
        if r.id not in built:
            out.append({"space": r.name, "problem": "omitted", "actual": "none",
                        "required": "{:g} x {:g} ft".format(*r.kind.low)})
    for label, a, b, key in (("Front garden", cfg.front_garden_depth, cfg.front_garden_width, "front_garden"),
                             ("Backyard", cfg.backyard_width, cfg.backyard_depth, "backyard")):
        if a and key not in layout["site"]:
            out.append({"space": label, "problem": "omitted", "required": f"{a:g} x {b:g} ft", "actual": "none"})
    return out

"""Hangs doors so that no two of them can ever swing into each other.

Every hinged door picks a position along its wall, a hinge side and the room it opens into.
Its swing must stay inside that room, clear of every other swing. A door with no clear swing
becomes a sliding pocket door.
"""
import math

import geometry as g

ARC = 6                 # points used to describe a quarter circle
LANDING = 2.2           # clear floor wanted in front of every doorway


def swing_shape(hinge, tip, opened):
    """Quarter circle swept by a door, from closed (tip) to open."""
    r = math.dist(hinge, tip)
    u = ((tip[0] - hinge[0]) / r, (tip[1] - hinge[1]) / r)
    v = ((opened[0] - hinge[0]) / r, (opened[1] - hinge[1]) / r)
    arc = [(hinge[0] + r * (u[0] * math.cos(a) + v[0] * math.sin(a)), hinge[1] + r * (u[1] * math.cos(a) + v[1] * math.sin(a)))
           for a in (math.pi / 2 * i / ARC for i in range(ARC + 1))]
    shape = [hinge] + arc
    return shape if g.signed_area(shape) > 0 else shape[::-1]


def face(net, a, b, t):
    """The door line moved onto this room's wall face, with the direction into the room."""
    length = math.dist(a, b)
    best = None
    for c, d in g.edges(net):
        size = math.dist(c, d)
        if abs((b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])) > 1e-3 * size * length:
            continue
        if max(g.segment_distance(p, c, d) for p in (a, b)) > t + 0.01:
            continue
        off = g.line_distance(a, c, d)
        if best is None or abs(off) < abs(best[0]):
            nx, ny = -(d[1] - c[1]) / size, (d[0] - c[0]) / size            # inward for a counter-clockwise room
            best = (off, nx, ny)
    if best is None:
        return None
    off, nx, ny = best
    return (a[0] - nx * off, a[1] - ny * off), (b[0] - nx * off, b[1] - ny * off), (nx, ny)


def choices(door, nets, t):
    """Ways to hang one door: (penalty, a, b, style, room, hinge, tip, open, shape)."""
    out = []
    width = door["width"]
    for spot, (a, b) in enumerate(door["spots"]):
        for turn, room in enumerate(door["into"]):
            placed = face(nets[room], a, b, t)
            if placed is None:
                continue
            fa, fb, (nx, ny) = placed
            for hinge, tip in ((fa, fb), (fb, fa)):
                opened = (hinge[0] + nx * width, hinge[1] + ny * width)
                shape = swing_shape(hinge, tip, opened)
                if not g.contains(nets[room], shape, 0.03):
                    continue
                # an open door should rest against a side wall
                rest = min(max(g.segment_distance(hinge, c, d), g.segment_distance(opened, c, d)) for c, d in g.edges(nets[room]))
                out.append((min(rest, 3) + 2.5 * turn + 0.01 * spot, a, b, "hinged", room, hinge, tip, opened, shape))
        out.append((7 + 0.01 * spot, a, b, "pocket", None, None, None, None, None))
    out.sort(key=lambda c: c[0])
    return out


def landing(net, a, b, t):
    """Floor just inside a doorway."""
    placed = face(net, a, b, t)
    if placed is None:
        return None
    fa, fb, (nx, ny) = placed
    shape = [fa, fb, (fb[0] + nx * LANDING, fb[1] + ny * LANDING), (fa[0] + nx * LANDING, fa[1] + ny * LANDING)]
    return shape if g.signed_area(shape) > 0 else shape[::-1]


def hang(doors, nets, t):
    """Choose how every door on one floor is hung. Returns False if a door has no place at all.

    Each door needs: from, to, width, spots [(a, b)] in order of preference, and `into`, the
    rooms it may open into (empty for openings and sliding doors)."""
    options = []
    for d in doors:
        if d["into"]:
            options.append(choices(d, nets, t))
        else:
            options.append([(0.01 * i, a, b, d["style"], None, None, None, None, None) for i, (a, b) in enumerate(d["spots"])])
        if not options[-1]:
            return False
    picked = [o[0] for o in options]

    def zones(i, pick):
        return [z for r in (doors[i]["from"], doors[i]["to"]) if r in nets for z in [landing(nets[r], pick[1], pick[2], t)] if z]

    floors = [zones(i, p) for i, p in enumerate(picked)]

    def clash(i, pick, mine):
        total = pick[0]
        for j, other in enumerate(picked):
            if j == i:
                continue
            if pick[8] and other[8] and g.overlap_area(pick[8], other[8]) > 0.005:
                total += 1000
            if pick[8]:
                total += 2.2 * sum(g.overlap_area(pick[8], z) > 0.3 for z in floors[j])
            if other[8]:
                total += 2.2 * sum(g.overlap_area(other[8], z) > 0.3 for z in mine)
        return total

    order = sorted(range(len(doors)), key=lambda i: len(options[i]))
    for _ in range(4):
        changed = False
        for i in order:
            best = min(((clash(i, p, z), k, p, z) for k, p in enumerate(options[i]) for z in [zones(i, p)]), key=lambda c: c[:2])
            if best[2] is not picked[i]:
                picked[i], floors[i], changed = best[2], best[3], True
        if not changed:
            break
    for i, d in enumerate(doors):                 # anything still in conflict slides instead
        if picked[i][8] and any(j != i and p[8] and g.overlap_area(picked[i][8], p[8]) > 0.005 for j, p in enumerate(picked)):
            picked[i] = next(o for o in options[i] if o[3] == "pocket")
    for d, p in zip(doors, picked):
        d["a"], d["b"], d["style"] = p[1], p[2], p[3]
        if p[3] == "hinged":
            d["swing"] = {"room": p[4], "hinge": p[5], "tip": p[6], "open": p[7]}
        del d["spots"], d["into"]
    return True

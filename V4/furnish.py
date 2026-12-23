"""Places furniture so a plan can be judged at a glance.

Each piece stands against a wall (or in the middle of the room), inside the room, and clear of
door swings, doorways and other pieces. If a piece has no good place, it is left out.

A piece is {"kind", "at": centre, "w": along the wall, "d": away from it, "turn": 0-3 quarter
turns}. With turn 0 its back is against the wall at the bottom of the drawing.
"""
import math

import geometry as g
from config import GARAGES
from doors import landing, swing_shape

# room type: pieces in order of importance: (kind, width, depth, clear floor in front)
PIECES = {
    "bedroom": [("bed", 8, 6.9, 1.5), ("wardrobe", 5, 2, 2), ("desk", 4, 2, 2.2)],
    "guest": [("bed", 8, 6.9, 1.5), ("wardrobe", 5, 2, 2)],
    "primary": [("bed", 9.6, 7.1, 2), ("wardrobe", 7, 2, 2), ("armchair", 2.8, 2.8, 0.5)],
    "living": [("lounge", 12, 11, 0), ("shelf", 5, 1.3, 1.5), ("armchair", 2.8, 2.8, 0.5)],
    "family": [("lounge", 12, 11, 0), ("shelf", 5, 1.3, 1.5)],
    "media": [("lounge", 12, 11, 0)],
    "kitchen": [("counter", 14, 2.1, 3), ("fridge", 3, 2.6, 2.5)],
    "bath": [("tub", 5, 2.5, 1.2), ("toilet", 1.8, 2.4, 1.6), ("basin", 3, 1.8, 1.8)],
    "ensuite": [("shower", 3.4, 3.2, 1.5), ("toilet", 1.8, 2.4, 1.6), ("basin", 4, 1.8, 1.8)],
    "powder": [("toilet", 1.8, 2.4, 1.2), ("basin", 1.8, 1.4, 1.2)],
    "laundry": [("washers", 4.8, 2.3, 2), ("counter_small", 4, 2, 2)],
    "closet": [("rail", 8, 1.7, 1.8), ("rail", 6, 1.7, 1.8)],
    "pantry": [("shelf", 6, 1.2, 1.6), ("shelf", 3.5, 1.2, 1.6)],
    "storage": [("shelf", 6, 1.4, 1.8), ("shelf", 5, 1.4, 1.8)],
    "utility": [("tank", 2.2, 2.2, 1.5), ("shelf", 4, 1.2, 1.5)],
    "mudroom": [("bench", 4.5, 1.5, 2)],
    "office": [("desk", 5, 2.4, 2.8), ("shelf", 5, 1.2, 1.8), ("armchair", 2.8, 2.8, 0.5)],
    "gym": [("treadmill", 3, 6.5, 1), ("bench", 4.5, 1.8, 2), ("shelf", 5, 1.3, 1.5)],
    "workshop": [("counter_small", 7, 2.4, 3), ("shelf", 6, 1.4, 1.8)],
    "playroom": [("shelf", 6, 1.3, 1.8), ("bench", 4.5, 1.5, 1.5)],
    "prayer": [("shelf", 4, 1.3, 2.5)],
}
SMALLER = {"bed": (6.6, 6.9), "lounge": (9.5, 9.5), "counter": (10, 2.1), "wardrobe": (3.5, 2), "tub": (2.8, 5), "basin": (2, 1.5),
           "washers": (2.4, 2.3), "shower": (3, 3), "desk": (3.6, 2), "rail": (4, 1.6), "shelf": (3, 1.2)}
SMALLEST = {"bed": (4, 6.7), "counter": (7, 2.1), "lounge": (7.5, 8), "rail": (3, 1.5), "shower": (2.8, 2.8)}


def footprint(box, turn, slide, w, d):
    """Rectangle of a piece against one wall. slide runs from 0 to 1 along that wall."""
    x0, y0, x1, y1 = box
    if turn in (0, 2):
        x = x0 + (x1 - x0 - w) * slide
        return (x, y0, x + w, y0 + d) if turn == 0 else (x, y1 - d, x + w, y1)
    y = y0 + (y1 - y0 - w) * slide
    return (x1 - d, y, x1, y + w) if turn == 1 else (x0, y, x0 + d, y + w)


def front_of(rect, turn, depth):
    """Free floor needed in front of a piece."""
    x0, y0, x1, y1 = rect
    return [(x0, y1, x1, y1 + depth), (x0 - depth, y0, x0, y1), (x0, y0 - depth, x1, y0), (x1, y0, x1 + depth, y1)][turn]


class RoomPlan:
    def __init__(self, net, box, blocked, glass):
        self.net, self.box = net, box
        self.blocked = blocked              # polygons that must stay clear
        self.glass = glass                  # window rectangles, for tall pieces
        self.solid, self.free = [], []
        self.items = []

    def clear(self, rect):
        shape = g.corners(rect)
        return g.contains(self.net, shape, 0.03) and not any(g.overlap_area(shape, z) > 0.03 for z in self.blocked) and \
            not any(g.rects_overlap(rect, r, 0.02) for r in self.solid)

    def put(self, kind, rect, turn, front=None):
        x0, y0, x1, y1 = rect
        w, d = (x1 - x0, y1 - y0) if turn in (0, 2) else (y1 - y0, x1 - x0)
        self.solid.append(rect)
        if front:
            self.free.append(front)
        self.items.append({"kind": kind, "at": ((x0 + x1) / 2, (y0 + y1) / 2), "w": round(w, 2), "d": round(d, 2), "turn": turn})

    def against_wall(self, kind, w, d, space):
        x0, y0, x1, y1 = self.box
        best = None
        for turn in range(4):
            along, deep = (x1 - x0, y1 - y0) if turn in (0, 2) else (y1 - y0, x1 - x0)
            if w > along + 0.02 or d > deep + 0.02:
                continue
            for slide in (0.5, 0, 1, 0.25, 0.75, 0.12, 0.88):
                rect = footprint(self.box, turn, slide, w, d)
                front = front_of(rect, turn, space)
                if not self.clear(rect) or any(g.rects_overlap(rect, f, 0.02) for f in self.free):
                    continue
                if space and any(g.rects_overlap(front, r, 0.05) for r in self.solid):
                    continue
                if space and not g.contains(self.net, g.corners(g.expand(front, -0.05)), 0.03):
                    continue
                cost = 0.0
                near = any(g.rects_overlap(rect, r) for r in self.glass)
                if kind in ("wardrobe", "shelf", "fridge", "rail", "shower"):
                    cost += 6 * near + 1.5 * (slide in (0.25, 0.5, 0.75))
                elif kind == "bed":                         # centred on the wall furthest from the door
                    cost += 2.5 * near + 3 * abs(slide - 0.5) - 0.12 * self.from_doors(rect)
                elif kind == "lounge":
                    cost += 2 * abs(slide - 0.5) - 0.05 * self.from_doors(rect)
                elif kind in ("counter", "desk"):
                    cost += -1.5 * near + 0.8 * (slide not in (0, 1, 0.5))
                else:
                    cost += 1.0 * (slide not in (0, 1))
                if best is None or cost < best[0]:
                    best = (cost, rect, turn, front if space else None)
        if best is None:
            return False
        self.put(kind, *best[1:])
        return True

    def from_doors(self, rect):
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        return min((math.dist((cx, cy), z[0]) for z in self.blocked), default=0)

    def centred(self, kind, sizes, margin):
        """A table or island in the open middle of the room."""
        x0, y0, x1, y1 = self.box
        for w, d in sizes:
            for turn in ((0, 1) if x1 - x0 >= y1 - y0 else (1, 0)):
                rw, rd = (w, d) if turn == 0 else (d, w)
                for fx, fy in ((0.5, 0.5), (0.4, 0.5), (0.6, 0.5), (0.5, 0.4), (0.5, 0.6), (0.35, 0.4), (0.65, 0.6)):
                    cx, cy = x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy
                    rect = (cx - rw / 2, cy - rd / 2, cx + rw / 2, cy + rd / 2)
                    if self.clear(g.expand(rect, margin)):
                        self.put(kind, rect, turn)
                        return True
        return False


def furnish(room_type, net, box, blocked, glass, drive_axis, cars_at):
    plan = RoomPlan(net, box, blocked, glass)
    x0, y0, x1, y1 = box
    if room_type in GARAGES:
        # cars point along the driveway, centred behind the garage door
        n = 2 if room_type == "garage2" else 1
        for i in range(n):
            shift = 0 if n == 1 else (-4.6, 4.6)[i]
            if drive_axis == 1:
                cx, cy = cars_at[0] + shift, y0 + min((y1 - y0) / 2, 10.5)
            else:
                left = abs(cars_at[0] - x0) < abs(cars_at[0] - x1)
                deep = min((x1 - x0) / 2, 10.5)
                cx, cy = (x0 + deep if left else x1 - deep), cars_at[1] + shift
            w, d = (6.2, 15.6)
            turn = 0 if drive_axis == 1 else 1
            plan.items.append({"kind": "car", "at": (cx, cy), "w": w, "d": d, "turn": turn})
        return plan.items
    if room_type == "dining":
        plan.centred("table", [(8.5, 6.5), (6.5, 6.5), (6, 5.5), (4.6, 4.6)], 1.0) or \
            plan.centred("table", [(6.5, 6.5), (6, 5.5), (4.6, 4.6)], 0.2)
        if (x1 - x0) * (y1 - y0) > 190:
            plan.against_wall("shelf", 5, 1.3, 1.5)
        return plan.items
    if room_type in ("patio", "courtyard"):
        plan.centred("table", [(6.5, 6.5), (4.6, 4.6)], 0.6)
        return plan.items
    for kind, w, d, space in PIECES.get(room_type, []):
        for size in [(w, d)] + [t[kind] for t in (SMALLER, SMALLEST) if kind in t]:
            if size[0] <= w + 0.01 or kind == "tub":
                if plan.against_wall(kind, *size, space):
                    break
    if room_type in ("living", "family") and (x1 - x0) * (y1 - y0) > 480:          # a second sitting area
        plan.against_wall("lounge", 9.5, 9.5, 0)
    if room_type == "kitchen":
        plan.centred("island", [(7, 3), (5, 2.6)], 3.0) or plan.centred("island", [(5, 2.6)], 2.6)
    return plan.items


def furnish_floor(rooms, nets, boxes, doors, windows, t, drive_axis):
    """Furniture for every room of a floor, as {room id: pieces}."""
    out = {}
    glass = [g.expand(g.bounds(w), 1.0) for w in windows]
    for rid, kind in rooms.items():
        net, blocked, cars = nets[rid], [], (0, 0)
        for d in doors:
            if rid in (d["from"], d["to"]):
                zone = landing(net, d["a"], d["b"], t)
                if zone and d["style"] != "vehicle":
                    blocked.append(zone)
                if d["style"] == "vehicle":
                    cars = ((d["a"][0] + d["b"][0]) / 2, (d["a"][1] + d["b"][1]) / 2)
            if d.get("swing") and d["swing"]["room"] == rid:
                s = d["swing"]
                blocked.append(swing_shape(s["hinge"], s["tip"], s["open"]))
        out[rid] = furnish(kind, net, boxes[rid], blocked, glass, drive_axis, cars)
    return out

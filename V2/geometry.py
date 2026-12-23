"""Small 2D geometry helpers. Points are (x, y) tuples, polygons are lists of points."""
import math

EPS = 1e-9


def signed_area(poly):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in edges(poly)) / 2


def area(poly):
    return abs(signed_area(poly))


def edges(poly):
    return list(zip(poly, poly[1:] + poly[:1]))


def cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def line_distance(p, a, b):
    """Signed distance from p to the line a-b. Positive means left of a-b."""
    return cross(a, b, p) / math.dist(a, b)


def segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.dist(p, a)
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def boundary_distance(p, poly):
    return min(segment_distance(p, a, b) for a, b in edges(poly))


def bounds(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def is_convex(poly):
    """True for a convex, counter-clockwise polygon."""
    n = len(poly)
    return all(cross(poly[i], poly[(i + 1) % n], poly[(i + 2) % n]) >= -1e-7 for i in range(n))


def clean(poly):
    """Remove repeated and collinear points."""
    pts = [p for i, p in enumerate(poly) if math.dist(p, poly[i - 1]) > 1e-7]
    return [p for i, p in enumerate(pts)
            if abs(cross(pts[i - 1], p, pts[(i + 1) % len(pts)])) > 1e-7]


def point_in_polygon(p, poly):
    inside = False
    for a, b in edges(poly):
        if (a[1] > p[1]) != (b[1] > p[1]):
            if p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
                inside = not inside
    return inside


def segments_cross(a, b, c, d, tol=1e-6):
    """True only for a real crossing. Touching does not count."""
    if math.dist(a, b) < EPS or math.dist(c, d) < EPS:
        return False
    s1, s2 = line_distance(c, a, b), line_distance(d, a, b)
    s3, s4 = line_distance(a, c, d), line_distance(b, c, d)
    return min(s1, s2) < -tol and max(s1, s2) > tol and min(s3, s4) < -tol and max(s3, s4) > tol


def is_simple(poly):
    sides = edges(poly)
    return not any(segments_cross(*sides[i], *sides[j])
                   for i in range(len(sides)) for j in range(i + 1, len(sides)))


def contains(outer, inner, tol=1e-6):
    """True if inner lies fully within outer. Touching the boundary is allowed."""
    for p in inner:
        if not point_in_polygon(p, outer) and boundary_distance(p, outer) > tol:
            return False
    for a, b in edges(inner):
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        if not point_in_polygon(mid, outer) and boundary_distance(mid, outer) > tol:
            return False
        if any(segments_cross(a, b, c, d, tol) for c, d in edges(outer)):
            return False
    return not any(point_in_polygon(p, inner) and boundary_distance(p, inner) > tol for p in outer)


def clip_half_plane(poly, a, b, offset=0.0):
    """Keep the part of poly at least `offset` to the left of the line a-b."""
    out = []
    for p, q in edges(poly):
        dp, dq = line_distance(p, a, b) - offset, line_distance(q, a, b) - offset
        if dp >= -EPS:
            out.append(p)
        if (dp > EPS and dq < -EPS) or (dp < -EPS and dq > EPS):
            t = dp / (dp - dq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def overlap_area(p, q):
    """Overlap area of two convex polygons."""
    q = q if signed_area(q) > 0 else q[::-1]
    for a, b in edges(q):
        p = clip_half_plane(p, a, b)
        if len(p) < 3:
            return 0.0
    return area(p)


def inset(poly, setbacks):
    """Move each side inward by its setback. Returns [] if nothing is left."""
    if is_convex(poly):
        out = poly
        for (a, b), s in zip(edges(poly), setbacks):
            out = clip_half_plane(out, a, b, s)
            if len(out) < 3:
                return []
        out = clean(out)
        return out if len(out) >= 3 and area(out) > 1e-6 else []

    sides = []
    for (a, b), s in zip(edges(poly), setbacks):
        length = math.dist(a, b)
        nx, ny = -(b[1] - a[1]) / length * s, (b[0] - a[0]) / length * s
        sides.append(((a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)))
    out = [intersect_lines(*sides[i - 1], *sides[i]) for i in range(len(sides))]
    ok = None not in out and is_simple(out) and signed_area(out) > 0 and all(
        (q[0] - p[0]) * (b[0] - a[0]) + (q[1] - p[1]) * (b[1] - a[1]) > 0
        for (p, q), (a, b) in zip(edges(out), edges(poly)))
    if not ok:
        raise ValueError("The setback closes off part of this inward-angled plot, so the "
                         "buildable area can't be calculated reliably. Reduce the setback "
                         "or simplify the plot outline.")
    return out


def intersect_lines(a, b, c, d):
    r, s = (b[0] - a[0], b[1] - a[1]), (d[0] - c[0], d[1] - c[1])
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) < EPS:
        return b
    t = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / den
    return a[0] + t * r[0], a[1] + t * r[1]


# ---------- axis-aligned rectangles: (x0, y0, x1, y1) ----------

def corners(r):
    return [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]


def expand(r, d):
    return r[0] - d, r[1] - d, r[2] + d, r[3] + d


def shift(r, dx, dy):
    return r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy


def rects_overlap(a, b, tol=1e-6):
    return (min(a[2], b[2]) - max(a[0], b[0]) > tol and min(a[3], b[3]) - max(a[1], b[1]) > tol)


def union_outline(rects):
    """Outer boundary polygon(s) of a union of rectangles."""
    def ticks(values):
        out = []
        for v in sorted(values):
            if not out or v - out[-1] > 1e-6:
                out.append(v)
        return out

    xs = ticks(v for r in rects for v in (r[0], r[2]))
    ys = ticks(v for r in rects for v in (r[1], r[3]))

    def filled(i, j):
        if not (0 <= i < len(xs) - 1 and 0 <= j < len(ys) - 1):
            return False
        x, y = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
        return any(r[0] < x < r[2] and r[1] < y < r[3] for r in rects)

    nxt = {}
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            if filled(i, j):
                if not filled(i, j - 1):
                    nxt.setdefault((i, j), []).append((i + 1, j))
                if not filled(i + 1, j):
                    nxt.setdefault((i + 1, j), []).append((i + 1, j + 1))
                if not filled(i, j + 1):
                    nxt.setdefault((i + 1, j + 1), []).append((i, j + 1))
                if not filled(i - 1, j):
                    nxt.setdefault((i, j + 1), []).append((i, j))
    loops = []
    while nxt:
        start = here = next(iter(nxt))
        loop = []
        while here in nxt:
            loop.append((xs[here[0]], ys[here[1]]))
            following = nxt[here].pop()
            if not nxt[here]:
                del nxt[here]
            here = following
            if here == start:
                break
        loop = clean(loop)
        if len(loop) >= 3 and signed_area(loop) > 0:
            loops.append(loop)
    return loops


class Frame:
    """Local axes: the front side of the plot lies on y = 0 and the plot is above it."""

    def __init__(self, plot, front, mirror):
        a, b = plot[front], plot[(front + 1) % len(plot)]
        self.length = math.dist(a, b)
        self.u = ((b[0] - a[0]) / self.length, (b[1] - a[1]) / self.length)
        self.origin, self.mirror = a, mirror

    def to_local(self, p):
        dx, dy = p[0] - self.origin[0], p[1] - self.origin[1]
        x, y = dx * self.u[0] + dy * self.u[1], -dx * self.u[1] + dy * self.u[0]
        return (self.length - x if self.mirror else x), y

    def to_world(self, p):
        x = self.length - p[0] if self.mirror else p[0]
        return (round(self.origin[0] + x * self.u[0] - p[1] * self.u[1], 6) + 0.0,
                round(self.origin[1] + x * self.u[1] + p[1] * self.u[0], 6) + 0.0)

    def poly_to_local(self, poly):
        out = [self.to_local(p) for p in poly]
        return out[::-1] if self.mirror else out

    def poly_to_world(self, poly):
        out = [self.to_world(p) for p in poly]
        return out[::-1] if self.mirror else out

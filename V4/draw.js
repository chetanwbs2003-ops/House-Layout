"use strict";

/* Draws a lot and a floor plan in an architectural style.
   All measurements are in feet. `to` turns a point in feet into screen pixels and
   `k` is the number of pixels per foot. */

const PlanArt = (() => {
    const INK = "#2b302d", WALL = "#fbfbf9", SOFT = "#a9aeaa", PIECE = "#ffffff";
    const WET = ["bath", "ensuite", "powder", "laundry", "utility"];
    const GREENS = ["#7f9a5a", "#8fa968", "#6f8c50", "#9db277", "#a7b98a", "#64814a"];
    const FONT = '"Avenir Next", "Segoe UI", system-ui, sans-serif';

    /** Repeatable random numbers, so the garden doesn't change on every redraw. */
    function random(seed) {
        let s = seed >>> 0 || 1;
        return () => {
            s = (s * 1664525 + 1013904223) >>> 0;
            return s / 4294967296;
        };
    }

    function path(ctx, pts, close = true) {
        ctx.beginPath();
        pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        if (close) ctx.closePath();
    }

    function inside(p, poly) {
        let hit = false;
        for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
            const a = poly[i], b = poly[j];
            if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]) hit = !hit;
        }
        return hit;
    }

    function edgeDistance(p, poly) {
        let best = Infinity;
        poly.forEach((a, i) => {
            const b = poly[(i + 1) % poly.length], dx = b[0] - a[0], dy = b[1] - a[1];
            const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
            best = Math.min(best, Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy));
        });
        return best;
    }

    const away = (p, poly, gap) => !inside(p, poly) && edgeDistance(p, poly) > gap;
    const listOf = value => (!value ? [] : Array.isArray(value[0][0]) ? value : [value]);

    function shadow(ctx, k, size, strength = 0.28) {
        ctx.shadowColor = `rgba(30, 40, 25, ${strength})`;
        ctx.shadowBlur = size * k;
        ctx.shadowOffsetX = size * 0.6 * k;
        ctx.shadowOffsetY = size * 0.6 * k;
    }

    // ---------------------------------------------------------------- outside

    /** Lawn, streets, hedges and trees. `solids` are shapes that must stay clear. */
    function drawLot(ctx, lot, to, k, { streets = [], solids = [], planted = true } = {}) {
        const area = lot.reduce((s, a, i) => {
            const b = lot[(i + 1) % lot.length];
            return s + a[0] * b[1] - b[0] * a[1];
        }, 0);
        const turn = area > 0 ? 1 : -1;
        const sides = lot.map((a, i) => {
            const b = lot[(i + 1) % lot.length], length = Math.hypot(b[0] - a[0], b[1] - a[1]);
            return { a, b, length, u: [(b[0] - a[0]) / length, (b[1] - a[1]) / length],
                     out: [turn * (b[1] - a[1]) / length, -turn * (b[0] - a[0]) / length] };
        });

        for (const [from, to2, color] of [[0, 3.5, "#dfe1dd"], [3.5, 10, "#a3a7a5"]]) {
            for (const i of streets) {
                const { a, b, u, out } = sides[i], more = 7;
                const corner = (p, along, off) => to([p[0] + u[0] * along + out[0] * off, p[1] + u[1] * along + out[1] * off]);
                path(ctx, [corner(a, -more, from), corner(b, more, from), corner(b, more, to2), corner(a, -more, to2)]);
                ctx.fillStyle = color;
                ctx.fill();
            }
        }

        ctx.save();
        const shape = lot.map(to);
        path(ctx, shape);
        ctx.fillStyle = "#b5c894";
        shadow(ctx, k, 1.2, 0.18);
        ctx.fill();
        ctx.shadowColor = "transparent";
        ctx.clip();
        const xs = lot.map(p => p[0]), ys = lot.map(p => p[1]);
        const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
        const rand = random(7);
        for (let i = 0, n = Math.min(900, (x1 - x0) * (y1 - y0) / 7); i < n; i++) {       // uneven grass
            const [x, y] = to([x0 + rand() * (x1 - x0), y0 + rand() * (y1 - y0)]);
            ctx.fillStyle = i % 2 ? "rgba(255, 255, 230, 0.10)" : "rgba(80, 110, 50, 0.07)";
            ctx.beginPath();
            ctx.ellipse(x, y, (1 + rand() * 3) * k, (0.5 + rand() * 1.5) * k, rand() * 3, 0, 7);
            ctx.fill();
        }
        if (planted) plant(ctx, lot, sides, streets, solids, to, k, [x0, y0, x1, y1]);
        ctx.restore();
        path(ctx, shape);
        ctx.strokeStyle = "rgba(60, 80, 45, 0.55)";
        ctx.lineWidth = 1;
        ctx.stroke();
    }

    function shrub(ctx, to, k, x, y, r, color) {
        const [sx, sy] = to([x, y]);
        ctx.save();
        shadow(ctx, k, r * 0.45, 0.3);
        ctx.fillStyle = color;
        ctx.beginPath();
        for (let i = 0; i <= 14; i++) {
            const a = i / 14 * Math.PI * 2, q = r * k * (0.86 + 0.14 * Math.sin(i * 2.4 + x));
            ctx.lineTo(sx + q * Math.cos(a), sy + q * Math.sin(a));
        }
        ctx.fill();
        ctx.restore();
        ctx.fillStyle = "rgba(255, 255, 220, 0.22)";
        ctx.beginPath();
        ctx.arc(sx - r * k * 0.25, sy - r * k * 0.25, r * k * 0.5, 0, 7);
        ctx.fill();
    }

    function tree(ctx, to, k, x, y, r, rand) {
        const [sx, sy] = to([x, y]);
        ctx.save();
        shadow(ctx, k, r * 0.35, 0.34);
        ctx.fillStyle = "#6c8748";
        ctx.beginPath();
        ctx.arc(sx, sy, r * 0.93 * k, 0, 7);
        ctx.fill();
        ctx.restore();
        for (let i = 0; i < 46; i++) {
            const a = rand() * 7, d = Math.sqrt(rand()) * r * 0.84 * k;
            ctx.fillStyle = ["#7d9856", "#8ea765", "#5f7a3f", "#9ab271"][i % 4];
            ctx.globalAlpha = 0.75;
            ctx.beginPath();
            ctx.arc(sx + d * Math.cos(a), sy + d * Math.sin(a), r * k * (0.13 + rand() * 0.11), 0, 7);
            ctx.fill();
        }
        ctx.globalAlpha = 1;
    }

    function plant(ctx, lot, sides, streets, solids, to, k, [x0, y0, x1, y1]) {
        const rand = random(21);
        const clear = (p, gap) => solids.every(s => away(p, s, gap));
        sides.forEach((side, i) => {                                     // hedge, but open to the streets
            if (streets.includes(i)) return;
            for (let d = 1.4; d < side.length - 1; d += 1.7) {
                const r = 0.85 + rand() * 0.5, off = 1.2 + rand() * 0.5;
                const p = [side.a[0] + side.u[0] * d - side.out[0] * off, side.a[1] + side.u[1] * d - side.out[1] * off];
                const color = GREENS[Math.floor(rand() * GREENS.length)];
                if (inside(p, lot) && clear(p, r + 0.4)) shrub(ctx, to, k, p[0], p[1], r, color);
            }
        });
        const trees = [];
        for (let n = 0; n < 260 && trees.length < 7; n++) {
            const r = 4 + rand() * 2.6, p = [x0 + rand() * (x1 - x0), y0 + rand() * (y1 - y0)];
            if (inside(p, lot) && edgeDistance(p, lot) > r * 0.8 && clear(p, r + 0.8) &&
                trees.every(t => Math.hypot(t[0] - p[0], t[1] - p[1]) > (t[2] + r) * 1.7)) trees.push([...p, r]);
        }
        trees.forEach(([x, y, r]) => tree(ctx, to, k, x, y, r, rand));
    }

    function paving(ctx, poly, to, k) {
        const pts = poly.map(to);
        path(ctx, pts);
        ctx.fillStyle = "#d9d6ce";
        ctx.fill();
        ctx.save();
        ctx.clip();
        ctx.strokeStyle = "rgba(120, 115, 105, 0.35)";
        ctx.lineWidth = 0.7;
        const [a, b, , d] = pts, n = Math.max(1, Math.round(Math.hypot(d[0] - a[0], d[1] - a[1]) / (4 * k)));
        const m = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / (4 * k)));
        const c = pts[2];
        for (let i = 1; i < n; i++) line(ctx, mix(a, d, i / n), mix(b, c, i / n));
        for (let i = 1; i < m; i++) line(ctx, mix(a, b, i / m), mix(d, c, i / m));
        ctx.restore();
    }

    const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];

    function line(ctx, a, b) {
        ctx.beginPath();
        ctx.moveTo(...a);
        ctx.lineTo(...b);
        ctx.stroke();
    }

    // ---------------------------------------------------------------- floors

    /** Boards, tiles or concrete, lined up with the house. */
    function drawFloor(ctx, room, to, k, angle) {
        const wet = WET.includes(room.type), garage = room.type.startsWith("garage");
        const open = ["courtyard", "patio"].includes(room.type);
        path(ctx, room.polygon.map(to));
        ctx.fillStyle = garage ? "#dddad4" : open ? "#d3cdbf" : wet ? "#cdd8df" : "#efdfc0";
        ctx.fill();
        if (k < 3.2 || garage) return;
        ctx.save();
        ctx.clip();
        const [cx, cy] = to(room.label_at), reach = Math.max(...room.polygon.map(p => Math.hypot(p[0] - room.label_at[0], p[1] - room.label_at[1])));
        ctx.translate(cx, cy);
        ctx.rotate(-angle * Math.PI / 180);
        ctx.strokeStyle = wet ? "rgba(255, 255, 255, 0.65)" : open ? "rgba(120, 110, 90, 0.25)" : "rgba(170, 130, 75, 0.16)";
        ctx.lineWidth = 0.8;
        const step = wet ? 1.5 : open ? 2.5 : 0.75, n = Math.ceil(reach / step);
        for (let i = -n; i <= n; i++) {
            line(ctx, [-reach * k, i * step * k], [reach * k, i * step * k]);
            if (wet || open) line(ctx, [i * step * k, -reach * k], [i * step * k, reach * k]);
        }
        ctx.restore();
    }

    // ---------------------------------------------------------------- furniture

    /** Symbols are drawn centred, with the wall at the bottom (-d/2) and the front at the top. */
    const SYMBOLS = {
        bed(s, w, d) {
            const side = w >= 7.5 ? 1.6 : 0, b = w - 2 * side, y = -d / 2;
            if (side) for (const x of [-w / 2 + 0.1, w / 2 - 1.5]) { s.box(x, y, 1.4, 1.4, 0.1); s.dot(x + 0.7, y + 0.7, 0.35); }
            s.box(-b / 2, y, b, d, 0.25);
            const pillows = b > 4.4 ? 2 : 1, p = (b - 0.6) / pillows;
            for (let i = 0; i < pillows; i++) s.box(-b / 2 + 0.3 + i * p + 0.1, y + 0.5, p - 0.2, 1.3, 0.3, "#f3f1ec");
            s.box(-b / 2, y + 2.4, b, d - 2.4, 0.25, "#e6ebe4");
            s.rule(-b / 2, y + 3, b / 2, y + 3);
        },
        lounge(s, w, d) {
            s.box(-w * 0.42, -d / 2 + 2, w * 0.84, d - 3, 0.1, "#e9e2d2", false);
            s.box(-Math.min(3, w * 0.3), -d / 2, Math.min(6, w * 0.6), 1.4, 0.05);             // television
            s.box(-Math.min(2, w * 0.2), -d / 2 + 0.35, Math.min(4, w * 0.4), 0.35, 0, "#55605a");
            s.oval(0, 0.1, Math.min(2.1, w * 0.18), 1.15);                                      // table
            const sofa = Math.min(7.5, w - 2.4), y = d / 2 - 3.1;
            s.box(-sofa / 2, y, sofa, 3.1, 0.4);
            s.box(-sofa / 2, d / 2 - 0.9, sofa, 0.9, 0.3, "#ece9e1");
            for (const x of [-sofa / 2, sofa / 2 - 0.7]) s.box(x, y, 0.7, 3.1, 0.3, "#ece9e1");
            for (let i = 1; i < 3; i++) s.rule(-sofa / 2 + 0.7 + (sofa - 1.4) * i / 3, y, -sofa / 2 + 0.7 + (sofa - 1.4) * i / 3, d / 2 - 0.9);
            if (w > 11) SYMBOLS.armchair(s.at(-w / 2 + 1.5, 0, 90), 2.6, 2.6);
        },
        armchair(s, w, d) {
            s.box(-w / 2, -d / 2, w, d, 0.5);
            s.box(-w / 2, -d / 2, w, 0.7, 0.3, "#ece9e1");
            for (const x of [-w / 2, w / 2 - 0.5]) s.box(x, -d / 2, 0.5, d, 0.25, "#ece9e1");
        },
        table(s, w, d) {
            const seats = w > 8 ? 3 : 2, tw = w > 5 ? w - 2 : 2.9, td = Math.min(3.4, d - 2.6);
            for (let i = 0; i < seats; i++) {
                const x = -tw / 2 + tw * (i + 0.5) / seats - 0.75;
                s.box(x, -td / 2 - 1.2, 1.5, 1.5, 0.3);
                s.box(x, td / 2 - 0.3, 1.5, 1.5, 0.3);
            }
            s.box(-tw / 2, -td / 2, tw, td, 0.2, "#faf8f3");
            s.dot(0, 0, 0.4, "#9db277");
        },
        island(s, w, d) {
            for (let i = 0; i < 3; i++) s.dot(-w / 2 + w * (i + 0.5) / 3, d / 2 + 0.5, 0.6, PIECE);
            s.box(-w / 2, -d / 2, w, d, 0.1, "#faf8f3");
        },
        counter(s, w, d) {
            s.box(-w / 2, -d / 2, w, d, 0.05, "#faf8f3");
            const hob = -w / 2 + w * 0.24, sink = w / 2 - w * 0.3;
            s.box(hob - 1.1, -0.85, 2.2, 1.7, 0.1, "#4c5550");
            for (const [x, y] of [[-0.5, -0.4], [0.5, -0.4], [-0.5, 0.4], [0.5, 0.4]]) s.dot(hob + x, y, 0.28, "#8d958f");
            s.box(sink - 1.2, -0.65, 2.4, 1.3, 0.2, "#dfe6e8");
            s.rule(sink, -0.65, sink, 0.65);
        },
        counter_small(s, w, d) {
            s.box(-w / 2, -d / 2, w, d, 0.05, "#faf8f3");
            s.box(-0.8, -0.55, 1.6, 1.1, 0.2, "#dfe6e8");
        },
        fridge(s, w, d) { s.box(-w / 2, -d / 2, w, d, 0.1); s.rule(-w / 2, d / 2 - 0.35, w / 2, d / 2 - 0.35); s.rule(0, d / 2 - 0.35, 0, d / 2); },
        wardrobe(s, w, d) { SYMBOLS.rail(s, w, d); },
        rail(s, w, d) {
            s.box(-w / 2, -d / 2, w, d, 0);
            s.rule(-w / 2, 0, w / 2, 0);
            for (let x = -w / 2 + 0.4; x < w / 2 - 0.1; x += 0.45) s.rule(x, -d * 0.32, x + 0.1, d * 0.32);
        },
        shelf(s, w, d) {
            s.box(-w / 2, -d / 2, w, d, 0);
            const n = Math.max(2, Math.round(w / 1.6));
            for (let i = 1; i < n; i++) s.rule(-w / 2 + w * i / n, -d / 2, -w / 2 + w * i / n, d / 2);
        },
        desk(s, w, d) {
            s.box(-0.8, d / 2 - 0.4, 1.6, 1.5, 0.5);
            s.box(-w / 2, -d / 2, w, d, 0.05, "#faf8f3");
            s.box(-0.7, -0.45, 1.4, 0.95, 0.05, "#c5cbc7");
        },
        bench(s, w, d) { s.box(-w / 2, -d / 2, w, d, 0.15); s.rule(-w / 2, -d / 2 + 0.4, w / 2, -d / 2 + 0.4); },
        treadmill(s, w, d) { s.box(-w / 2, -d / 2, w, d, 0.2); s.box(-w / 2 + 0.4, -d / 2 + 1.2, w - 0.8, d - 1.6, 0.1, "#c5cbc7"); },
        tank(s, w) { s.dot(0, 0, w / 2, PIECE); s.dot(0, 0, w / 5, "#dfe6e8"); },
        tub(s, w, d) { s.box(-w / 2, -d / 2, w, d, 0.15); s.box(-w / 2 + 0.25, -d / 2 + 0.25, w - 0.5, d - 0.5, 0.6, "#edf2f4"); s.dot(w > d ? w / 2 - 0.8 : 0, w > d ? 0 : d / 2 - 0.8, 0.12, SOFT); },
        shower(s, w, d) { s.box(-w / 2, -d / 2, w, d, 0, "#edf2f4"); s.rule(-w / 2, -d / 2, w / 2, d / 2); s.rule(-w / 2, d / 2, w / 2, -d / 2); s.dot(0, 0, 0.25, PIECE); },
        toilet(s, w, d) { s.box(-w / 2, -d / 2, w, 0.7, 0.1); s.oval(0, -d / 2 + 1.55, 0.7, 0.85); s.oval(0, -d / 2 + 1.6, 0.42, 0.58, "#edf2f4"); },
        basin(s, w, d) { s.box(-w / 2, -d / 2, w, d, 0.1); s.oval(0, 0, Math.min(0.9, w * 0.36), d * 0.33, "#dfe6e8"); },
        washers(s, w, d) {
            const n = w > 4 ? 2 : 1;
            for (let i = 0; i < n; i++) {
                const x = -w / 2 + (i + 0.5) * w / n;
                s.box(x - w / n / 2 + 0.05, -d / 2, w / n - 0.1, d, 0.1);
                s.dot(x, 0.05, 0.72, "#dfe6e8");
            }
        },
        car(s, w, d) {
            s.box(-w / 2, -d / 2, w, d, 1.7, "#f4f5f4", true, 0.7);
            s.box(-w / 2 + 0.55, d * 0.10, w - 1.1, 2.2, 0.7, "#87928f");
            s.box(-w / 2 + 0.75, -d * 0.13, w - 1.5, d * 0.23, 0.3, "#ffffff");
            s.box(-w / 2 + 0.65, -d * 0.29, w - 1.3, 1.7, 0.6, "#87928f");
            s.rule(-w * 0.28, d * 0.29, -w * 0.24, d * 0.46);
            s.rule(w * 0.28, d * 0.29, w * 0.24, d * 0.46);
            for (const x of [-w / 2 - 0.35, w / 2 - 0.1]) s.box(x, d * 0.08, 0.45, 0.8, 0.15, "#f4f5f4");
        },
    };

    /** A small drawing surface in feet, turned to face the right way. */
    function stage(ctx, k) {
        const s = {
            box(x, y, w, d, r = 0, fill = PIECE, outline = true, drop = 0.25) {
                ctx.beginPath();
                ctx.roundRect(x, y, w, d, Math.min(r, w / 2, d / 2));
                ctx.fillStyle = fill;
                if (outline && k > 3 && fill === PIECE) shadow(ctx, k, drop, 0.2);
                ctx.fill();
                ctx.shadowColor = "transparent";
                if (outline) s.stroke();
            },
            oval(x, y, rx, ry, fill = PIECE) { ctx.beginPath(); ctx.ellipse(x, y, rx, ry, 0, 0, 7); ctx.fillStyle = fill; ctx.fill(); s.stroke(); },
            dot(x, y, r, fill = "#faf8f3") { s.oval(x, y, r, r, fill); },
            rule(x0, y0, x1, y1) { ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); s.stroke(); },
            stroke() { ctx.strokeStyle = SOFT; ctx.lineWidth = 0.9 / k; ctx.stroke(); },
            /** The same surface moved and turned, for a piece inside a group. */
            at(x, y, turn) {
                const wrap = {};
                for (const name of ["box", "oval", "dot", "rule"]) {
                    wrap[name] = (...args) => {
                        ctx.save();
                        ctx.translate(x, y);
                        ctx.rotate(-turn * Math.PI / 180);
                        s[name](...args);
                        ctx.restore();
                    };
                }
                return wrap;
            },
        };
        return s;
    }

    function drawPiece(ctx, piece, to, k, angle) {
        const [x, y] = to(piece.at);
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(-(angle + piece.turn * 90) * Math.PI / 180);
        ctx.scale(k, -k);
        SYMBOLS[piece.kind]?.(stage(ctx, k), piece.w, piece.d);
        ctx.restore();
    }

    // ---------------------------------------------------------------- walls, doors, windows

    function drawTreads(ctx, room, to, k) {
        const p = room.polygon.map(to), long = Math.hypot(p[1][0] - p[0][0], p[1][1] - p[0][1]) >= Math.hypot(p[3][0] - p[0][0], p[3][1] - p[0][1]);
        const [a, b, c, d] = long ? [p[0], p[3], p[2], p[1]] : [p[0], p[1], p[2], p[3]];
        ctx.strokeStyle = "#a08d6a";
        ctx.lineWidth = 0.9;
        for (let i = 1; i < 12; i++) line(ctx, mix(a, d, i / 12), mix(b, c, i / 12));
        const from = mix(mix(a, b, 0.5), mix(d, c, 0.5), 0.12), tip = mix(mix(a, b, 0.5), mix(d, c, 0.5), 0.88);
        ctx.strokeStyle = INK;
        line(ctx, from, tip);
        const turn = Math.atan2(tip[1] - from[1], tip[0] - from[0]), size = 0.7 * k;
        for (const side of [2.6, -2.6]) line(ctx, tip, [tip[0] + size * Math.cos(turn + side), tip[1] + size * Math.sin(turn + side)]);
    }

    /** Fills the gap a door or window makes in its wall. */
    function gap(ctx, a, b, width, color) {
        ctx.save();
        ctx.lineCap = "butt";
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        line(ctx, a, b);
        ctx.restore();
    }

    function drawDoor(ctx, door, rooms, to, k, wall) {
        const a = to(door.a), b = to(door.b), thick = Math.max(2.5, wall * 1.06 * k + 1.5);
        const room = rooms[door.to === "outside" ? door.from : door.to];
        const wet = room && WET.includes(room.type);
        if (door.style === "vehicle") {
            gap(ctx, a, b, thick, "#c9ccc9");
            ctx.setLineDash([4, 3]);
            ctx.strokeStyle = "#7c837f";
            ctx.lineWidth = 1;
            line(ctx, a, b);
            ctx.setLineDash([]);
            return;
        }
        gap(ctx, a, b, thick, wet ? "#cdd8df" : "#efdfc0");
        if (door.style === "sliding") return glass(ctx, a, b, thick, true);
        if (door.style === "pocket") {
            ctx.strokeStyle = INK;
            ctx.lineWidth = 1.4;
            line(ctx, mix(a, b, -0.45), mix(a, b, 0.5));
        }
        if (door.style !== "hinged") return;
        const hinge = to(door.swing.hinge), tip = to(door.swing.tip), open = to(door.swing.open);
        const r = Math.hypot(tip[0] - hinge[0], tip[1] - hinge[1]);
        const from = Math.atan2(open[1] - hinge[1], open[0] - hinge[0]), end = Math.atan2(tip[1] - hinge[1], tip[0] - hinge[0]);
        ctx.strokeStyle = "rgba(43, 48, 45, 0.55)";
        ctx.lineWidth = 0.8;
        ctx.beginPath();
        ctx.arc(hinge[0], hinge[1], r, from, end, Math.sin(end - from) < 0);
        ctx.stroke();
        ctx.lineCap = "butt";
        ctx.strokeStyle = INK;
        ctx.lineWidth = Math.max(1.6, 0.17 * k);
        line(ctx, hinge, open);
    }

    function glass(ctx, a, b, thick, sliding) {
        gap(ctx, a, b, thick, "#ffffff");
        gap(ctx, a, b, Math.max(1.5, thick * 0.42), "#b9d3df");
        ctx.strokeStyle = INK;
        ctx.lineWidth = 0.9;
        const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
        const n = [-(b[1] - a[1]) / length * thick / 2, (b[0] - a[0]) / length * thick / 2];
        for (const side of [-1, 1]) line(ctx, [a[0] + side * n[0], a[1] + side * n[1]], [b[0] + side * n[0], b[1] + side * n[1]]);
        const parts = sliding ? 2 : Math.max(1, Math.round(length / 60));
        for (let i = 0; i <= parts; i++) {
            const p = mix(a, b, i / parts);
            line(ctx, [p[0] - n[0], p[1] - n[1]], [p[0] + n[0], p[1] + n[1]]);
        }
    }

    // ---------------------------------------------------------------- labels

    function labelRoom(ctx, room, to, k, size) {
        let w = room.width * k - 8, h = room.depth * k - 4;
        const fit = (text, weight, px) => {
            for (; px >= 8; px--) {
                ctx.font = `${weight} ${px}px ${FONT}`;
                if (ctx.measureText(text).width <= w) return px;
            }
            return 0;
        };
        const big = k > 15 ? k : Math.max(10, Math.min(15, k * 1.15));
        let lines = [room.label], px = fit(room.label, 600, big);
        if (px < 11 && room.label.includes(" ")) {
            const split = room.label.split(" "), half = Math.ceil(split.length / 2);
            const two = [split.slice(0, half).join(" "), split.slice(half).join(" ")];
            const other = Math.min(...two.map(t => fit(t, 600, big)));
            if (other > px && other * 2.3 < h) { lines = two; px = other; }
        }
        if ((!px || px * lines.length > h) && h > w && fit(room.label, 600, 11) === 0) {     // narrow room: write upwards
            [w, h] = [h, w];
            px = fit(room.label, 600, 11);
            if (!px || px > h) return;
            const [cx, cy] = to(room.label_at);
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate(-Math.PI / 2);
            Object.assign(ctx, { textAlign: "center", textBaseline: "middle", lineJoin: "round", lineWidth: 3.5, strokeStyle: "rgba(255, 255, 255, 0.85)" });
            ctx.font = `600 ${px}px ${FONT}`;
            ctx.strokeText(room.label, 0, 0);
            ctx.fillStyle = "#1d2a24";
            ctx.fillText(room.label, 0, 0);
            ctx.restore();
            return;
        }
        if (!px || px * lines.length > h) return;
        const small = size && h > px * lines.length + 18 ? Math.min(px - 1, fit(size, 400, k > 15 ? k * 0.8 : 12)) : 0;
        const tall = px * 1.15 * lines.length + (small ? small * 1.3 : 0);
        const wide = Math.max(...lines.map(t => { ctx.font = `600 ${px}px ${FONT}`; return ctx.measureText(t).width; }));

        // choose the calmest spot in the room, with the least furniture underneath
        const centre = to(room.label_at), boxes = (room.furniture || []).map(f => {
            const [x, y] = to(f.at), flat = f.turn % 2 ? [f.d, f.w] : [f.w, f.d];
            return [x, y, flat[0] * k / 2, flat[1] * k / 2];
        });
        let best = null;
        for (const fy of [0, 0.15, -0.15, 0.3, -0.3, 0.42, -0.42]) {
            for (const fx of [0, 0.2, -0.2, 0.36, -0.36]) {
                const x = centre[0] + fx * w, y = centre[1] + fy * h;
                if (Math.abs(fx) * w + wide / 2 > w / 2 + 1 || Math.abs(fy) * h + tall / 2 > h / 2 + 1) continue;
                let cost = (Math.abs(fx) + Math.abs(fy)) * wide * tall * 0.25;
                for (const [bx, by, bw, bh] of boxes) {
                    cost += Math.max(0, Math.min(x + wide / 2, bx + bw) - Math.max(x - wide / 2, bx - bw)) *
                            Math.max(0, Math.min(y + tall / 2, by + bh) - Math.max(y - tall / 2, by - bh));
                }
                if (!best || cost < best[0]) best = [cost, x, y];
            }
        }
        const [, x, y] = best || [0, ...centre];
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.lineJoin = "round";
        const write = (text, at, weight, height, color) => {
            ctx.font = `${weight} ${height}px ${FONT}`;
            ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
            ctx.lineWidth = 3.5;
            ctx.strokeText(text, x, at);
            ctx.fillStyle = color;
            ctx.fillText(text, x, at);
        };
        const top = y - tall / 2 + px * 0.58;
        lines.forEach((text, i) => write(text, top + i * px * 1.15, 600, px, "#1d2a24"));
        if (small) write(size, top + lines.length * px * 1.15 + 1, 400, small, "#4d5a53");
    }

    // ---------------------------------------------------------------- everything together

    function draw(ctx, option, floorNumber, to, k, { selected = null, sizeOf = null, streets = [], wall = 0.5, detail = true } = {}) {
        const floor = option.floors.find(f => f.floor === floorNumber) || option.floors[0];
        const ground = option.floors[0], paths = [...listOf(option.site.driveway), ...listOf(option.site.walkway)];
        drawLot(ctx, option.plot, to, k, { streets, solids: [...ground.footprint, ...paths], planted: detail });
        paths.forEach(p => paving(ctx, p, to, k));

        if (floor !== ground) {                                             // roof of the floor below
            for (const poly of ground.footprint) { path(ctx, poly.map(to)); ctx.fillStyle = "#cfccc4"; ctx.fill(); }
        }
        ctx.save();
        shadow(ctx, k, 2.2, 0.42);
        for (const poly of floor.footprint) { path(ctx, poly.map(to)); ctx.fillStyle = WALL; ctx.fill(); }
        ctx.restore();

        const spaces = [...floor.corridors, ...floor.rooms], byId = Object.fromEntries(spaces.map(r => [r.id, r]));
        ctx.lineJoin = "miter";
        for (const room of spaces) {
            drawFloor(ctx, room, to, k, option.angle);
            path(ctx, room.polygon.map(to));
            ctx.strokeStyle = INK;
            ctx.lineWidth = detail ? 1.1 : 0.6;
            ctx.stroke();
        }
        for (const poly of floor.footprint) { path(ctx, poly.map(to)); ctx.lineWidth = detail ? 1.6 : 0.9; ctx.strokeStyle = INK; ctx.stroke(); }
        if (selected && byId[selected]) {
            path(ctx, byId[selected].polygon.map(to));
            ctx.fillStyle = "rgba(44, 106, 76, 0.14)";
            ctx.fill();
        }
        for (const room of floor.rooms) if (room.type === "stairs") drawTreads(ctx, room, to, k);
        const thick = Math.max(2.5, wall * 1.06 * k + 1.5);
        floor.doors.forEach(d => drawDoor(ctx, d, byId, to, k, wall));
        if (!detail) return;
        floor.windows.forEach(w => glass(ctx, to(w[0]), to(w[1]), thick, false));
        for (const room of floor.rooms) (room.furniture || []).forEach(p => drawPiece(ctx, p, to, k, option.angle));
        if (selected && byId[selected]) {
            path(ctx, byId[selected].polygon.map(to));
            ctx.strokeStyle = "#2c6a4c";
            ctx.lineWidth = 2.5;
            ctx.stroke();
        }
        for (const room of floor.rooms) labelRoom(ctx, room, to, k, sizeOf ? sizeOf(room) : "");
    }

    return { draw, drawLot, inside, FONT };
})();

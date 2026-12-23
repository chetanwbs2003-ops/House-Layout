"use strict";

// =====================================================
// STATE (all lengths are in feet)
// =====================================================

const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const canvas = $("canvas"), ctx = canvas.getContext("2d");
const FEET_PER_METRE = 3.280839895;

const DEFAULTS = {
    floors: 1, stairs: true, plan: "open", house_share: 100, corridor: 4, wall: 0.5,
    setback_front: 20, setback_side: 5, setback_rear: 15, front_edge: 0, side_edge: -1, garage_side: false,
    front_garden_width: 0, front_garden_depth: 0, backyard_width: 0, backyard_depth: 0,
};
const EXTRAS = ["dining", "laundry", "family", "office", "pantry", "closet", "powder", "mudroom", "guest", "patio", "media", "gym"];

let unit = "ft";
let step = "lot";                       // lot, house or plans
let settings = { ...DEFAULTS };
let rooms = [];                         // [{id, type, name, size, floor, scale}]
let nextRoom = 0;
let catalogue = { types: [], sizes: {}, examples: [] };

let points = [];                        // corners of the lot
let closed = false;
let drawing = false;
let pointer = null;
let snapMode = "Free";
let lockedLength = null, lockedAngle = null, typed = "";
let showDimensions = true;

const view = { k: 8, x: 0, y: 0 };      // pixels per foot, and where 0,0 is on the screen

let result = null;                      // the planner's answer, with the settings it used
let current = 0, currentFloor = 1;
let selected = null, swapFrom = null;
let seed = 0, request = 0, busy = false;

// =====================================================
// SMALL HELPERS
// =====================================================

const perUnit = () => (unit === "m" ? FEET_PER_METRE : 1);
const show = (feet, digits = 1) => String(Number((feet / perUnit()).toFixed(digits)));
const showArea = feet => `${Math.round(feet / perUnit() ** 2).toLocaleString("en-US")} ${unit === "m" ? "m²" : "sq ft"}`;
/** Planner messages are written in feet. This shows them in the chosen unit. */
const localize = text => (unit === "ft" ? text : text
    .replace(/([\d.]+) x ([\d.]+) ft/g, (_, a, b) => `${show(a)} × ${show(b)} m`)
    .replace(/([\d.]+)( of the [\d.]+)? sq ft/g, (_, a, b) => `${show(a / FEET_PER_METRE)}${b ? ` of the ${show(b.slice(8) / FEET_PER_METRE)}` : ""} m²`)
    .replace(/([\d.]+) ft\b/g, (_, a) => `${show(a)} m`));
const showSize = (w, d) => `${show(w)} × ${show(d)} ${unit}`;

const toScreen = ([x, y]) => [view.x + x * view.k, view.y - y * view.k];
const toLot = ([x, y]) => [(x - view.x) / view.k, (view.y - y) / view.k];
const distance = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const normal = a => ((a % 360) + 360) % 360;
const angleOf = (a, b) => normal(Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI);
const option = () => result?.options?.[current];
const typeOf = id => catalogue.types.find(t => t.id === id);

function element(tag, className, content) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (Array.isArray(content)) el.append(...content);
    else if (content !== undefined) el.textContent = content;
    return el;
}

function button(text, action, className) {
    const el = element("button", className, text);
    el.type = "button";
    el.onclick = action;
    return el;
}

let toastTimer = 0;
function toast(message, { action, working = false } = {}) {
    clearTimeout(toastTimer);
    $("toast").hidden = !message;
    $("toast").classList.toggle("busy", working);
    $("toast").replaceChildren(element("span", "", localize(message || "")), ...(action ? [button(action[0], action[1])] : []));
    if (message && !working) toastTimer = setTimeout(() => { $("toast").hidden = true; }, action ? 9000 : 4500);
}

function press(container, attribute, value) {
    all(`#${container} button`).forEach(b => b.setAttribute("aria-pressed", String(b.dataset[attribute] === String(value))));
}

// =====================================================
// STEPS
// =====================================================

function goTo(name) {
    step = name;
    refresh();
    fit();
}

/** Shows only what belongs to the current step. */
function refresh() {
    const ready = closed;
    all("#steps button").forEach(b => {
        b.disabled = b.dataset.step === "house" ? !ready : b.dataset.step === "plans" ? !result : false;
        if (b.dataset.step === step) b.setAttribute("aria-current", "step");
        else b.removeAttribute("aria-current");
    });
    $("welcome").hidden = ready || drawing;
    $("drawBar").hidden = !drawing;
    $("lotPanel").hidden = !(ready && step === "lot");
    $("housePanel").hidden = !(ready && step === "house");
    $("plansPanel").hidden = !(step === "plans" && result);
    $("floorPicker").hidden = !(step === "plans" && option()?.floors.length > 1);
    $("fitButton").hidden = !ready;
    if (step !== "plans") selectRoom(null);
    if (ready && step === "lot") showLot();
    if (ready && step === "house") showHouse();
    redraw();
}

// =====================================================
// STEP 1: THE LOT
// =====================================================

function signedArea(pts) {
    return pts.reduce((s, p, i) => {
        const q = pts[(i + 1) % pts.length];
        return s + (p[0] * q[1] - q[0] * p[1]) / 2;
    }, 0);
}

function startLot(corners, keep = false) {
    points = signedArea(corners) < 0 ? [...corners].reverse() : corners;
    closed = true;
    drawing = false;
    result = null;
    if (!keep) {
        // the street is the longest side facing down the screen
        const facing = points.map((p, i) => points[(i + 1) % points.length][0] - p[0]);
        const depth = Math.max(...points.map(p => p[1])) - Math.min(...points.map(p => p[1]));
        settings.front_edge = facing.indexOf(Math.max(...facing));
        settings.side_edge = -1;
        settings.garage_side = false;
        [settings.setback_front, settings.setback_rear] = depth >= 80 ? [20, 15] : depth >= 55 ? [15, 8] : [8, 5];
    }
    goTo("lot");
}

function newLot() {
    points = [];
    closed = drawing = false;
    result = null;
    step = "lot";
    clearTyped();
    toast("");
    refresh();
}

function showLot() {
    $("lotSize").textContent = showArea(Math.abs(signedArea(points)));
    const name = i => {
        const a = points[i], b = points[(i + 1) % points.length], turn = angleOf(a, b);
        const place = turn < 45 || turn >= 315 ? "Bottom" : turn < 135 ? "Right" : turn < 225 ? "Top" : "Left";
        return `${place}, ${show(distance(a, b))} ${unit}`;
    };
    const sides = points.map((_, i) => [name(i), i]);
    $("s-front_edge").replaceChildren(...sides.map(([t, i]) => new Option(t, i)));
    $("s-side_edge").replaceChildren(new Option("None", -1), ...sides.filter(s => s[1] !== settings.front_edge).map(([t, i]) => new Option(t, i)));
    syncFields();
}

/** Puts the current settings into every form field. */
function syncFields() {
    for (const el of all("[data-set]")) {
        const value = settings[el.dataset.set];
        if (el.type === "checkbox") el.checked = value;
        else el.value = "length" in el.dataset ? show(value, 2) : value;
    }
    all("#unitPicker button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.unit === unit)));
    $("shareText").textContent = settings.house_share === 100 ? "the whole buildable area" : `${settings.house_share}% of the buildable area`;
}

for (const el of all("[data-set]")) {
    el.addEventListener(el.type === "range" ? "input" : "change", () => {
        const key = el.dataset.set;
        if (el.type === "checkbox") settings[key] = el.checked;
        else {
            const value = Number(el.value);
            if (el.value !== "" && Number.isFinite(value) && value >= 0 || key === "side_edge") {
                settings[key] = "length" in el.dataset ? value * perUnit() : value;
            }
        }
        if (key === "front_edge" && settings.side_edge === settings.front_edge) settings.side_edge = -1;
        if (key === "garage_side" && el.checked && settings.side_edge < 0) {
            settings.garage_side = false;
            toast("Choose a second street in the Lot step first.");
        }
        if (key === "side_edge" && settings.side_edge < 0) settings.garage_side = false;
        if (step === "lot") showLot();
        else syncFields();
        redraw();
    });
}

// ----- drawing by hand

function startDrawing() {
    points = [];
    closed = false;
    drawing = true;
    result = null;
    clearTyped();
    view.k = 7 / 1;
    view.x = canvas.clientWidth * 0.3;
    view.y = canvas.clientHeight * 0.8;
    drawHint();
    refresh();
}

function drawHint() {
    $("drawHint").textContent = typed ? `${typed}  Enter for length, A for angle`
        : !points.length ? "Click to place the first corner"
        : points.length < 3 ? "Click the next corner, or type a length"
        : "Click the first corner to finish";
}

function clearTyped() {
    lockedLength = lockedAngle = null;
    typed = "";
}

function closest(angle, options) {
    const gap = (a, b) => Math.abs(((a - b + 540) % 360) - 180);
    return options.reduce((best, a) => (gap(angle, a) < gap(angle, best) ? a : best));
}

function snapAngle(angle) {
    if (lockedAngle !== null) return lockedAngle;
    if (snapMode === "Ortho") return closest(angle, [0, 90, 180, 270]);
    if (snapMode === "Polar") return normal(Math.round(angle / 15) * 15);
    if (points.length > 1 && ["Parallel", "Perpendicular"].includes(snapMode)) {
        const before = angleOf(points[points.length - 2], points[points.length - 1]) + (snapMode === "Parallel" ? 0 : 90);
        return closest(angle, [normal(before), normal(before + 180)]);
    }
    return angle;
}

const nearStart = p => points.length > 2 && distance(p, points[0]) * view.k < 13;

/** Where the next corner would go. */
function nextCorner() {
    if (!drawing || !pointer) return null;
    const mouse = toLot(pointer), grid = unit === "m" ? FEET_PER_METRE / 4 : 0.5;
    const snapped = mouse.map(v => Math.round(v / grid) * grid);
    if (!points.length) return snapped;
    if (lockedLength === null && lockedAngle === null && nearStart(mouse)) return points[0];
    const start = points[points.length - 1], target = lockedLength === null ? snapped : mouse;
    const angle = snapAngle(angleOf(start, target)) * Math.PI / 180, length = lockedLength ?? distance(start, target);
    return [start[0] + length * Math.cos(angle), start[1] + length * Math.sin(angle)];
}

function crosses(p1, p2, q1, q2) {
    const side = (a, b, c) => {
        const v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
        return Math.abs(v) < 1e-7 ? 0 : Math.sign(v);
    };
    const on = (a, b, c) => c[0] >= Math.min(a[0], b[0]) - 1e-6 && c[0] <= Math.max(a[0], b[0]) + 1e-6 &&
                            c[1] >= Math.min(a[1], b[1]) - 1e-6 && c[1] <= Math.max(a[1], b[1]) + 1e-6;
    const [a, b, c, d] = [side(p1, p2, q1), side(p1, p2, q2), side(q1, q2, p1), side(q1, q2, p2)];
    return (a !== b && c !== d) || (!a && on(p1, p2, q1)) || (!b && on(p1, p2, q2)) || (!c && on(q1, q2, p1)) || (!d && on(q1, q2, p2));
}

function addCorner(p) {
    if (!p) return;
    if (points.length) {
        const last = points[points.length - 1];
        if (distance(last, p) < 1e-6) return;
        const exact = lockedLength !== null || lockedAngle !== null;
        const closes = points.length > 2 && (exact ? distance(p, points[0]) < 0.05 : p === points[0]);
        const target = closes ? points[0] : p;
        for (let i = closes ? 1 : 0; i < points.length - 2; i++) {
            if (crosses(last, target, points[i], points[i + 1])) return toast("That side would cross another one.");
        }
        clearTyped();
        if (closes) {
            $("dynamicInput").hidden = true;
            return startLot(points);
        }
    }
    points.push(p);
    drawHint();
    redraw();
}

function undoCorner() {
    points.pop();
    clearTyped();
    drawHint();
    redraw();
}

// =====================================================
// STEP 2: THE HOUSE
// =====================================================

const count = (...types) => rooms.filter(r => types.includes(r.type)).length;

function addRoom(type, size = "M") {
    rooms.push({ id: `r${++nextRoom}`, type, name: "", size, floor: 0, scale: 1 });
}

function dropRoom(...types) {
    for (const type of types) {
        const i = rooms.map(r => r.type).lastIndexOf(type);
        if (i >= 0) return rooms.splice(i, 1);
    }
}

const COUNTERS = {
    floors: { value: () => settings.floors, min: 1, max: 4, more: () => settings.floors++, less: () => settings.floors-- },
    beds: { value: () => count("bedroom", "primary"), min: 1, max: 8, more: () => addRoom("bedroom"),
            less: () => {
                if (!count("bedroom")) dropRoom("ensuite");
                dropRoom("bedroom", "primary");
                while (count("closet") > count("bedroom", "primary", "guest")) dropRoom("closet");
                while (count("ensuite") > count("bedroom", "primary", "guest")) dropRoom("ensuite");
            } },
    baths: { value: () => count("bath", "ensuite"), min: 1, max: 8, more: () => addRoom("bath"), less: () => dropRoom("bath", "ensuite") },
};

function showHouse() {
    for (const box of all("[data-count]")) {
        const c = COUNTERS[box.dataset.count], name = box.previousElementSibling.textContent.toLowerCase();
        const change = (action, by) => () => { action(); showHouse(); all(`[data-count="${box.dataset.count}"] button`)[by].focus(); };
        const less = button("−", change(c.less, 0)), more = button("+", change(c.more, 1));
        less.disabled = c.value() <= c.min;
        more.disabled = c.value() >= c.max;
        less.setAttribute("aria-label", `Fewer ${name}`);
        more.setAttribute("aria-label", `More ${name}`);
        box.replaceChildren(less, element("b", "", c.value()), more);
    }
    press("garagePicker", "garage", rooms.find(r => r.type.startsWith("garage"))?.type || "");
    press("planPicker", "plan", settings.plan);

    const suite = count("primary") > 0 && count("ensuite") > 0;
    const chip = (text, on, action) => {
        const el = button(text, () => { action(); showHouse(); });
        el.setAttribute("aria-pressed", String(on));
        return el;
    };
    $("chips").replaceChildren(
        chip("Primary suite", suite, () => {
            const swap = (from, to) => { const r = rooms.find(x => x.type === from); if (r) r.type = to; else addRoom(to); };
            if (suite) { swap("primary", "bedroom"); swap("ensuite", "bath"); }
            else { if (!count("primary")) swap("bedroom", "primary"); if (!count("ensuite")) swap("bath", "ensuite"); }
        }),
        ...EXTRAS.map(type => chip(typeOf(type)?.label.replace(" Room", ""), count(type) > 0, () => {
            if (count(type)) rooms = rooms.filter(r => r.type !== type);
            else addRoom(type);
        })));
    showRoomList();
    syncFields();
}

/** Every room with its name, size and floor, for people who want full control. */
function showRoomList() {
    const pick = (values, value, name, action) => {
        const el = document.createElement("select");
        el.append(...values.map(([text, v]) => new Option(text, v)));
        el.value = value;
        el.setAttribute("aria-label", name);
        el.onchange = () => action(el.value);
        return el;
    };
    $("roomList").replaceChildren(...rooms.map(room => {
        const name = document.createElement("input"), kind = typeOf(room.type).label;
        Object.assign(name, { type: "text", value: room.name, placeholder: kind, maxLength: 40 });
        name.setAttribute("aria-label", `Name of ${kind}`);
        name.onchange = () => { room.name = name.value.trim(); };
        const row = [name, pick(Object.keys(catalogue.sizes).map(s => [s, s]), room.size, `Size of ${kind}`, v => { room.size = v; room.scale = 1; })];
        if (settings.floors > 1) {
            if (room.floor > settings.floors) room.floor = 0;
            const floors = [["Auto", 0], ...Array.from({ length: settings.floors }, (_, i) => [`Fl. ${i + 1}`, i + 1])];
            row.push(pick(floors, room.floor, `Floor of ${kind}`, v => { room.floor = Number(v); }));
        }
        const remove = button("✕", () => { rooms = rooms.filter(r => r !== room); showHouse(); });
        remove.setAttribute("aria-label", `Remove ${room.name || kind}`);
        return element("div", settings.floors > 1 ? "roomRow floors" : "roomRow", [...row, remove]);
    }));
}

function openExample(id) {
    const example = catalogue.examples.find(e => e.id === id);
    if (!example) return;
    const { rooms: list, ...config } = example.config;
    settings = { ...DEFAULTS, ...Object.fromEntries(Object.keys(DEFAULTS).filter(k => k in config).map(k => [k, config[k]])) };
    rooms = [];
    list.forEach(r => addRoom(r.type, r.size));
    startLot(example.points, true);
    createPlans();
}

// =====================================================
// STEP 3: PLANS
// =====================================================

async function ask(path, body) {
    let response;
    try {
        response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ points, ...body }) });
    } catch {
        throw new Error("The planner isn't running. Start it with \"python server.py\", then reload this page.");
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
}

function setBusy(on, message) {
    busy = on;
    [$("createButton"), ...all("#planActions button, #planInfo button, #roomCard button")].forEach(b => { b.disabled = on; });
    toast(on ? message : "", { working: on });
}

async function createPlans({ force = false, more = false } = {}) {
    seed = more ? seed + 1 : 0;
    const mine = ++request, config = structuredClone({ ...settings, rooms: more || force ? result.config.rooms : rooms });
    setBusy(true, more ? "Looking for more ideas" : "Designing your plans");
    try {
        const data = await ask("/api/generate", { config: more || force ? result.config : config, force, seed });
        if (mine !== request) return;
        setBusy(false);
        result = { ...data, config: more || force ? result.config : config };
        current = 0;
        currentFloor = 1;
        selected = swapFrom = null;
        showPlans();
        goTo("plans");
    } catch (error) {
        if (mine !== request) return;
        setBusy(false);
        toast(error.message);
    }
}

function showPlans() {
    const works = Boolean(option());
    $("plansPanel").classList.toggle("wide", !works || result.status !== "ok");
    $("planOptions").hidden = !works || result.options.length < 2;
    $("planActions").hidden = !works;
    $("moreButton").hidden = result.status !== "ok";
    if (!works) return showNoFit(result.report);

    $("planOptions").replaceChildren(...result.options.map((o, i) => {
        const b = button("", () => { current = i; currentFloor = Math.min(currentFloor, o.floors.length); selectRoom(null); showPlans(); });
        const small = document.createElement("canvas");
        small.width = small.height = 200;
        thumbnail(small, o);
        b.append(small);
        b.setAttribute("aria-label", `Plan ${i + 1}`);
        b.setAttribute("aria-pressed", String(i === current));
        return b;
    }));

    const o = option(), list = o.floors.flatMap(f => f.rooms), n = (...t) => list.filter(r => t.includes(r.type)).length;
    const facts = [`${n("bedroom", "primary", "guest")} bed`, `${n("bath", "ensuite")} bath`, showArea(o.stats.total)];
    const parts = [element("p", "", facts.join(", "))];
    if (result.status === "non_compliant") {
        const rows = result.deviations.map(d => element("tr", "", [d.space, d.required, d.actual].map(t => element("td", "", localize(t)))));
        parts.push(element("p", "", "Some rooms are smaller than recommended or left out:"),
            element("table", "", [element("tr", "", ["Room", "Needs", "Has"].map(t => element("th", "", t))), ...rows]));
    }
    const tips = o.advice || result.advice || [];
    if (tips.length && result.status === "ok") {
        parts.push(element("details", "", [element("summary", "", tips.length > 1 ? `${tips.length} tips` : "1 tip"),
            ...tips.map(t => element("div", "tip", [element("span", "", localize(t.text)),
                ...(t.add?.length ? [element("div", "", t.add.map(type => button(typeOf(type).label, () => { addRoom(type); createPlans(); })))] : [])]))]));
    }
    $("planInfo").replaceChildren(...parts);
    $("floorPicker").replaceChildren(...o.floors.map(f => {
        const b = button(`Floor ${f.floor}`, () => { currentFloor = f.floor; selectRoom(null); showPlans(); });
        b.setAttribute("aria-pressed", String(f.floor === currentFloor));
        return b;
    }));
    $("floorPicker").hidden = step !== "plans" || o.floors.length < 2;
    redraw();
}

function showNoFit(report) {
    if (!report.question) return $("planInfo").replaceChildren(element("h2", "", "No plan found"), element("p", "", report.message));
    const rows = report.spaces.map(s => element("tr", "", [`${s.count} × ${s.label}`, s.minimum, `${s.area} sq ft`].map(t => element("td", "", localize(t)))));
    $("planInfo").replaceChildren(
        element("h2", "", report.proven ? "This house is too big for the lot" : "No good plan found"),
        ...report.constraints.map(t => element("p", "", localize(t))),
        element("p", "", localize(`You can build on ${report.footprint}, which is ${report.per_floor} sq ft per floor.`)),
        ...(report.recommendations.length ? [element("h3", "", "What would help"),
            element("ul", "", report.recommendations.map(r => element("li", "", localize(`${r.text} ${r.note}`))))] : []),
        element("details", "", [element("summary", "", "Smallest room sizes"), element("table", "", rows)]),
        element("p", "ask", "You can still continue, but some rooms will be smaller than recommended or left out."),
        element("div", "actions", [button("Change the house", () => goTo("house"), "primary"), button("Continue anyway", () => createPlans({ force: true }))]));
}

function thumbnail(target, o) {
    const c = target.getContext("2d"), xs = o.plot.map(p => p[0]), ys = o.plot.map(p => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const k = 188 / Math.max(x1 - x0, y1 - y0);
    const to = ([x, y]) => [100 + (x - (x0 + x1) / 2) * k, 100 - (y - (y0 + y1) / 2) * k];
    PlanArt.draw(c, o, currentFloor, to, k, { detail: false, wall: result.config.wall });
}

// ----- changing one room

function roomAt(p) {
    const at = toLot(p);
    return option()?.floors.find(f => f.floor === currentFloor)?.rooms.find(r => PlanArt.inside(at, r.polygon));
}

function selectRoom(room) {
    if (swapFrom && room && room.id !== swapFrom && room.type !== "stairs") {
        const pair = [swapFrom, room.id], names = pair.map(id => option().floors.flatMap(f => f.rooms).find(r => r.id === id).label);
        swapFrom = null;
        return changePlan(`Swapped ${names[0]} and ${names[1]}.`, { swap: pair });
    }
    swapFrom = null;
    selected = room?.id || null;
    showRoomCard();
    redraw();
}

function showRoomCard() {
    const card = $("roomCard"), o = option();
    const room = selected && o?.floors.flatMap(f => f.rooms).find(r => r.id === selected);
    card.hidden = !room || step !== "plans";
    if (card.hidden) return;
    const size = room.regular ? `${showSize(room.width, room.depth)}, ${showArea(room.area)}` : showArea(room.area);
    const list = o.rooms || result.config.rooms;
    const resize = factor => list.map(r => (r.id === room.id ? { ...r, scale: Math.min(4, Math.max(0.25, (r.scale || 1) * factor)) } : r));
    const parts = [element("b", "", room.label), element("p", "", size)];
    if (swapFrom) parts[1].textContent = "Click the room to swap it with.";
    else if (room.type !== "stairs" && result.status === "ok") {
        const gone = new Set([room.id, ...o.floors.flatMap(f => f.rooms).filter(r => r.host === room.id).map(r => r.id)]);
        parts.push(element("div", "", [
            button("Bigger", () => changePlan(`${room.label} is bigger.`, { list: resize(1.25) })),
            button("Smaller", () => changePlan(`${room.label} is smaller.`, { list: resize(0.8) })),
            button("Swap", () => { swapFrom = room.id; showRoomCard(); }),
            ...(room.type === "living" ? [] : [button("Remove", () => changePlan(`Removed ${room.label}.`, { list: list.filter(r => !gone.has(r.id)) }))]),
        ]));
    }
    card.replaceChildren(...parts);
    placeRoomCard(room);
}

/** Beside the room if there is space, and always inside the window. */
function placeRoomCard(room) {
    const card = $("roomCard"), pts = room.polygon.map(toScreen), xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    const right = Math.max(...xs) + 12, left = Math.min(...xs) - card.offsetWidth - 12;
    const x = right + card.offsetWidth < canvas.clientWidth - 8 ? right : left;
    card.style.left = `${Math.max(8, Math.min(x, canvas.clientWidth - card.offsetWidth - 8))}px`;
    card.style.top = `${Math.max(8, Math.min(Math.min(...ys), canvas.clientHeight - card.offsetHeight - 8))}px`;
}

async function changePlan(message, { list, swap }) {
    const before = option(), mine = ++request, place = current;
    const config = { ...result.config, rooms: list || before.rooms || result.config.rooms };
    setBusy(true, "Updating the plan");
    try {
        const data = await ask("/api/edit", { config, plan: before.plan, partial: before.partial, swap });
        if (mine !== request) return;
        setBusy(false);
        if (data.status !== "ok") {
            showRoomCard();
            return toast(data.reason);
        }
        result.options[place] = { ...data.options[0], rooms: config.rooms, advice: data.advice, before };
        if (!config.rooms.some(r => r.id === selected)) selected = null;
        showPlans();
        showRoomCard();
        toast(data.moved ? `${message} Other rooms moved to make it work.` : message, { action: ["Undo", undoChange] });
    } catch (error) {
        if (mine !== request) return;
        setBusy(false);
        showRoomCard();
        toast(error.message);
    }
}

function undoChange() {
    if (busy || !option()?.before) return;
    result.options[current] = option().before;
    selected = null;
    showRoomCard();
    showPlans();
    toast("Change undone.");
}

// ----- saving

function save(name, url) {
    const link = document.createElement("a");
    Object.assign(link, { href: url, download: name });
    link.click();
}

function saveImage() {
    const o = option(), page = document.createElement("canvas"), edge = 60;
    const xs = o.plot.map(p => p[0]), ys = o.plot.map(p => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const k = Math.min(40, 2200 / Math.max(x1 - x0, y1 - y0)), pad = 13.5 * k;
    page.width = (x1 - x0) * k + 2 * pad;
    page.height = (y1 - y0) * k + 2 * pad;
    const c = page.getContext("2d");
    c.fillStyle = "white";
    c.fillRect(0, 0, page.width, page.height);
    PlanArt.draw(c, o, currentFloor, ([x, y]) => [pad + (x - x0) * k, page.height - pad - (y - y0) * k], k, artOptions(null));
    if (result.status === "non_compliant") {
        c.font = `600 26px ${PlanArt.FONT}`;
        c.fillStyle = "#8a2b1d";
        c.textAlign = "left";
        c.fillText("Some rooms are smaller than recommended or left out", edge / 2, edge * 0.7);
    }
    save(o.floors.length > 1 ? `plan-floor-${currentFloor}.png` : "plan.png", page.toDataURL("image/png"));
}

function saveData() {
    const { before, plan, cost, rooms: list, ...data } = option();
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    save("plan.json", url);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// =====================================================
// CANVAS
// =====================================================

const streets = () => [settings.front_edge, settings.side_edge].filter(i => i >= 0);
const artOptions = highlight => ({
    selected: highlight, streets: [result.config.front_edge, result.config.side_edge].filter(i => i >= 0), wall: result.config.wall,
    sizeOf: r => (r.regular ? showSize(r.width, r.depth) : showArea(r.area)),
});

function fit() {
    if (!closed) return redraw();
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const small = canvas.clientWidth <= 760, panel = all(".panel").find(p => !p.hidden);
    const left = small || !panel ? 40 : panel.offsetLeft + panel.offsetWidth + 40, below = small && panel ? canvas.clientHeight * 0.5 : 0;
    const w = Math.max(80, canvas.clientWidth - left - 50), h = Math.max(80, canvas.clientHeight - below - 60), road = 12;
    view.k = Math.min(w / (x1 - x0 + 6), h / (y1 - y0 + 2 * road * 0.8));
    view.x = left + w / 2 - (x0 + x1) / 2 * view.k;
    view.y = 30 + h / 2 + (y0 + y1) / 2 * view.k;
    redraw();
}

function resize() {
    const ratio = window.devicePixelRatio || 1;
    canvas.width = canvas.clientWidth * ratio;
    canvas.height = canvas.clientHeight * ratio;
    fit();
}

let waiting = false;
function redraw() {
    if (waiting) return;
    waiting = true;
    requestAnimationFrame(() => { waiting = false; paint(); });
}

/* The finished drawing is kept as a picture, so moving the mouse stays smooth. */
let picture = null, pictureKey = "";
function paint() {
    const ratio = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!closed) {
        if (drawing) paintGrid(w, h), paintSketch();
        return;
    }
    const plan = step === "plans" ? option() : null;
    const key = JSON.stringify([w, h, ratio, view, unit, points, streets(), settings.setback_front, settings.setback_side, settings.setback_rear,
        showDimensions, plan && [request, current, currentFloor, selected, plan.cost]]);
    if (key !== pictureKey) {
        picture = document.createElement("canvas");
        picture.width = canvas.width;
        picture.height = canvas.height;
        const c = picture.getContext("2d");
        c.scale(ratio, ratio);
        if (plan) PlanArt.draw(c, plan, currentFloor, toScreen, view.k, artOptions(selected));
        else {
            const zone = houseZone();
            PlanArt.drawLot(c, points, toScreen, view.k, { streets: streets(), solids: zone ? [zone] : [] });
            if (zone) paintZone(c, zone);
        }
        if (showDimensions) paintDimensions(c);
        pictureKey = key;
    }
    ctx.drawImage(picture, 0, 0, w, h);
    canvas.style.cursor = plan && pointer && roomAt(pointer) ? "pointer" : step === "lot" && pointer && sideAt(pointer) >= 0 ? "pointer" : "default";
}

function paintGrid(w, h) {
    const size = [1, 5, 10, 50, 100].map(s => s * perUnit()).find(s => s * view.k >= 16) || 500;
    const [x0, y1] = toLot([0, 0]), [x1, y0] = toLot([w, h]);
    ctx.fillStyle = "#c3cdc7";
    for (let x = Math.ceil(x0 / size) * size; x < x1; x += size) {
        for (let y = Math.ceil(y0 / size) * size; y < y1; y += size) {
            const [sx, sy] = toScreen([x, y]);
            ctx.fillRect(sx - 0.75, sy - 0.75, 1.5, 1.5);
        }
    }
}

function paintSketch() {
    const next = nextCorner(), line = pts => {
        ctx.beginPath();
        pts.map(toScreen).forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.stroke();
    };
    ctx.strokeStyle = "#2c6a4c";
    ctx.lineWidth = 2.5;
    ctx.lineJoin = "round";
    line(points);
    if (next && points.length) {
        ctx.setLineDash([6, 5]);
        line([points[points.length - 1], next]);
        ctx.setLineDash([]);
    }
    points.forEach((p, i) => dot(p, i === 0 && points.length > 2 ? 7 : 4));
    if (next) dot(next, 4, true);
    if (showDimensions) points.slice(1).forEach((p, i) => pill(ctx, `${show(distance(points[i], p))} ${unit}`, toScreen([(p[0] + points[i][0]) / 2, (p[1] + points[i][1]) / 2])));
}

function dot(p, r, hollow) {
    const [x, y] = toScreen(p);
    ctx.beginPath();
    ctx.arc(x, y, r, 0, 7);
    ctx.fillStyle = hollow ? "white" : "#2c6a4c";
    ctx.fill();
    ctx.stroke();
}

function pill(c, text, [x, y]) {
    c.font = `500 12px ${PlanArt.FONT}`;
    c.textAlign = "center";
    c.textBaseline = "middle";
    const w = c.measureText(text).width + 14;
    c.fillStyle = "rgba(255, 255, 255, 0.94)";
    c.beginPath();
    c.roundRect(x - w / 2, y - 10, w, 20, 10);
    c.fill();
    c.fillStyle = "#1d2a24";
    c.fillText(text, x, y + 0.5);
}

const outward = i => {
    const a = points[i], b = points[(i + 1) % points.length], length = distance(a, b);
    return [(b[1] - a[1]) / length, -(b[0] - a[0]) / length];
};

function paintDimensions(c) {
    points.forEach((a, i) => {
        const b = points[(i + 1) % points.length], out = outward(i), text = `${show(distance(a, b))} ${unit}`;
        const mid = toScreen([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]), off = streets().includes(i) ? 6.75 * view.k : 16 + 16 * Math.abs(out[0]);
        pill(c, text, [mid[0] + out[0] * off, mid[1] - out[1] * off]);
    });
}

/** The part of the lot that can be built on, or null if it can't be drawn simply. */
function houseZone() {
    const front = outward(settings.front_edge), n = points.length;
    const sides = points.map((a, i) => {
        const out = outward(i), facing = out[0] * front[0] + out[1] * front[1], b = points[(i + 1) % n];
        const gap = i === settings.front_edge ? settings.setback_front : facing < -0.7 ? settings.setback_rear : settings.setback_side;
        return [[a[0] - out[0] * gap, a[1] - out[1] * gap], [b[0] - out[0] * gap, b[1] - out[1] * gap]];
    });
    const corners = sides.map(([c1, d1], i) => {
        const [a, b] = sides[(i + n - 1) % n], r = [b[0] - a[0], b[1] - a[1]], s = [d1[0] - c1[0], d1[1] - c1[1]], den = r[0] * s[1] - r[1] * s[0];
        const t = Math.abs(den) < 1e-9 ? 1 : ((c1[0] - a[0]) * s[1] - (c1[1] - a[1]) * s[0]) / den;
        return [a[0] + t * r[0], a[1] + t * r[1]];
    });
    return signedArea(corners) > 0 && corners.every(p => PlanArt.inside(p, points)) ? corners : null;
}

function paintZone(c, corners) {
    const n = corners.length;
    c.beginPath();
    corners.map(toScreen).forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
    c.closePath();
    c.fillStyle = "rgba(255, 255, 255, 0.45)";
    c.fill();
    c.setLineDash([7, 5]);
    c.strokeStyle = "#2c6a4c";
    c.lineWidth = 1.5;
    c.stroke();
    c.setLineDash([]);
    const centre = corners.reduce((s, p) => [s[0] + p[0] / n, s[1] + p[1] / n], [0, 0]);
    if (PlanArt.inside(centre, corners)) pill(c, "House goes here", toScreen(centre));
}

function sideAt(p) {
    const at = toLot(p);
    return points.findIndex((a, i) => {
        const b = points[(i + 1) % points.length], length = distance(a, b);
        const along = ((at[0] - a[0]) * (b[0] - a[0]) + (at[1] - a[1]) * (b[1] - a[1])) / length;
        const off = Math.abs((b[0] - a[0]) * (at[1] - a[1]) - (b[1] - a[1]) * (at[0] - a[0])) / length;
        return along > 0 && along < length && off * view.k < 14;
    });
}

// =====================================================
// MOUSE AND KEYBOARD
// =====================================================

const position = event => {
    const box = canvas.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
};

let drag = null;
canvas.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    document.activeElement?.blur();
    pointer = position(event);
    if (drawing) return addCorner(nextCorner());
    if (closed) {
        drag = { from: pointer, x: view.x, y: view.y, moved: false };
        canvas.setPointerCapture(event.pointerId);
    }
});

canvas.addEventListener("pointermove", event => {
    pointer = position(event);
    if (drag) {
        const dx = pointer[0] - drag.from[0], dy = pointer[1] - drag.from[1];
        if (drag.moved || Math.hypot(dx, dy) > 5) {
            drag.moved = true;
            view.x = drag.x + dx;
            view.y = drag.y + dy;
            showRoomCard();
        }
    }
    updateReadout();
    redraw();
});

canvas.addEventListener("pointerup", () => {
    const click = drag && !drag.moved;
    drag = null;
    if (!click || busy) return;
    if (step === "plans" && option()) return selectRoom(roomAt(pointer));
    const side = step === "lot" ? sideAt(pointer) : -1;
    if (side >= 0) {
        settings.front_edge = side;
        if (settings.side_edge === side) settings.side_edge = -1;
        showLot();
        redraw();
    }
});

canvas.addEventListener("wheel", event => {
    event.preventDefault();
    if (!closed && !drawing) return;
    const at = position(event), world = toLot(at);
    view.k = Math.min(80, Math.max(0.5, view.k * Math.exp(-event.deltaY * 0.0015)));
    view.x = at[0] - world[0] * view.k;
    view.y = at[1] + world[1] * view.k;
    showRoomCard();
    redraw();
}, { passive: false });

function updateReadout() {
    const next = nextCorner(), box = $("dynamicInput");
    box.hidden = !next || !points.length;
    if (box.hidden) return;
    const start = points[points.length - 1];
    $("dynamicLength").textContent = `${show(distance(start, next), 2)} ${unit}`;
    $("dynamicAngle").textContent = `${angleOf(start, next).toFixed(1)}°`;
    box.style.left = `${Math.min(pointer[0] + 18, canvas.clientWidth - 150)}px`;
    box.style.top = `${Math.min(pointer[1] + 18, canvas.clientHeight - 40)}px`;
}

function setSnap(name) {
    snapMode = snapMode === name ? "Free" : name;
    $("snapSelect").value = snapMode;
    redraw();
}

document.addEventListener("keydown", event => {
    if (drawing && ["F8", "F10"].includes(event.key)) {
        event.preventDefault();
        return setSnap(event.key === "F8" ? "Ortho" : "Polar");
    }
    if (event.target.closest("input, select, textarea")) return;
    const key = event.key.toLowerCase();
    if ((event.ctrlKey || event.metaKey) && key === "z") {
        event.preventDefault();
        return drawing ? undoCorner() : undoChange();
    }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (key === "d") { showDimensions = !showDimensions; return redraw(); }
    if (key === "escape") {
        clearTyped();
        if (drawing) drawHint(), updateReadout();
        else selectRoom(null);
        return redraw();
    }
    if (step === "plans" && option() && key >= "1" && key <= String(option().floors.length) && option().floors.length > 1) {
        currentFloor = Number(key);
        selectRoom(null);
        return showPlans();
    }
    if (!drawing) return;
    const value = parseFloat(typed);
    if (key === "p") return setSnap(event.shiftKey ? "Perpendicular" : "Parallel");
    if (/^[0-9.-]$/.test(event.key)) typed += event.key;
    else if (key === "backspace") typed = typed.slice(0, -1);
    else if (key === "a" && Number.isFinite(value)) { lockedAngle = normal(value); typed = ""; }
    else if (key === "enter" && !event.target.closest("button")) {
        event.preventDefault();
        if (value > 0) { lockedLength = value * perUnit(); typed = ""; }
        else if (lockedLength !== null || lockedAngle !== null) addCorner(nextCorner());
    } else return;
    if (drawing) drawHint(), updateReadout();
    redraw();
});

// =====================================================
// START
// =====================================================

const CLICKS = {
    drawButton: startDrawing,
    undoButton: undoCorner,
    cancelButton: newLot,
    newLotButton: newLot,
    toHouse: () => goTo("house"),
    createButton: () => createPlans(),
    addButton: () => { addRoom($("addType").value); showHouse(); },
    moreButton: () => createPlans({ more: true }),
    imageButton: saveImage,
    dataButton: saveData,
    fitButton: fit,
};
for (const [id, action] of Object.entries(CLICKS)) $(id).addEventListener("click", action);

$("lotForm").addEventListener("submit", event => {
    event.preventDefault();
    const [w, d] = [$("lotWidth"), $("lotDepth")].map(el => Number(el.value) * perUnit());
    if (Math.min(w, d) < 10) return toast(`A lot needs to be at least ${show(10)} ${unit} wide and deep.`);
    if (Math.max(w, d) > 2000) return toast(`A lot can be up to ${show(2000, 0)} ${unit} wide or deep.`);
    startLot([[0, 0], [w, 0], [w, d], [0, d]]);
});
$("snapSelect").addEventListener("change", event => { snapMode = event.target.value; event.target.blur(); redraw(); });
$("exampleSelect").addEventListener("change", event => { openExample(event.target.value); event.target.value = ""; });
all("#steps button").forEach(b => b.addEventListener("click", () => goTo(b.dataset.step)));
all("#garagePicker button").forEach(b => b.addEventListener("click", () => {
    rooms = rooms.filter(r => !r.type.startsWith("garage"));
    if (b.dataset.garage) addRoom(b.dataset.garage);
    showHouse();
}));
all("#planPicker button").forEach(b => b.addEventListener("click", () => { settings.plan = b.dataset.plan; showHouse(); }));
all("#unitPicker button").forEach(b => b.addEventListener("click", () => {
    if (b.dataset.unit === unit) return;
    const lot = [$("lotWidth"), $("lotDepth")], feet = lot.map(el => Number(el.value) * perUnit());
    unit = b.dataset.unit;
    lot.forEach((el, i) => { el.value = show(feet[i]); });
    syncFields();
    refresh();
    if (step === "plans" && result) { showPlans(); showRoomCard(); }
}));
window.addEventListener("resize", () => { resize(); showRoomCard(); });

fetch("/api/setup").then(r => r.json()).then(data => {
    catalogue = data;
    $("exampleSelect").append(...data.examples.map(e => new Option(e.name, e.id)));
    $("addType").append(...data.types.map(t => new Option(t.label, t.id)));
    ["living", "dining", "kitchen", "primary", "ensuite", "bedroom", "bedroom", "bath", "laundry", "garage"].forEach(t => addRoom(t));
}).catch(() => toast("The planner isn't running. Start it with \"python server.py\", then reload this page."));

syncFields();
resize();
refresh();

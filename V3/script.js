"use strict";

// =====================================================
// STATE
// =====================================================

const $ = id => document.getElementById(id);
const canvas = $("canvas");
const ctx = canvas.getContext("2d");

const SNAP = 0.5;
const POLAR_STEP = 15;
const FEET_PER_METRE = 3.280839895;

const view = { scale: 40, x: 280, y: 0 };      // pixels per drawing unit, and screen position of 0,0
const scale = { value: 1, unit: "ft" };        // real length of one drawing unit

let points = [];
let shapeClosed = false;
let pointer = null;
let mode = "Free";                             // Free, Ortho, Polar, Parallel, Perpendicular
let dimensionsVisible = true;
let lockedLength = null;
let lockedAngle = null;
let numberBuffer = "";

let setup = { types: [], sizes: { M: 1 }, examples: [] };   // room catalogue from the planner
let rooms = [];                                // the room list being edited
let nextRoom = 0;
let result = null;                             // last planner response, with the settings it used
let current = 0;                               // selected option
let currentFloor = 1;
let selected = null;                           // selected room id
let swapFrom = null;                           // first room of a swap
let roomMessage = "";
let seed = 0;
let requestNumber = 0;

// =====================================================
// GEOMETRY
// =====================================================

const toScreen = p => ({ x: view.x + p.x * view.scale, y: view.y - p.y * view.scale });
const toWorld = p => ({ x: (p.x - view.x) / view.scale, y: (view.y - p.y) / view.scale });
const snap = v => Math.round(v / SNAP) * SNAP;
const distance = (a, b) => Math.hypot(b.x - a.x, b.y - a.y);
const normalizeAngle = a => ((a % 360) + 360) % 360;
const angleOf = (a, b) => normalizeAngle(Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI);
const last = () => points[points.length - 1];
const feetPerUnit = () => scale.value * (scale.unit === "m" ? FEET_PER_METRE : 1);

function angleDifference(a, b) {
    const d = Math.abs(normalizeAngle(a) - normalizeAngle(b));
    return d > 180 ? 360 - d : d;
}

function pointFromAngle(start, angle, length) {
    const r = angle * Math.PI / 180;
    return { x: start.x + length * Math.cos(r), y: start.y + length * Math.sin(r) };
}

function closestAngle(angle, options) {
    return options.reduce((best, a) => angleDifference(angle, a) < angleDifference(angle, best) ? a : best);
}

function signedArea() {
    return points.reduce((s, p, i) => {
        const q = points[(i + 1) % points.length];
        return s + (p.x * q.y - q.x * p.y) / 2;
    }, 0);
}

function plotArea() {
    return shapeClosed ? Math.abs(signedArea()) * scale.value ** 2 : 0;
}

function plotPerimeter() {
    if (!shapeClosed) return 0;
    return points.reduce((s, p, i) => s + distance(p, points[(i + 1) % points.length]), 0) * scale.value;
}

function orientation(a, b, c) {
    const v = (b.y - a.y) * (c.x - b.x) - (b.x - a.x) * (c.y - b.y);
    return Math.abs(v) < 1e-7 ? 0 : (v > 0 ? 1 : 2);
}

function onSegment(a, b, c) {
    const t = 1e-6;
    return b.x <= Math.max(a.x, c.x) + t && b.x >= Math.min(a.x, c.x) - t &&
           b.y <= Math.max(a.y, c.y) + t && b.y >= Math.min(a.y, c.y) - t;
}

function segmentsIntersect(p1, p2, q1, q2) {
    const o1 = orientation(p1, p2, q1), o2 = orientation(p1, p2, q2);
    const o3 = orientation(q1, q2, p1), o4 = orientation(q1, q2, p2);
    return (o1 !== o2 && o3 !== o4) ||
        (o1 === 0 && onSegment(p1, q1, p2)) || (o2 === 0 && onSegment(p1, q2, p2)) ||
        (o3 === 0 && onSegment(q1, p1, q2)) || (o4 === 0 && onSegment(q1, p2, q2));
}

function wouldIntersect(end, closing) {
    const start = last();
    for (let i = 0; i < points.length - 1; i++) {
        if (i === points.length - 2) continue;             // the previous side shares the start point
        if (closing && i === 0) continue;                  // the first side shares the end point
        if (segmentsIntersect(start, end, points[i], points[i + 1])) return true;
    }
    return false;
}

// =====================================================
// DRAWING THE PLOT
// =====================================================

function drawingAngle(start, target) {
    if (lockedAngle !== null) return lockedAngle;
    const angle = angleOf(start, target);
    if (mode === "Ortho") return closestAngle(angle, [0, 90, 180, 270]);
    if (mode === "Polar") return normalizeAngle(Math.round(angle / POLAR_STEP) * POLAR_STEP);
    if (points.length >= 2) {
        const reference = angleOf(points[points.length - 2], last());
        if (mode === "Parallel") return closestAngle(angle, [reference, normalizeAngle(reference + 180)]);
        if (mode === "Perpendicular") {
            return closestAngle(angle, [normalizeAngle(reference + 90), normalizeAngle(reference - 90)]);
        }
    }
    return angle;
}

function nearStart(p) {
    return points.length >= 3 && distance(p, points[0]) * view.scale < 12;
}

function previewPoint() {
    if (!pointer || !points.length || shapeClosed) return null;
    const start = last(), mouse = toWorld(pointer);
    if (lockedLength === null && lockedAngle === null && nearStart(mouse)) return { ...points[0] };
    const target = { x: snap(mouse.x), y: snap(mouse.y) };
    const length = lockedLength !== null ? lockedLength / scale.value : distance(start, target);
    return pointFromAngle(start, drawingAngle(start, lockedLength !== null ? mouse : target), length);
}

function addPoint(p) {
    if (!p || distance(last(), p) < 1e-9) return;
    // A typed line only closes the plot when it truly ends at P1.
    const typed = lockedLength !== null || lockedAngle !== null;
    const closes = points.length >= 3 && (typed ? distance(p, points[0]) < 0.05 : nearStart(p));
    if (wouldIntersect(closes ? points[0] : p, closes)) {
        return setStatus("⚠ Line rejected: it would cross another boundary.");
    }
    const length = distance(last(), p) * scale.value, angle = angleOf(last(), p);
    clearConstraints();
    if (closes) {
        shapeClosed = true;
        pointer = null;
        $("dynamicInput").style.display = "none";
        fillStreetLists();
        setStatus("✓ Plot closed successfully.");
    } else {
        points.push(p);
        setStatus(`Created ${length.toFixed(2)} ${scale.unit} @ ${angle.toFixed(2)}°`);
    }
    redraw();
}

function clearConstraints() {
    lockedLength = lockedAngle = null;
    numberBuffer = "";
}

function undoPoint() {
    if (!points.length) return;
    if (shapeClosed) shapeClosed = false;
    else points.pop();
    clearConstraints();
    clearLayout();
    setStatus("Last step removed.");
}

function clearDrawing() {
    points = [];
    shapeClosed = false;
    pointer = null;
    clearConstraints();
    clearLayout();
    $("dynamicInput").style.display = "none";
    setStatus("Click anywhere to create P1.");
}

function finishPlot() {
    if (points.length < 3) return setStatus("A plot requires at least 3 points.");
    if (!shapeClosed) return setStatus("Return to P1 to close the plot first.");
    setStatus(`✓ Plot complete | Area: ${plotArea().toFixed(2)} ${scale.unit}² | ` +
              `Perimeter: ${plotPerimeter().toFixed(2)} ${scale.unit}`);
    showPlanner(true);
}

// =====================================================
// INPUT
// =====================================================

function pointerPosition(event) {
    const rect = canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
}

canvas.addEventListener("pointermove", event => {
    pointer = pointerPosition(event);
    updateDynamicInput();
    redraw();
});

canvas.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    document.activeElement?.blur();
    pointer = pointerPosition(event);
    if (shapeClosed) {
        if (layout()) selectRoom(roomAt(pointer));
        return;
    }
    if (!points.length) {
        const p = toWorld(pointer);
        points.push({ x: snap(p.x), y: snap(p.y) });
        setStatus("P1 created. Move the pointer to draw the first boundary.");
        redraw();
    } else {
        addPoint(previewPoint());
    }
});

canvas.addEventListener("wheel", event => {
    event.preventDefault();
    const at = pointerPosition(event), world = toWorld(at);
    view.scale = Math.min(400, Math.max(0.5, view.scale * Math.exp(-event.deltaY * 0.0015)));
    view.x = at.x - world.x * view.scale;
    view.y = at.y + world.y * view.scale;
    redraw();
}, { passive: false });

function setMode(name) {
    mode = mode === name ? "Free" : name;
    for (const m of ["Ortho", "Polar", "Parallel", "Perpendicular"]) {
        $(m.toLowerCase() + "Button").classList.toggle("active", mode === m);
    }
    setStatus(mode === "Free" ? `${name} OFF.` : `${name} ON.`);
    redraw();
}

function toggleDimensions() {
    dimensionsVisible = !dimensionsVisible;
    $("dimensionButton").textContent = `Dimensions: ${dimensionsVisible ? "ON" : "OFF"}`;
    redraw();
}

document.addEventListener("keydown", event => {
    if (event.key === "F8" || event.key === "F10") {
        event.preventDefault();
        return setMode(event.key === "F8" ? "Ortho" : "Polar");
    }
    // Leave typing in the planner and scale boxes alone.
    if (event.target.closest("input, select, button") || event.ctrlKey || event.metaKey || event.altKey) return;

    const key = event.key.toLowerCase();
    if (key === "d") return toggleDimensions();
    if (key === "p") return setMode(event.shiftKey ? "Perpendicular" : "Parallel");
    if (key === "escape") {
        clearConstraints();
        if (layout()) selectRoom(null);
        return redraw();
    }
    if (shapeClosed) {
        if (layout() && key >= "1" && key <= String(layout().floors.length)) showFloor(Number(key));
        return;
    }
    if (/^[0-9.-]$/.test(event.key)) {
        numberBuffer += event.key;
        setStatus(`Typing: ${numberBuffer}  (Enter = length, A = angle)`);
        return;
    }
    const value = parseFloat(numberBuffer);
    if (key === "a" && Number.isFinite(value)) {
        lockedAngle = normalizeAngle(value);
        numberBuffer = "";
        setStatus(`Exact angle locked at ${lockedAngle.toFixed(2)}°. Press Enter to create.`);
    } else if (key === "enter") {
        event.preventDefault();
        if (value > 0) {
            lockedLength = value;
            numberBuffer = "";
            setStatus(`Length locked at ${value} ${scale.unit}. Type an angle then A, or press Enter to create.`);
        } else if (lockedLength !== null || lockedAngle !== null) {
            addPoint(previewPoint());
        }
    }
    updateDynamicInput();
    redraw();
});

function updateDynamicInput() {
    const box = $("dynamicInput"), p = previewPoint();
    box.style.display = p ? "block" : "none";
    if (!p) return;
    $("dynamicLength").textContent = `${(distance(last(), p) * scale.value).toFixed(2)} ${scale.unit}`;
    $("dynamicAngle").textContent = `${angleOf(last(), p).toFixed(2)}°`;
    $("dynamicMode").textContent = modeText();
    box.style.left = Math.min(pointer.x + 18, canvas.clientWidth - 170) + "px";
    box.style.top = Math.min(pointer.y + 18, canvas.clientHeight - 80) + "px";
}

function modeText() {
    if (lockedLength !== null && lockedAngle !== null) return "Exact length + angle";
    if (lockedLength !== null) return "Exact length";
    if (lockedAngle !== null) return "Exact angle";
    return mode;
}

function updateScale() {
    const value = parseFloat($("scaleInput").value);
    scale.value = value > 0 ? value : 1;
    $("scaleInput").value = scale.value;
    scale.unit = $("unitSelect").value;
    clearLayout();                               // the plot's real size has changed
    if (shapeClosed) fillStreetLists();
    redraw();
}

function setStatus(message) {
    $("status").textContent = message;
    updateInformation();
}

function updateInformation() {
    $("scaleDisplay").textContent = `1 unit = ${scale.value} ${scale.unit}`;
    $("pointCount").textContent = points.length;
    $("segmentCount").textContent = shapeClosed ? points.length : Math.max(0, points.length - 1);
    $("areaValue").textContent = `${plotArea().toFixed(2)} ${scale.unit}²`;
    $("perimeterValue").textContent = `${plotPerimeter().toFixed(2)} ${scale.unit}`;
    $("modeInfo").textContent = modeText();
    const at = pointer && toWorld(pointer), p = previewPoint();
    $("cursorInfo").textContent = at ? `${(at.x * scale.value).toFixed(1)}, ${(at.y * scale.value).toFixed(1)}` : "—";
    $("lineInfo").textContent = p
        ? `${(distance(last(), p) * scale.value).toFixed(2)} ${scale.unit} @ ${angleOf(last(), p).toFixed(2)}°` : "—";
}

// =====================================================
// PLANNER: SETUP
// =====================================================

const FIELDS = [...document.querySelectorAll("[id^='p-']")];
const fieldName = el => el.id.slice(2);
const typeOf = id => setup.types.find(t => t.id === id) || { label: "Staircase", group: "core", area: 80 };

function showPlanner(visible) {
    $("plannerPanel").hidden = !visible;
    $("tutorial").hidden = visible;
    if (visible && shapeClosed) fillStreetLists();
    if (visible) showRooms();
    fitView();
}

function showTab(name) {
    $("setupView").hidden = name !== "setup";
    $("resultView").hidden = name !== "result";
    $("setupTab").classList.toggle("active", name === "setup");
    $("resultTab").classList.toggle("active", name === "result");
    $("plannerPanel").scrollTop = 0;
}

function fillStreetLists() {
    const sides = points.map((p, i) => {
        const j = (i + 1) % points.length;
        const length = (distance(p, points[j]) * scale.value).toFixed(1);
        return new Option(`P${i + 1}–P${j + 1} (${length} ${scale.unit})`, i);
    });
    const front = $("p-front_edge"), side = $("p-side_edge");
    const keep = [front.value, side.value];
    front.replaceChildren(...sides.map(o => o.cloneNode(true)));
    side.replaceChildren(new Option("None", -1), ...sides);
    front.value = keep[0] && keep[0] < points.length ? keep[0] : 0;
    side.value = keep[1] && keep[1] < points.length ? keep[1] : -1;
}

function addRoom(type, size = "M") {
    nextRoom++;
    rooms.push({ id: `r${nextRoom}`, type, name: "", size, floor: 0, scale: 1 });
}

/** The editable room list. */
function showRooms() {
    const floors = Number($("p-floors").value) || 1;
    $("roomList").replaceChildren(...rooms.map(room => {
        const row = element(["div", floors > 1 ? "roomRow floors" : "roomRow", [["span", "swatch", ""]]]);
        row.firstChild.style.background = COLORS[room.type] || COLORS.other;

        const name = document.createElement("input");
        name.value = room.name;
        name.placeholder = typeOf(room.type).label;
        name.maxLength = 40;
        name.setAttribute("aria-label", `Name of ${typeOf(room.type).label}`);
        name.onchange = () => { room.name = name.value.trim(); };

        const size = document.createElement("select");
        size.append(...Object.keys(setup.sizes).map(s => new Option(s, s)));
        size.value = room.size;
        size.setAttribute("aria-label", "Size");
        size.onchange = () => { room.size = size.value; room.scale = 1; showTotal(); };
        row.append(name, size);

        if (floors > 1) {
            const floor = document.createElement("select");
            floor.append(new Option("Auto", 0), ...Array.from({ length: floors }, (_, i) => new Option(`Fl. ${i + 1}`, i + 1)));
            if (room.floor > floors) room.floor = 0;
            floor.value = room.floor;
            floor.setAttribute("aria-label", "Floor");
            floor.onchange = () => { room.floor = Number(floor.value); };
            row.append(floor);
        }
        const remove = element(["button", "", "✕"]);
        remove.setAttribute("aria-label", "Remove room");
        remove.onclick = () => { rooms = rooms.filter(r => r !== room); showRooms(); };
        row.append(remove);
        return row;
    }));
    showTotal();
}

function showTotal() {
    const area = rooms.reduce((sum, r) => sum + typeOf(r.type).area * setup.sizes[r.size], 0);
    $("roomTotal").textContent = `(${rooms.length}, about ${Math.round(area / 10) * 10} sq ft in comfortable sizes)`;
}

function readConfig(list = rooms) {
    const config = Object.fromEntries(FIELDS.map(el => [fieldName(el),
        el.type === "checkbox" ? el.checked : el.id === "p-plan" ? el.value : Number(el.value)]));
    return { ...config, rooms: list };
}

function loadExample(id) {
    const example = setup.examples.find(e => e.id === id);
    if (!example) return;
    clearDrawing();
    $("scaleInput").value = 1;
    $("unitSelect").value = "ft";
    Object.assign(scale, { value: 1, unit: "ft" });
    points = example.points.map(([x, y]) => ({ x, y }));
    shapeClosed = true;
    fillStreetLists();
    for (const el of FIELDS) {
        const value = example.config[fieldName(el)];
        if (el.type === "checkbox") el.checked = value;
        else el.value = value;
    }
    rooms = [];
    example.config.rooms.forEach(r => addRoom(r.type, r.size));
    showRooms();
    fitView();
    generateLayouts();
}

// =====================================================
// PLANNER: RESULTS
// =====================================================

const layout = () => result?.options?.[current];
const plotInFeet = () => points.map(p => [p.x * feetPerUnit(), p.y * feetPerUnit()]);

async function ask(path, body) {
    const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ points: plotInFeet(), ...body }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
}

function explain(error) {
    return error instanceof TypeError || error instanceof SyntaxError
        ? "The Python planner is not running. Start it with \"python server.py\" and open http://127.0.0.1:8000."
        : error.message;
}

async function generateLayouts({ force = false, more = false } = {}) {
    if (!shapeClosed) return setStatus("Close the plot first, or load an example.");
    if (!rooms.length) return setStatus("Add at least one room.");
    seed = more ? seed + 1 : 0;
    const mine = ++requestNumber;
    const config = JSON.parse(JSON.stringify(readConfig()));
    clearLayout(true);
    showTab("result");
    setBusy(true);
    summary(["p", "", "Trying thousands of arrangements… This usually takes about 5 seconds, or up to 30 for difficult plots."]);
    try {
        const data = await ask("/api/generate", { config, force, seed });
        if (mine !== requestNumber) return;                // a newer request or a clear replaced this one
        result = { ...data, config };
        current = 0;
        showResult();
    } catch (error) {
        if (mine !== requestNumber) return;
        summary(["p", "headline warning", explain(error)]);
        setStatus("⚠ No layout was generated.");
    } finally {
        if (mine === requestNumber) setBusy(false);
    }
    redraw();
}

/** Change one option: a new room list, or two rooms to swap. */
async function changeLayout(change, { list, swap } = {}) {
    const option = layout(), mine = ++requestNumber;
    if (!option || result.status !== "ok") return;
    const config = { ...result.config, rooms: list || option.rooms || result.config.rooms };
    setBusy(true);
    setStatus("Working on the change…");
    try {
        const data = await ask("/api/edit", { config, plan: option.plan, partial: option.partial, swap });
        if (mine !== requestNumber) return;
        if (data.status !== "ok") {
            roomMessage = data.reason;
            setStatus("⚠ The change was not made.");
        } else {
            const [updated] = data.options;
            updated.rooms = config.rooms;
            updated.before = option;                       // for Undo
            updated.advice = data.advice;
            result.options[current] = updated;
            roomMessage = data.moved ? `${change} Other rooms moved to make it work.` : change;
            if (!config.rooms.some(r => r.id === selected)) selected = null;
            setStatus(`✓ ${change}`);
        }
        showOption();
    } catch (error) {
        if (mine !== requestNumber) return;
        roomMessage = explain(error);
        showOption();
    } finally {
        if (mine === requestNumber) setBusy(false);
    }
}

function setBusy(busy) {
    for (const button of $("plannerPanel").querySelectorAll(".sticky button, #roomCard button")) button.disabled = busy;
    $("optionStrip").classList.toggle("busy", busy);
}

function clearLayout(keepSummary = false) {
    if (!keepSummary) requestNumber++;
    result = selected = swapFrom = null;
    roomMessage = "";
    current = 0;
    currentFloor = 1;
    $("floorButtons").replaceChildren();
    $("roomCard").hidden = $("exportButtons").hidden = $("optionStrip").hidden = $("regenerateButton").hidden = true;
    if (!keepSummary) {
        setBusy(false);
        summary(["p", "", "Close a plot or load an example, list the rooms you want, then generate layouts."]);
    }
    redraw();
}

/** Build elements from [tag, class, content] where content is text or a list of children. */
function element([tag, className, content]) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (Array.isArray(content)) el.append(...content.map(element));
    else el.textContent = content;
    return el;
}

function summary(...parts) {
    $("planSummary").replaceChildren(...parts.map(element));
}

const table = (head, rows) => ["table", "", [
    ["tr", "", head.map(h => ["th", "", h])], ...rows.map(r => ["tr", "", r.map(c => ["td", "", String(c)])])]];

function showResult() {
    if (result.status === "infeasible") return showInfeasible(result.report);
    if (!result.options) {
        summary(["p", "headline warning", result.report.message]);
        return setStatus("⚠ No layout was generated.");
    }
    $("regenerateButton").hidden = result.status !== "ok";
    showOption();
    fitView();
    setStatus(result.status === "ok"
        ? `✓ ${result.options.length} option${result.options.length > 1 ? "s" : ""} found. Click a room to change it.`
        : "⚠ Non-compliant layout generated.");
}

/** Everything that depends on which option is selected. */
function showOption() {
    const option = layout();
    const failed = option.checks.filter(c => !c.passed);
    const compliant = result.status === "ok" && !failed.length;
    const { stats } = option;
    const gardens = result.config.front_garden_depth || result.config.backyard_width;
    const parts = [
        ["p", `headline ${compliant ? "good" : "warning"}`, compliant ? "✓ Follows every rule."
            : result.status === "ok" ? "⚠ Some rules are not met." : "⚠ NON-COMPLIANT layout: it does not meet the requirements."],
        ["p", "", `House: ${Math.round(stats.ground)} sq ft on the ground floor` +
            (option.floors.length > 1 ? `, ${Math.round(stats.total)} sq ft in total` : "") +
            `. It covers ${Math.round(stats.coverage)}% of the buildable area` + (gardens ? ", next to the gardens you asked for." : ".")],
        ...(option.advice || result.advice || []).map((a, i) => ["div", "advice", [["p", "", a.text],
            ...(a.add?.length && result.status === "ok" ? [["div", "planButtons",
                a.add.map(t => ["button", `add-${t}`, `+ ${typeOf(t).label}`])]] : [])]]),
    ];
    if (result.deviations?.length) {
        parts.push(table(["Space", "Problem", "Required", "Actual"],
            result.deviations.map(d => [d.space, d.problem, d.required, d.actual])));
    }
    parts.push(["p", "headline", `Rules met: ${option.checks.length - failed.length} of ${option.checks.length}`]);
    parts.push(["ul", "", option.checks.map(c => ["li", c.passed ? "good" : "warning",
        `${c.passed ? "✓" : "✗"} ${c.label}${c.passed ? "" : `: ${c.detail}`}`])]);
    summary(...parts);
    for (const button of $("planSummary").querySelectorAll("[class^='add-']")) {
        button.onclick = () => { addRoom(button.className.slice(4)); showRooms(); generateLayouts(); };
    }

    if (currentFloor > option.floors.length) currentFloor = 1;
    $("floorButtons").replaceChildren(...(option.floors.length > 1 ? option.floors : []).map(f => {
        const button = element(["button", f.floor === currentFloor ? "active" : "", `Floor ${f.floor}`]);
        button.onclick = () => showFloor(f.floor);
        return button;
    }));
    $("exportButtons").hidden = false;
    showRoomCard();
    showStrip();
    redraw();
}

function showStrip() {
    const strip = $("optionStrip");
    strip.hidden = result.options.length < 2;
    strip.replaceChildren(...result.options.map((option, i) => {
        const button = element(["button", i === current ? "active" : "", ""]);
        const small = document.createElement("canvas");
        small.width = small.height = 168;
        drawThumbnail(small, option);
        button.append(small, `Option ${i + 1}`);
        button.setAttribute("aria-label", `Show option ${i + 1}`);
        button.onclick = () => { current = i; selected = swapFrom = null; roomMessage = ""; showOption(); };
        return button;
    }));
}

function showInfeasible(report) {
    summary(
        ["p", "headline warning", report.message],
        ["p", "", `Buildable footprint: ${report.footprint}, ${report.per_floor} sq ft per floor, ` +
                  `${report.available} sq ft over ${report.floors} floor${report.floors > 1 ? "s" : ""}.`],
        table(["Space", "No.", "Minimum", "Sq ft"], [
            ...report.spaces.map(s => [s.label, s.count, s.minimum, s.area]),
            ["Total", report.space_count, "", report.required]]),
        ["ul", "", report.constraints.map(c => ["li", "", c])],
        ["p", "headline", report.recommendations.length ? "What you can change" : "No tested change solves this."],
        ["ul", "", report.recommendations.map(r => ["li", "", `${r.text} ${r.note}`])],
        ["p", "headline", report.question],
        ["div", "planButtons", [["button", "answerNo", "No, stop"], ["button", "answerYes primaryPlan", "Yes, continue"]]],
    );
    const box = $("planSummary");
    box.querySelector(".answerYes").onclick = () => generateLayouts({ force: true });
    box.querySelector(".answerNo").onclick = event => {
        event.target.parentElement.replaceWith(element(["p", "headline", "Stopped. No layout was generated."]));
    };
    setStatus("⚠ These rooms do not fit. No layout was generated.");
}

function showFloor(n) {
    currentFloor = n;
    selected = swapFrom = null;
    showOption();
}

// =====================================================
// CHANGING A ROOM
// =====================================================

function findRoom(id) {
    return layout()?.floors.flatMap(f => f.rooms).find(r => r.id === id);
}

function roomAt(screen) {
    const world = toWorld(screen), k = feetPerUnit(), p = [world.x * k, world.y * k];
    const floor = layout()?.floors.find(f => f.floor === currentFloor);
    return floor?.rooms.find(r => {
        let inside = false;
        r.polygon.forEach((a, i) => {
            const b = r.polygon[(i + 1) % r.polygon.length];
            if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]) inside = !inside;
        });
        return inside;
    });
}

function selectRoom(room) {
    if (swapFrom && room && room.id !== swapFrom && room.type !== "stairs") {
        const pair = [swapFrom, room.id], names = pair.map(id => findRoom(id).label);
        swapFrom = null;
        return changeLayout(`Swapped ${names[0]} and ${names[1]}.`, { swap: pair });
    }
    swapFrom = null;
    roomMessage = "";
    selected = room ? room.id : null;
    if (room) showTab("result");
    showRoomCard();
    redraw();
}

function showRoomCard() {
    const card = $("roomCard"), room = selected && findRoom(selected), option = layout();
    const parts = [];
    if (roomMessage) parts.push(["p", "headline", roomMessage]);
    if (room) {
        parts.push(["p", "", `${room.label}: ${Math.round(room.area)} sq ft` +
            (room.regular ? ` (${room.width.toFixed(1)} × ${room.depth.toFixed(1)} ft)` : "")]);
        if (swapFrom) parts.push(["p", "headline", "Now click the room to swap it with."]);
        else if (room.type !== "stairs" && result.status === "ok") {
            parts.push(["div", "planButtons", [["button", "do-bigger", "Bigger"], ["button", "do-smaller", "Smaller"],
                ["button", "do-swap", "Swap with…"], ["button", "do-remove", "Remove"]]]);
        }
    }
    if (option?.before) parts.push(["div", "planButtons", [["button", "do-undo", "Undo last change"]]]);
    card.hidden = !parts.length;
    card.replaceChildren(...parts.map(element));
    const on = (name, action) => { const b = card.querySelector(`.do-${name}`); if (b) b.onclick = action; };
    const resized = factor => (option.rooms || result.config.rooms).map(r => r.id === room.id
        ? { ...r, scale: Math.min(4, Math.max(0.25, (r.scale || 1) * factor)) } : r);
    on("bigger", () => changeLayout(`Made ${room.label} bigger.`, { list: resized(1.25) }));
    on("smaller", () => changeLayout(`Made ${room.label} smaller.`, { list: resized(0.8) }));
    on("remove", () => {
        // rooms entered only through this one go with it
        const gone = new Set([room.id, ...option.floors.flatMap(f => f.rooms).filter(r => r.host === room.id).map(r => r.id)]);
        changeLayout(`Removed ${room.label}.`, { list: (option.rooms || result.config.rooms).filter(r => !gone.has(r.id)) });
    });
    on("swap", () => { swapFrom = room.id; roomMessage = ""; showRoomCard(); });
    on("undo", () => {
        result.options[current] = option.before;
        roomMessage = "Change undone.";
        showOption();
    });
}

function save(name, url) {
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    if (url.startsWith("blob:")) setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function exportLayout() {
    const { before, plan, cost, ...data } = layout();
    save("house-layout.json", URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })));
}

// =====================================================
// RENDERING
// =====================================================

const COLORS = {
    living: "#dbeafe", family: "#dbeafe", dining: "#cffafe", kitchen: "#fef3c7", pantry: "#fde68a",
    primary: "#fbcfe8", bedroom: "#fde2e4", guest: "#fde2e4", closet: "#f5e1ee",
    bath: "#c7d2fe", ensuite: "#c7d2fe", powder: "#c7d2fe", laundry: "#e0e7ff", mudroom: "#e7e5e4",
    storage: "#e7e5e4", utility: "#e7e5e4", garage: "#d6d3d1", garage2: "#d6d3d1", stairs: "#ede9fe",
    courtyard: "#bbf7d0", patio: "#d9f99d", corridor: "#faf7ff", other: "#ecfccb",
};
const SITE_COLORS = { front_garden: "#dcfce7", backyard: "#dcfce7", driveway: "#e7e5e4", walkway: "#e7e5e4" };
const SITE_LABELS = { front_garden: "Front Garden", backyard: "Backyard", driveway: "Driveway" };

function resizeCanvas() {
    const ratio = window.devicePixelRatio || 1, first = !canvas.dataset.ready;
    canvas.width = canvas.clientWidth * ratio;
    canvas.height = canvas.clientHeight * ratio;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    canvas.dataset.ready = "1";
    if (first) view.y = canvas.clientHeight - 60;
    if (shapeClosed) fitView();
    else redraw();
}

function fitView() {
    if (!points.length || !shapeClosed) return redraw();
    const xs = points.map(p => p.x), ys = points.map(p => p.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const wide = canvas.clientWidth > 850;
    const left = wide ? 275 : 30, right = wide ? 385 : 30, margin = 45;
    const strip = $("optionStrip").hidden ? 0 : 120;
    const w = Math.max(100, canvas.clientWidth - left - right), h = Math.max(100, canvas.clientHeight - 2 * margin - strip);
    view.scale = Math.min(w / (x1 - x0), h / (y1 - y0));
    view.x = left + (w - (x1 - x0) * view.scale) / 2 - x0 * view.scale;
    view.y = margin + (h + (y1 - y0) * view.scale) / 2 + y0 * view.scale;
    redraw();
}

function drawGrid() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    // Keep grid lines at least 14 px apart at any zoom.
    const step = [0.5, 1, 5, 10, 50, 100, 500].find(s => s * view.scale >= 14) || 1000;
    ctx.lineWidth = 1;
    for (const [axis, size] of [["x", w], ["y", h]]) {
        const a = toWorld({ x: 0, y: h })[axis], b = toWorld({ x: w, y: 0 })[axis];
        for (let i = Math.ceil(a / step); i * step <= b; i++) {
            const at = toScreen({ x: i * step, y: i * step })[axis];
            ctx.strokeStyle = i === 0 ? "#888" : step >= 1 && i % (step === 5 || step === 50 || step === 500 ? 2 : 5) === 0 ? "#dcdcdc" : "#f0f0f0";
            ctx.beginPath();
            if (axis === "x") { ctx.moveTo(at, 0); ctx.lineTo(at, h); }
            else { ctx.moveTo(0, at); ctx.lineTo(w, at); }
            ctx.stroke();
        }
    }
}

function tracePath(pts, close = true) {
    ctx.beginPath();
    pts.forEach((p, i) => {
        const s = toScreen(p);
        if (i) ctx.lineTo(s.x, s.y);
        else ctx.moveTo(s.x, s.y);
    });
    if (close) ctx.closePath();
}

function label(text, at, { font = "bold 11px Arial", color = "#111", background = null } = {}) {
    ctx.font = font;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    if (background) {
        const w = ctx.measureText(text).width + 10;
        ctx.fillStyle = background;
        ctx.fillRect(at.x - w / 2, at.y - 9, w, 18);
    }
    ctx.fillStyle = color;
    ctx.fillText(text, at.x, at.y);
}

function drawPlot() {
    if (!points.length) return;
    tracePath(points, shapeClosed);
    if (shapeClosed && !layout()) {
        ctx.fillStyle = "rgba(23, 105, 224, 0.08)";
        ctx.fill();
    }
    ctx.strokeStyle = "#1769e0";
    ctx.lineWidth = 2.5;
    ctx.stroke();
    const cx = points.reduce((s, p) => s + p.x, 0) / points.length, cy = points.reduce((s, p) => s + p.y, 0) / points.length;
    points.forEach((p, i) => {
        const s = toScreen(p);
        ctx.beginPath();
        ctx.arc(s.x, s.y, i ? 4 : 6, 0, Math.PI * 2);
        ctx.fillStyle = i ? "#1769e0" : "#18a558";
        ctx.fill();
        const out = shapeClosed ? Math.atan2(-(p.y - cy), p.x - cx) : -0.8;
        label(`P${i + 1}`, { x: s.x + 17 * Math.cos(out), y: s.y + 17 * Math.sin(out) });
    });
    if (!dimensionsVisible) return;
    const count = shapeClosed ? points.length : points.length - 1;
    for (let i = 0; i < count; i++) {
        const a = points[i], b = points[(i + 1) % points.length];
        const mid = toScreen({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
        const text = layout() ? `${(distance(a, b) * scale.value).toFixed(2)} ${scale.unit}`
            : `${(distance(a, b) * scale.value).toFixed(2)} ${scale.unit} | ${angleOf(a, b).toFixed(1)}°`;
        if (shapeClosed) {                         // sit just outside the plot
            const turn = signedArea() > 0 ? 1 : -1, length = distance(a, b);
            const nx = turn * (b.y - a.y) / length, ny = turn * (b.x - a.x) / length;
            ctx.font = "bold 11px Arial";
            const reach = 8 + Math.abs(nx) * ctx.measureText(text).width / 2 + Math.abs(ny) * 8;
            mid.x += nx * reach;
            mid.y += ny * reach;
        }
        label(text, mid, { background: "rgba(255,255,255,0.94)" });
    }
}

function drawPreview() {
    const p = previewPoint();
    if (!p) return;
    const locked = lockedLength !== null || lockedAngle !== null, s = toScreen(p);
    ctx.save();
    tracePath([last(), p], false);
    ctx.strokeStyle = locked ? "#f59e0b" : "#777";
    ctx.lineWidth = 2;
    ctx.setLineDash([7, 5]);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(s.x, s.y, 6, 0, Math.PI * 2);
    ctx.strokeStyle = locked ? "#f59e0b" : "#1769e0";
    ctx.stroke();
    ctx.restore();
}

/** Room label that shrinks or drops the size line to stay inside its room. */
function spaceLabel(at, w, h, name, size) {
    const fit = (text, px, weight) => {
        for (; px >= 7; px--) {
            ctx.font = `${weight} ${px}px Arial`;
            if (ctx.measureText(text).width <= w - 6) return ctx.font;
        }
        return null;
    };
    const lines = fit(name, 11, "bold") ? [name] : name.split(" ");
    const fonts = lines.map(l => fit(l, 11, "bold"));
    if (fonts.includes(null) || h < lines.length * 11) return;
    const sizeFont = size && h >= lines.length * 11 + 15 && fit(size, 10, "normal");
    const top = at.y - (lines.length - 1) * 6 - (sizeFont ? 6 : 0);
    lines.forEach((l, i) => label(l, { x: at.x, y: top + i * 12 }, { font: fonts[i] }));
    if (sizeFont) label(size, { x: at.x, y: top + lines.length * 12 + 1 }, { font: sizeFont, color: "#374151" });
}

function screenBox(pts) {
    const s = pts.map(toScreen), xs = s.map(p => p.x), ys = s.map(p => p.y);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    return { w: x1 - x0, h: y1 - y0, at: { x: (x0 + x1) / 2, y: (y0 + y1) / 2 } };
}

const localPoint = ([x, y]) => ({ x: x / feetPerUnit(), y: y / feetPerUnit() });
const localShape = poly => poly.map(localPoint);
const shown = feet => (scale.unit === "m" ? feet / FEET_PER_METRE : feet).toFixed(1);
const shownArea = feet => Math.round(scale.unit === "m" ? feet / FEET_PER_METRE ** 2 : feet);

function fillShape(poly, color) {
    tracePath(localShape(poly));
    ctx.fillStyle = color;
    ctx.fill();
}

function drawLayout() {
    const option = layout();
    if (!option) return;
    fillShape(option.plot, "#f0fdf4");
    for (const [kind, value] of Object.entries(option.site)) {
        const shapes = Array.isArray(value[0][0]) ? value : [value];
        shapes.forEach(poly => fillShape(poly, SITE_COLORS[kind]));
        const box = screenBox(localShape(shapes[0]));
        if (SITE_LABELS[kind]) spaceLabel(box.at, box.w, box.h, SITE_LABELS[kind], "");
    }

    ctx.save();
    tracePath(localShape(option.buildable.polygon));
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = "#16a34a";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.restore();

    const floor = option.floors.find(f => f.floor === currentFloor);
    const spaces = [...floor.corridors, ...floor.rooms];
    const byId = Object.fromEntries(spaces.map(r => [r.id, r]));
    ctx.strokeStyle = "#374151";
    ctx.lineWidth = 1;
    for (const poly of floor.footprint) {
        fillShape(poly, "#374151");
        ctx.stroke();
    }
    for (const room of spaces) {
        fillShape(room.polygon, COLORS[room.type] || COLORS.other);
        ctx.strokeStyle = "#374151";
        ctx.lineWidth = 1;
        ctx.stroke();                              // keeps rooms distinct when walls have no thickness
        if (room.type === "stairs") drawTreads(room);
    }
    const chosen = selected && byId[selected];
    if (chosen) {
        tracePath(localShape(chosen.polygon));
        ctx.strokeStyle = "#1769e0";
        ctx.lineWidth = 3;
        ctx.stroke();
    }
    floor.windows.forEach(drawWindow);
    floor.doors.forEach(d => drawDoor(d, byId));
    const pixels = view.scale / feetPerUnit();
    for (const room of spaces) {
        const size = room.regular ? `${shown(room.width)} × ${shown(room.depth)} ${scale.unit}` : `${shownArea(room.area)} ${scale.unit}²`;
        spaceLabel(toScreen(localPoint(room.label_at)), room.width * pixels, room.depth * pixels, room.label, size);
    }
    if (result.status === "non_compliant") {
        label("NON-COMPLIANT LAYOUT", { x: screenBox(localShape(option.plot)).at.x, y: 16 },
              { font: "bold 13px Arial", color: "white", background: "#b91c1c" });
    }
}

const wallPixels = () => Math.max(3, result.config.wall / feetPerUnit() * view.scale + 1);

function drawWindow(ends) {
    const [a, b] = ends.map(p => toScreen(localPoint(p)));
    const wall = wallPixels();
    for (const [width, color] of [[wall, "white"], [Math.max(1.5, wall * 0.35), "#38bdf8"]]) {
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.lineWidth = width;
        ctx.strokeStyle = color;
        ctx.stroke();
    }
}

function drawTreads(room) {
    const s = localShape(room.polygon).map(toScreen), box = screenBox(localShape(room.polygon));
    const upright = box.h >= box.w, n = 10;
    ctx.save();
    ctx.beginPath();
    s.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
    ctx.clip();
    ctx.strokeStyle = "#c4b5fd";
    for (let i = 1; i < n; i++) {
        const x = box.at.x - box.w / 2 + box.w * i / n, y = box.at.y - box.h / 2 + box.h * i / n;
        ctx.beginPath();
        if (upright) { ctx.moveTo(box.at.x - box.w / 2, y); ctx.lineTo(box.at.x + box.w / 2, y); }
        else { ctx.moveTo(x, box.at.y - box.h / 2); ctx.lineTo(x, box.at.y + box.h / 2); }
        ctx.stroke();
    }
    ctx.restore();
}

/** A gap in the wall, plus a door leaf with its swing for hinged doors. */
function drawDoor(door, byId) {
    const [a, b] = [door.a, door.b].map(p => toScreen(localPoint(p)));
    const hinged = ["door", "garage_house", "main_entrance", "back"].includes(door.kind);
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.lineWidth = wallPixels() + 1;
    ctx.strokeStyle = door.kind === "garage_vehicle" ? "#a8a29e" : "white";
    ctx.stroke();
    if (!hinged) return;
    const room = byId[door.to === "outside" ? door.from : door.to];
    const into = toScreen(localPoint(room.label_at));
    const length = Math.hypot(b.x - a.x, b.y - a.y);
    let nx = -(b.y - a.y) / length, ny = (b.x - a.x) / length;
    if (nx * (into.x - a.x) + ny * (into.y - a.y) < 0) { nx = -nx; ny = -ny; }
    // hinge on the side nearer a side wall, so the door opens against it
    const [hinge, tip] = Math.hypot(a.x - into.x, a.y - into.y) >= Math.hypot(b.x - into.x, b.y - into.y) ? [a, b] : [b, a];
    const outside = door.to === "outside";
    ctx.strokeStyle = outside ? "#dc2626" : "#6b7280";
    ctx.lineWidth = outside ? 2 : 1;
    const open = Math.atan2(ny, nx), shut = Math.atan2(tip.y - hinge.y, tip.x - hinge.x);
    ctx.beginPath();
    ctx.moveTo(hinge.x, hinge.y);
    ctx.lineTo(hinge.x + nx * length, hinge.y + ny * length);
    const turn = Math.atan2(Math.sin(shut - open), Math.cos(shut - open));
    ctx.arc(hinge.x, hinge.y, length, open, shut, turn < 0);
    ctx.stroke();
    if (door.kind === "main_entrance") {
        label("Entrance", { x: (a.x + b.x) / 2 - nx * 12, y: (a.y + b.y) / 2 - ny * 12 }, { font: "bold 9px Arial", color: "#b91c1c" });
    }
}

/** Small preview for the option strip. */
function drawThumbnail(target, option) {
    const c = target.getContext("2d"), xs = option.plot.map(p => p[0]), ys = option.plot.map(p => p[1]);
    const x0 = Math.min(...xs), y1 = Math.max(...ys);
    const k = 156 / Math.max(Math.max(...xs) - x0, y1 - Math.min(...ys));
    const dx = (168 - (Math.max(...xs) - x0) * k) / 2, dy = (168 - (y1 - Math.min(...ys)) * k) / 2;
    const fill = (poly, color) => {
        c.beginPath();
        poly.forEach(([x, y], i) => c[i ? "lineTo" : "moveTo"](dx + (x - x0) * k, dy + (y1 - y) * k));
        c.closePath();
        c.fillStyle = color;
        c.fill();
    };
    const floor = option.floors.find(f => f.floor === currentFloor) || option.floors[0];
    fill(option.plot, "#dcfce7");
    floor.footprint.forEach(p => fill(p, "#374151"));
    [...floor.corridors, ...floor.rooms].forEach(r => fill(r.polygon, COLORS[r.type] || COLORS.other));
}

function redraw() {
    ctx.clearRect(0, 0, canvas.clientWidth, canvas.clientHeight);
    canvas.style.cursor = !shapeClosed ? "crosshair" : layout() && pointer && roomAt(pointer) ? "pointer" : "default";
    $("bottomHelp").hidden = shapeClosed;
    drawGrid();
    drawLayout();
    drawPlot();
    drawPreview();
    updateInformation();
}

// =====================================================
// START
// =====================================================

const ACTIONS = {
    orthoButton: () => setMode("Ortho"),
    polarButton: () => setMode("Polar"),
    parallelButton: () => setMode("Parallel"),
    perpendicularButton: () => setMode("Perpendicular"),
    dimensionButton: toggleDimensions,
    fitButton: fitView,
    undoButton: undoPoint,
    clearButton: clearDrawing,
    plannerButton: () => showPlanner($("plannerPanel").hidden),
    finishButton: finishPlot,
    generateButton: () => generateLayouts(),
    regenerateButton: () => generateLayouts({ more: true }),
    hidePlannerButton: () => showPlanner(false),
    setupTab: () => showTab("setup"),
    resultTab: () => showTab("result"),
    addButton: () => { addRoom($("addType").value); showRooms(); },
    imageButton: () => { redraw(); save("house-layout.png", canvas.toDataURL("image/png")); },
    exportButton: exportLayout,
};
for (const [id, action] of Object.entries(ACTIONS)) {
    $(id).addEventListener("click", () => { action(); $(id).blur(); });
}
$("scaleInput").addEventListener("change", updateScale);
$("unitSelect").addEventListener("change", updateScale);
$("exampleSelect").addEventListener("change", event => loadExample(event.target.value));
$("p-floors").addEventListener("change", showRooms);
window.addEventListener("resize", resizeCanvas);

fetch("/api/setup").then(r => r.json()).then(data => {
    setup = data;
    $("exampleSelect").append(...data.examples.map(e => new Option(e.name, e.id)));
    $("addType").append(...data.types.map(t => new Option(t.label, t.id)));
    ["living", "kitchen", "dining", "primary", "ensuite", "bedroom", "bedroom", "bath", "laundry"].forEach(t => addRoom(t));
    showRooms();
}).catch(() => setStatus("The Python planner is not running. Start it with \"python server.py\"."));

clearLayout();
resizeCanvas();

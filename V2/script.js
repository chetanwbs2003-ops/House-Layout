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

let result = null;                             // last planner response
let currentFloor = 1;
let variant = 0;
let presets = [];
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

function plotArea() {
    if (!shapeClosed) return 0;
    const sum = points.reduce((s, p, i) => {
        const q = points[(i + 1) % points.length];
        return s + p.x * q.y - q.x * p.y;
    }, 0);
    return Math.abs(sum / 2) * scale.value ** 2;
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
    if (shapeClosed || event.button !== 0) return;
    document.activeElement?.blur();
    pointer = pointerPosition(event);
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
        return redraw();
    }
    if (shapeClosed) {
        if (result?.layout && key >= "1" && key <= String(result.layout.floors.length)) showFloor(Number(key));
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
// PLANNER
// =====================================================

const FIELDS = [...document.querySelectorAll("[id^='p-']")];
const fieldName = el => el.id.slice(2);

function showPlanner(visible) {
    $("plannerPanel").hidden = !visible;
    $("tutorial").hidden = visible;
    if (visible && shapeClosed) fillStreetLists();
    fitView();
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

function readConfig() {
    return Object.fromEntries(FIELDS.map(el => [fieldName(el), el.type === "checkbox" ? el.checked : Number(el.value)]));
}

function loadPreset(id) {
    const preset = presets.find(p => p.id === id);
    if (!preset) return;
    clearDrawing();
    $("scaleInput").value = 1;
    $("unitSelect").value = "ft";
    Object.assign(scale, { value: 1, unit: "ft" });
    points = preset.points.map(([x, y]) => ({ x, y }));
    shapeClosed = true;
    fillStreetLists();
    for (const el of FIELDS) {
        const value = preset.config[fieldName(el)];
        if (el.type === "checkbox") el.checked = value;
        else el.value = value;
    }
    fitView();
    generateLayout();
}

async function generateLayout({ force = false, next = false } = {}) {
    if (!shapeClosed) return setStatus("Close the plot first, or load a check.");
    variant = next ? (variant + 1) % 21 : 0;
    const mine = ++requestNumber;
    clearLayout(true);
    setBusy(true);
    try {
        const k = feetPerUnit();
        const response = await fetch("/api/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ points: points.map(p => [p.x * k, p.y * k]), config: readConfig(), force, variant }),
        });
        const data = await response.json();
        if (mine !== requestNumber) return;                // a newer request or a clear replaced this one
        if (!response.ok) throw new Error(data.error);
        result = data;
        showResult();
    } catch (error) {
        if (mine !== requestNumber) return;
        const offline = error instanceof TypeError || error instanceof SyntaxError;
        summary(["p", "headline warning", offline
            ? "The Python planner is not running. Start it with \"python server.py\" and open http://127.0.0.1:8000."
            : error.message]);
        setStatus("⚠ No layout was generated.");
    } finally {
        if (mine === requestNumber) setBusy(false);
    }
    $("planSummary").scrollIntoView({ block: "start" });
    redraw();
}

function setBusy(busy) {
    $("generateButton").disabled = $("regenerateButton").disabled = busy;
    if (busy) summary(["p", "", "Working on the layout… Difficult plots can take up to 20 seconds."]);
}

function clearLayout(keepSummary = false) {
    if (!keepSummary) requestNumber++;
    result = null;
    currentFloor = 1;
    $("floorButtons").replaceChildren();
    $("exportButton").hidden = true;
    if (!keepSummary) {
        setBusy(false);
        summary(["p", "", "Close a plot or load a check, then generate the floor plan."]);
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
    if (!result.layout) {
        summary(["p", "headline warning", result.report.message]);
        return setStatus("⚠ No layout was generated.");
    }
    const failed = result.checks.filter(c => !c.passed);
    const compliant = result.status === "ok" && !failed.length;
    const { layout } = result;
    const parts = [
        ["p", `headline ${compliant ? "good" : "warning"}`,
            compliant ? "✓ Layout meets every rule." : "⚠ NON-COMPLIANT layout: it does not meet the requirements."],
        ["p", "", `Plot ${layout.plot_area.toFixed(1)} sq ft, buildable ${layout.buildable.area.toFixed(1)} sq ft per floor.`],
        ...result.notices.map(n => ["p", "warning", n]),
    ];
    if (result.deviations?.length) {
        parts.push(table(["Space", "Problem", "Required", "Actual"],
            result.deviations.map(d => [d.space, d.problem, d.required, d.actual])));
    }
    parts.push(["p", "headline", `Rules passed: ${result.checks.length - failed.length} of ${result.checks.length}`]);
    parts.push(["ul", "", result.checks.map(c => ["li", c.passed ? "good" : "warning",
        `${c.passed ? "✓" : "✗"} ${c.label}${c.passed ? "" : `: ${c.detail}`}`])]);
    summary(...parts);

    if (layout.floors.length > 1) {
        $("floorButtons").replaceChildren(...layout.floors.map(f => {
            const button = element(["button", f.floor === 1 ? "active" : "", `Floor ${f.floor}`]);
            button.onclick = () => showFloor(f.floor);
            return button;
        }));
    }
    $("exportButton").hidden = false;
    setStatus(compliant ? "✓ House layout generated." : "⚠ Non-compliant layout generated.");
    fitView();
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
    box.querySelector(".answerYes").onclick = () => generateLayout({ force: true });
    box.querySelector(".answerNo").onclick = event => {
        event.target.parentElement.replaceWith(element(["p", "headline", "Stopped. No layout was generated."]));
    };
    setStatus("⚠ The program does not fit. No layout was generated.");
}

function showFloor(n) {
    currentFloor = n;
    [...$("floorButtons").children].forEach((b, i) => b.classList.toggle("active", i + 1 === n));
    redraw();
}

function exportLayout() {
    const file = new Blob([JSON.stringify(result, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "house-layout.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// =====================================================
// RENDERING
// =====================================================

const COLORS = {
    master: "#f8d7da", bedroom: "#fde2e4", living: "#dbeafe", dining: "#cffafe", kitchen: "#fef3c7", bath: "#c7d2fe",
    laundry: "#e5e7eb", stairs: "#ede9fe", garage: "#d6d3d1", corridor: "#f5f0ff",
    front_garden: "#dcfce7", backyard: "#dcfce7", courtyard: "#d1fae5", driveway: "#e7e5e4", walkway: "#e7e5e4", parking: "#e7e5e4",
};
const SITE_LABELS = {
    front_garden: "Front Garden", backyard: "Backyard", courtyard: "Courtyard",
    driveway: "Driveway", walkway: "", parking: "Parking",
};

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
    const left = wide ? 275 : 30, right = wide ? 365 : 30, margin = 50;
    const w = Math.max(100, canvas.clientWidth - left - right), h = Math.max(100, canvas.clientHeight - 2 * margin);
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
    if (shapeClosed && !result?.layout) {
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
        label(`${(distance(a, b) * scale.value).toFixed(2)} ${scale.unit} | ${angleOf(a, b).toFixed(1)}°`, mid,
              { background: "rgba(255,255,255,0.94)" });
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
function spaceLabel(pts, name, size) {
    const s = pts.map(toScreen);
    const w = Math.max(...s.map(p => p.x)) - Math.min(...s.map(p => p.x));
    const h = Math.max(...s.map(p => p.y)) - Math.min(...s.map(p => p.y));
    const at = { x: s.reduce((t, p) => t + p.x, 0) / s.length, y: s.reduce((t, p) => t + p.y, 0) / s.length };
    const fit = (text, px, weight) => {
        for (; px >= 7; px--) {
            ctx.font = `${weight} ${px}px Arial`;
            if (ctx.measureText(text).width <= w - 6) return `${weight} ${px}px Arial`;
        }
        return null;
    };
    const nameFont = h >= 10 && fit(name, 11, "bold"), sizeFont = size && h >= 26 && fit(size, 10, "normal");
    if (nameFont) label(name, { x: at.x, y: at.y - (sizeFont ? 6 : 0) }, { font: nameFont });
    if (nameFont && sizeFont) label(size, { x: at.x, y: at.y + 7 }, { font: sizeFont, color: "#374151" });
}

function drawLayout() {
    const layout = result?.layout;
    if (!layout) return;
    const k = 1 / feetPerUnit();
    const local = poly => poly.map(([x, y]) => ({ x: x * k, y: y * k }));
    const shown = feet => (scale.unit === "m" ? feet / FEET_PER_METRE : feet).toFixed(1);

    for (const [kind, value] of Object.entries(layout.site)) {
        for (const poly of Array.isArray(value[0][0]) ? value : [value]) {
            const pts = local(poly);
            tracePath(pts);
            ctx.fillStyle = COLORS[kind];
            ctx.fill();
            if (SITE_LABELS[kind]) {
                const side = (a, b) => shown(Math.hypot(b[0] - a[0], b[1] - a[1]));
                spaceLabel(pts, SITE_LABELS[kind], kind === "driveway" ? "" : `${side(poly[0], poly[1])} × ${side(poly[1], poly[2])} ${scale.unit}`);
            }
        }
    }

    ctx.save();
    tracePath(local(layout.buildable.polygon));
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = "#16a34a";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.restore();

    const floor = layout.floors.find(f => f.floor === currentFloor);
    for (const poly of floor.footprint) {
        tracePath(local(poly));
        ctx.fillStyle = "#374151";
        ctx.fill();
        ctx.strokeStyle = "#374151";
        ctx.lineWidth = 1;
        ctx.stroke();
    }
    for (const room of [...floor.corridors, ...floor.rooms]) {
        const pts = local(room.polygon);
        tracePath(pts);
        ctx.fillStyle = COLORS[room.type];
        ctx.fill();
        ctx.stroke();                              // keeps rooms distinct when walls have no thickness
        spaceLabel(pts, room.label, `${shown(room.width)} × ${shown(room.depth)} ${scale.unit}`);
    }
    for (const door of floor.doors) drawDoor(door, local([door.a, door.b]));
    if (result.status === "non_compliant") {
        label("NON-COMPLIANT LAYOUT", { x: toScreen(points[0]).x + 90, y: 22 },
              { font: "bold 13px Arial", color: "white", background: "#b91c1c" });
    }
}

function drawDoor(door, [a, b]) {
    const outside = { main_entrance: "#dc2626", garage_vehicle: "#57534e", back: "#dc2626" }[door.kind];
    ctx.save();
    ctx.lineCap = "butt";
    tracePath([a, b], false);
    const wall = Number($("p-wall").value) / feetPerUnit() * view.scale;
    ctx.lineWidth = Math.max(4, wall + 2);
    ctx.strokeStyle = door.kind === "opening" ? COLORS.kitchen : outside || "#f59e0b";
    ctx.stroke();
    ctx.restore();
    if (door.kind === "main_entrance") {
        const s = toScreen({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
        label("Entrance", { x: s.x, y: s.y + 13 }, { font: "bold 9px Arial", color: "#b91c1c" });
    }
}

function redraw() {
    ctx.clearRect(0, 0, canvas.clientWidth, canvas.clientHeight);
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
    generateButton: () => generateLayout(),
    regenerateButton: () => generateLayout({ next: true }),
    clearLayoutButton: () => clearLayout(),
    hidePlannerButton: () => showPlanner(false),
    exportButton: exportLayout,
};
for (const [id, action] of Object.entries(ACTIONS)) {
    $(id).addEventListener("click", () => { action(); $(id).blur(); });
}
$("scaleInput").addEventListener("change", updateScale);
$("unitSelect").addEventListener("change", updateScale);
$("presetSelect").addEventListener("change", event => loadPreset(event.target.value));
window.addEventListener("resize", resizeCanvas);

fetch("/api/presets").then(r => r.json()).then(list => {
    presets = list;
    $("presetSelect").append(...list.map(p => new Option(p.name, p.id)));
}).catch(() => setStatus("The Python planner is not running. Start it with \"python server.py\"."));

resizeCanvas();

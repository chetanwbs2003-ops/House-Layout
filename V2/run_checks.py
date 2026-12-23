"""Run checks 1, 3, 5, 7 and 9 from the command line:  python run_checks.py"""
import sys

from config import PRESETS, ROOMS
from planner import generate
from validator import validate


def check_layout(key):
    name, points, cfg = PRESETS[key]
    result, plot, cfg = generate(points, cfg)
    if result["status"] != "ok":
        return name, [("A layout is generated", False, result["report"]["message"])]
    rows = [(r["label"], r["passed"], r["detail"]) for r in validate(plot, cfg, result["layout"])]
    if key == "3":
        want = [(5, 5), (65.79, 5), (73.66, 50.41), (23.04, 62.38), (5, 38.33)]
        zone = result["layout"]["buildable"]
        near = len(zone["polygon"]) == 5 and all(
            min(max(abs(p[0] - q[0]), abs(p[1] - q[1])) for q in zone["polygon"]) <= 0.05 for p in want)
        rows.append(("Plot vertices match the inputs",
                     [tuple(p) for p in result["layout"]["plot"]] == [tuple(map(float, p)) for p in points], ""))
        rows.append(("Buildable polygon matches the reference", near and abs(zone["area"] - 3241.2) <= 1,
                     f"{zone['area']} sq ft"))
    return name, rows


def check_failure():
    """Check 7 passes when generation stops correctly."""
    name, points, cfg = PRESETS["7"]
    stopped, plot, _ = generate(points, cfg)
    rep = stopped.get("report", {})
    text = " ".join(rep.get("constraints", []))
    fixes = rep.get("recommendations", [])
    rows = [
        ("States that the program does not fit", stopped["status"] == "infeasible" and rep["proven"], ""),
        ("Returns no layout before the user answers", "layout" not in stopped, ""),
        ("States the footprint and areas", (rep["footprint"], rep["per_floor"], rep["available"]) ==
         ("15 x 25 ft", 375, 750), f"{rep['footprint']}, {rep['per_floor']:g}, {rep['available']:g} sq ft"),
        ("Accounts for all 12 spaces, 890 sq ft", rep["space_count"] == 12 and abs(rep["required"] - 890) <= 1
         and "890" in text and "750" in text, ""),
        ("Mentions corridors and the garage's share", "Corridors" in text and "240 of the 375" in text, ""),
        ("Recommends at least two changes, one of which works",
         len(fixes) >= 2 and any(f["confirmed"] and f["fits_area"] for f in fixes), ""),
        ("Asks before continuing and warns about non-compliance",
         "continue" in rep["question"] and "not comply" in rep["question"], ""),
    ]
    accepted, plot, cfg = generate(points, cfg, force=True)
    layout = accepted.get("layout")
    rows.append(("After 'Yes', the layout is marked non-compliant", accepted["status"] == "non_compliant", ""))
    if layout:
        found = {r["rule"]: r for r in validate(plot, cfg, layout)}
        undersized = sum(d["problem"] == "undersized" for d in accepted["deviations"])
        omitted = sum(d["problem"] == "omitted" for d in accepted["deviations"])
        rooms = [r for f in layout["floors"] for r in f["rooms"]]
        small = 0
        for r in rooms:
            a, b = sorted((r["width"], r["depth"]))
            low = ROOMS[r["type"]][1]
            small += a < low[0] - 0.01 or b < low[1] - 0.01
        rows.append(("Every undersized or omitted space is listed",
                     undersized == small and omitted == 12 - len(rooms), f"{undersized} undersized, {omitted} omitted"))
        rows.append(("Setbacks and overlaps still hold", found["setback"]["passed"] and found["overlap"]["passed"], ""))
    return name, rows


def main():
    all_passed = True
    for key in PRESETS:
        name, rows = check_failure() if key == "7" else check_layout(key)
        passed = all(r[1] for r in rows)
        all_passed &= passed
        print(f"\n{'PASS' if passed else 'FAIL'}  {name}")
        for label, ok, detail in rows:
            print(f"   {'ok  ' if ok else 'FAIL'} {label}" + (f" ({detail})" if detail else ""))
    print("\nAll checks passed." if all_passed else "\nSome checks failed.")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())

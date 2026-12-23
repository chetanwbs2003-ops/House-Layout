"""Test every example from the command line:  python run_checks.py"""
import sys

from config import EXAMPLES, TESTS, ROOM_TYPES, Config
from planner import generate
from validator import validate


def load(key):
    item = {**EXAMPLES, **TESTS}[key]
    return item["name"], item["points"], Config.from_dict(item["config"], len(item["points"]))


def check_layouts(key):
    """Every option offered for an example must follow every rule."""
    name, points, cfg = load(key)
    result, plot, cfg = generate(points, cfg)
    if result["status"] != "ok":
        return name, [("Layouts are generated", False, result.get("report", {}).get("message", ""))]
    options, rows = result["options"], []
    results = [validate(plot, cfg, o) for o in options]
    for i, rule in enumerate(results[0]):
        bad = [f"option {n + 1}: {r[i]['detail']}" for n, r in enumerate(results) if not r[i]["passed"]]
        rows.append((rule["label"], not bad, "; ".join(bad[:2])))
    if key == "check3":
        want = [(5, 5), (65.79, 5), (73.66, 50.41), (23.04, 62.38), (5, 38.33)]
        zone = options[0]["buildable"]
        near = all(min(max(abs(p[0] - q[0]), abs(p[1] - q[1])) for q in zone["polygon"]) <= 0.05 for p in want)
        rows.append(("Buildable polygon matches the reference", near and abs(zone["area"] - 3241.2) <= 1,
                     f"{zone['area']} sq ft"))
    return f"{name} ({len(options)} options)", rows


def check_failure():
    """Check 7 passes when generation stops correctly."""
    name, points, cfg = load("check7")
    stopped, _, _ = generate(points, cfg)
    rep = stopped.get("report", {})
    text, fixes = " ".join(rep.get("constraints", [])), rep.get("recommendations", [])
    rows = [
        ("States that the program does not fit", stopped["status"] == "infeasible" and rep["proven"], ""),
        ("Returns no layout before the user answers", "options" not in stopped, ""),
        ("States the footprint and areas", (rep["footprint"], rep["per_floor"], rep["available"]) ==
         ("15 x 25 ft", 375, 750), ""),
        ("Accounts for all 12 spaces, 890 sq ft", rep["space_count"] == 12 and abs(rep["required"] - 890) <= 1
         and "890" in text and "750" in text, ""),
        ("Mentions corridors and the garage's share", "Corridors" in text and "240 of the 375" in text, ""),
        ("Recommends at least two changes, one of which works",
         len(fixes) >= 2 and any(f["confirmed"] and f["fits_area"] for f in fixes), ""),
        ("Asks before continuing and warns about non-compliance",
         "continue" in rep["question"] and "not comply" in rep["question"], ""),
    ]
    accepted, plot, cfg = generate(points, cfg, force=True)
    rows.append(("After 'Yes', the layout is marked non-compliant", accepted["status"] == "non_compliant", ""))
    if accepted.get("options"):
        layout = accepted["options"][0]
        found = {r["rule"]: r["passed"] for r in validate(plot, cfg, layout)}
        rooms = [r for f in layout["floors"] for r in f["rooms"]]
        small = 0
        for r in rooms:
            (a, b), (lo, hi) = ROOM_TYPES[r["type"]].low, sorted((r["width"], r["depth"]))
            small += lo < a - 0.01 or hi < b - 0.01
        tally = [sum(d["problem"] == p for d in accepted["deviations"]) for p in ("undersized", "omitted")]
        rows.append(("Every undersized or omitted space is listed", tally == [small, 12 - len(rooms)],
                     f"{tally[0]} undersized, {tally[1]} omitted"))
        rows.append(("Setbacks and overlaps still hold", found["setback"] and found["overlap"], ""))
    return name, rows


def main():
    everything = True
    for key in sys.argv[1:] or [*EXAMPLES, *TESTS]:
        name, rows = check_failure() if key == "check7" else check_layouts(key)
        passed = all(r[1] for r in rows)
        everything &= passed
        print(f"\n{'PASS' if passed else 'FAIL'}  {name}")
        for label, ok, detail in rows:
            print(f"   {'ok  ' if ok else 'FAIL'} {label}" + (f" ({detail})" if detail else ""))
    print("\nEverything passed." if everything else "\nSome checks failed.")
    return 0 if everything else 1


if __name__ == "__main__":
    sys.exit(main())

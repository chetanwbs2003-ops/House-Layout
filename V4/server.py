"""Local web server. Run:  python server.py   then open http://127.0.0.1:8000"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import planner
from config import EXAMPLES, ROOM_TYPES, SIZES, Config
from validator import validate

ROOT = Path(__file__).resolve().parent
PAGES = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
         "/style.css": ("style.css", "text/css"), "/script.js": ("script.js", "text/javascript"), "/draw.js": ("draw.js", "text/javascript"),
         "/guide.html": ("guide.html", "text/html"),
         "/guide": ("guide.html", "text/html")}
MAX_BODY = 200_000


def setup():
    """What the page needs to build its lists."""
    return {"types": [{"id": k, "label": t.label, "group": t.group, "area": t.pref}
                      for k, t in ROOM_TYPES.items() if k != "stairs"],
            "sizes": SIZES,
            "examples": [{"id": k, **e} for k, e in EXAMPLES.items()]}


def read(data):
    """Plot and settings from a request. Raises ValueError for invalid input."""
    try:
        points = [(float(x), float(y)) for x, y in data["points"]]
        seed = min(max(int(data.get("seed", 0)), 0), 10_000)
        if not isinstance(data["config"], dict) or not 3 <= len(points) <= 60:
            raise TypeError
    except (KeyError, TypeError, ValueError):
        raise ValueError("The plot or the settings are not valid.") from None
    return points, Config.from_dict(data["config"], len(points)), seed


def generate(data):
    points, cfg, seed = read(data)
    return checked(*planner.generate(points, cfg, seed, force=data.get("force") is True))


def edit(data):
    points, cfg, seed = read(data)
    plan = data.get("plan")
    pair = data.get("swap")
    if pair:
        known = {r.id for r in cfg.rooms}
        if not isinstance(pair, list) or len(pair) != 2 or not set(map(str, pair)) <= known:
            raise ValueError("Choose two rooms to swap.")
        engine = planner.make_engine(planner.Site(*planner.normalize(points, cfg)), cfg)
        plan = planner.swap(planner.check_plan(plan, engine), *pair)
    return checked(*planner.edit(points, cfg, plan, data.get("partial") is True, seed))


def checked(result, plot, cfg):
    """Re-measure every plan independently and drop any that breaks a rule. Nothing about this is
    shown on the page: people only ever see plans that passed."""
    if result["status"] != "ok":
        return result
    good = []
    for option in result["options"]:
        failed = [r for r in validate(plot, cfg, option) if not r["passed"]
                  and not (option["partial"] and r["rule"] == "coverage")]
        if failed:
            print("Dropped a plan:", "; ".join(f"{r['rule']}: {r['detail']}" for r in failed), file=sys.stderr)
        else:
            good.append(option)
    if not good:
        raise ValueError("No good plan came out of this attempt. Please try again.")
    return {**result, "options": good}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind="application/json"):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/setup":
            self.reply(200, setup())
        elif path in PAGES:
            name, kind = PAGES[path]
            self.reply(200, (ROOT / name).read_bytes(), kind)
        else:
            self.reply(404, {"error": "Not found."})

    def do_POST(self):
        action = {"/api/generate": generate, "/api/edit": edit}.get(self.path)
        if action is None:
            return self.reply(404, {"error": "Not found."})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError("The request is empty or too large.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("The request is not valid.")
            self.reply(200, action(data))
        except ValueError as error:
            self.reply(400, {"error": str(error)})
        except Exception as error:                      # keep the page informed if something breaks
            print("Planner error:", repr(error), file=sys.stderr)
            self.reply(500, {"error": "The planner hit an unexpected error. See the terminal for details."})

    def log_message(self, *args):
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    planner.start_workers()
    print(f"Plot planner running at http://127.0.0.1:{port}  (press Ctrl+C to stop)")
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        planner.stop_workers()
        print("\nStopped.")


if __name__ == "__main__":
    main()

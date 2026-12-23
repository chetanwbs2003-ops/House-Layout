"""Local web server. Run:  python server.py   then open http://127.0.0.1:8000"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from config import PRESETS, Config
from planner import generate
from validator import validate

ROOT = Path(__file__).resolve().parent
PAGES = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
         "/style.css": ("style.css", "text/css"), "/script.js": ("script.js", "text/javascript")}
MAX_BODY = 200_000


def presets():
    return [{"id": key, "name": name, "points": points, "config": cfg.as_dict()}
            for key, (name, points, cfg) in PRESETS.items()]


def plan(data):
    """Handle one request from the page. Raises ValueError for invalid input."""
    try:
        points = [(float(x), float(y)) for x, y in data["points"]]
        settings = data["config"]
        variant = min(max(int(data.get("variant", 0)), 0), 20)
        if not isinstance(settings, dict) or not 3 <= len(points) <= 60:
            raise TypeError
    except (KeyError, TypeError, ValueError):
        raise ValueError("The plot or the settings are not valid.") from None
    cfg = Config.from_dict(settings, len(points))
    result, plot, cfg = generate(points, cfg, force=data.get("force") is True, variant=variant)
    if "layout" in result:
        result["checks"] = validate(plot, cfg, result["layout"])
    return result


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
        if path == "/api/presets":
            self.reply(200, presets())
        elif path in PAGES:
            name, kind = PAGES[path]
            self.reply(200, (ROOT / name).read_bytes(), kind)
        else:
            self.reply(404, {"error": "Not found."})

    def do_POST(self):
        if self.path != "/api/generate":
            return self.reply(404, {"error": "Not found."})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError("The request is empty or too large.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("The request is not valid.")
            self.reply(200, plan(data))
        except ValueError as error:
            self.reply(400, {"error": str(error)})
        except Exception as error:                      # keep the page informed if something breaks
            print("Planner error:", repr(error), file=sys.stderr)
            self.reply(500, {"error": "The planner hit an unexpected error. See the terminal for details."})

    def log_message(self, *args):
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"Plot planner running at http://127.0.0.1:{port}  (press Ctrl+C to stop)")
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

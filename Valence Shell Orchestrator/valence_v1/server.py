"""Foreground-only HTTP shell. No static directory or arbitrary file routes."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re

from engine import Busy, Conflict, Engine, require

BASE = Path(__file__).resolve().parent
DEMO = BASE / "var" / "demo"
ASSETS = {"/": ("center.html","text/html"), "/center": ("center.html","text/html"),
          "/center.css": ("center.css","text/css"), "/center.js": ("center.js","text/javascript")}


def dispatch(engine,data):
    raise ValueError("Legacy dashboard actions are not exposed in this local-only source distribution")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, value, mime="application/json"):
        payload = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except ConnectionError:
            # A refreshed or closed tab can abandon its in-flight status poll.
            self.close_connection=True

    def handle_api(self, post):
        host = "127.0.0.1:" + str(self.server.server_port)
        if self.headers.get("Host") != host or self.headers.get("Origin", "http://" + host) != "http://" + host:
            return self.send(403, {"error": "Local clients only"})
        try:
            if not post and self.path in ASSETS:
                name, mime = ASSETS[self.path]
                return self.send(200, (BASE / "web" / name).read_bytes(), mime)
            if post and self.path == "/api/center":
                size=self.headers.get("Content-Length","")
                if (self.headers.get("Content-Type")!="application/json" or self.headers.get("X-Valence")!="1"
                    or not re.fullmatch("[1-9][0-9]{0,3}",size) or int(size)>8192):
                    return self.send(400,{"error":"Invalid local request"})
                self.connection.settimeout(10)
                import command_center as center
                root=self.server.engine.root
                try:
                    target=center.c.ROOT if root.resolve()==DEMO.resolve() else root/"autonomy"
                    target=target.absolute()
                    if target.resolve()!=target or (target.exists() and (not target.is_dir() or target.is_symlink() or getattr(target,"is_junction",lambda:False)())):
                        raise ValueError("Redirected local state root")
                    data=json.loads(self.rfile.read(int(size)))
                    result=center.command(target,data)
                except Exception as exc:
                    return self.send(409,{"error":"Local request held. Review the exact supported operation and scope."})
                return self.send(200,result)
            self.send(404, {"error": "No such route"})
        except (ValueError, RecursionError):
            self.send(400, {"error": "Malformed input"})
        except Conflict as exc:
            self.send(409, {"error": str(exc)})
        except Busy as exc:
            self.send(503, {"error": str(exc)})

    def do_GET(self):
        self.handle_api(False)

    def do_POST(self):
        self.handle_api(True)


def serve(engine, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.engine = engine
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=17841)
    parser.add_argument("--ram", type=int, default=256)
    parser.add_argument("--disk", type=int, default=64)
    parser.add_argument("--vram", type=int, default=512)
    args = parser.parse_args()
    engine = Engine(DEMO, limits={k: vars(args)[k] for k in ("ram", "disk", "vram")})
    with serve(engine, args.port) as server:
        print(f"Valence   http://127.0.0.1:{server.server_port}/center   Ctrl+C to stop", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

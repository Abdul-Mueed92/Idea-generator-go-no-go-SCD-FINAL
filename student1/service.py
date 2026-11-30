import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path

from student1.kb import KnowledgeBase
from student1.scoring import market_rubric, score_market
from student1.verdict import evaluate, load_config


def route(mode, db_path, path, body=None):
    if path == "/health":
        return {"status": "ok"}
    if (mode, path) in {("kb", "/ready"), ("kb", "/search"), ("kb", "/evidence"), ("kb", "/status")}:
        kb = KnowledgeBase(db_path)
        try:
            if path == "/search":
                return kb.search(**body)
            if path == "/evidence":
                return kb.get_evidence(**body)
            return kb.status()
        finally:
            kb.close()
    if path == "/ready":
        if mode == "verdict":
            load_config()
        return {"status": "ready"}
    if mode == "scoring" and path == "/rubric":
        return market_rubric(**body)
    if mode == "scoring" and path == "/score":
        return score_market(**body)
    if mode == "verdict" and path in {"/verdict", "/whatif"}:
        return evaluate(body)
    raise LookupError(path)


def serve(mode, db_path, host, port):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, result):
            data = json.dumps(result, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def dispatch(self, body=None):
            try:
                result = route(mode, db_path, self.path, body)
            except KeyError as error:
                self.respond(400, {"error": f"Missing or invalid field: {error}"})
            except LookupError:
                self.respond(404, {"error": "Unknown endpoint"})
            except (TypeError, ValueError, OverflowError) as error:
                self.respond(400, {"error": str(error)})
            else:
                self.respond(200, result)

        def do_GET(self):
            if self.path not in {"/health", "/ready", "/status"}:
                self.respond(404, {"error": "Unknown endpoint"})
                return
            try:
                self.dispatch()
            except Exception:
                if self.path != "/ready":
                    raise
                self.respond(503, {"status": "unavailable"})

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 2_000_000:
                    raise ValueError("Request body must be between 1 and 2000000 bytes")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Expected a JSON object")
            except (ValueError, UnicodeError) as error:
                self.respond(400, {"error": str(error)})
                return
            if self.path in {"/health", "/ready", "/status"}:
                self.respond(405, {"error": "Use GET for this endpoint"})
                return
            self.dispatch(body)

    with ThreadingHTTPServer((host, port), Handler) as server:
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="Run Student 1's KB, market scorer, or verdict service.")
    parser.add_argument("--db", default=os.environ.get("KB_DB", "student1-kb.sqlite"))
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest")
    ingest.add_argument("snapshot", type=Path)
    server = commands.add_parser("serve")
    server.add_argument("mode", choices=["kb", "verdict", "scoring"])
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.mode, args.db, args.host, args.port)
        return
    kb = KnowledgeBase(args.db)
    try:
        kb.ingest(json.loads(args.snapshot.read_text(encoding="utf-8-sig")))
        print(json.dumps(kb.status(), indent=2))
    finally:
        kb.close()


if __name__ == "__main__":
    main()

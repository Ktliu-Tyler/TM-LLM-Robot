"""Loopback browser UI for a remote Arm LAN gateway, with read-only SQLite export."""

import argparse
import json
import os
import sqlite3
import urllib.error
import urllib.request
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

from project_a_arm_node.lan_http import DaemonThreadingHTTPServer
from project_a_arm_node.protocol import LAN_HEADER, LAN_TOKEN_HEADER, STORAGE_SLOTS
from project_a_arm_node.workbench_link import OBJECT_FIELDS, PATH as INVENTORY_PATH

BASE = "/api/arm/v1/"
GET_PATHS = {"state", "stream", "health", "inventory"}
POST_PATHS = {"command", "control", "inventory", "config", "world"}


def read_inventory(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        columns = ", ".join(OBJECT_FIELDS)
        rows = db.execute(f"SELECT {columns} FROM objects ORDER BY object_id").fetchall()
    return {"objects": [dict(row) for row in rows]}


def create_server(port, remote, token, db_path):
    panel = Path(__file__).with_name("remote_panel.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, body, content_type="application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def error_json(self, status, message):
            self.reply(status, json.dumps({"error": str(message)}, ensure_ascii=False).encode())

        def valid_host(self):
            port = self.server.server_port
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def do_GET(self):
            if not self.valid_host():
                return self.error_json(403, "Use the local panel URL")
            path = urlsplit(self.path).path
            if path == "/":
                return self.reply(200, panel, "text/html; charset=utf-8")
            if path == BASE + "local_inventory":
                try:
                    snapshot = read_inventory(db_path)
                    snapshot["storage_slots"] = STORAGE_SLOTS
                    return self.reply(200, json.dumps(snapshot, ensure_ascii=False).encode())
                except sqlite3.Error as err:
                    return self.error_json(422, err)
            if path in {BASE + name for name in GET_PATHS}:
                return self.forward(self.path)
            return self.error_json(404, "Unknown local endpoint")

        def do_POST(self):
            if (not self.valid_host() or self.headers.get(LAN_HEADER) != "1"
                    or self.headers.get("Origin") not in (None, "http://" + self.headers["Host"])):
                return self.error_json(403, "Same-origin panel request required")
            if self.path not in {BASE + name for name in POST_PATHS}:
                return self.error_json(404, "Unknown local endpoint")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError("Invalid body length")
                body = self.rfile.read(length)
                if self.path == INVENTORY_PATH:
                    body = json.dumps(read_inventory(db_path), ensure_ascii=False).encode()
            except (ValueError, sqlite3.Error) as err:
                return self.error_json(422, err)
            return self.forward(self.path, body)

        def forward(self, path, data=None):
            headers = {LAN_TOKEN_HEADER: token} if token else {}
            if data is not None:
                headers.update({LAN_HEADER: "1", "Content-Type": "application/json"})
            request = urllib.request.Request(remote + path, data=data, headers=headers)
            streaming = urlsplit(path).path == BASE + "stream"
            try:
                upstream = urllib.request.urlopen(request, timeout=12 if streaming else 5)
            except urllib.error.HTTPError as err:
                with err:
                    return self.reply(err.code, err.read())
            except OSError as err:
                return self.error_json(502, f"Cannot reach TM5 gateway: {err}")
            with upstream:
                if not streaming:
                    return self.reply(upstream.status, upstream.read())
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    for line in upstream:
                        self.wfile.write(line)
                except OSError:
                    pass

    return DaemonThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Remote gateway URL, e.g. http://192.168.1.50:8769")
    parser.add_argument("--db", required=True, type=Path, help="Path to a workbench SQLite test copy")
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args()
    remote = urlsplit(args.url)
    if (remote.scheme not in ("http", "https") or not remote.hostname or remote.username
            or remote.path not in ("", "/") or remote.query or remote.fragment):
        parser.error("--url must be the HTTP(S) origin of the robot gateway")
    try:
        read_inventory(args.db)
    except sqlite3.Error as err:
        parser.error(f"Cannot read workbench test database: {err}")
    token = os.environ.get("PROJECT_A_ARM_TOKEN", "")
    with create_server(args.port, args.url.rstrip("/"), token, args.db) as server:
        print(f"Local test UI http://127.0.0.1:{server.server_port}/ → {args.url}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

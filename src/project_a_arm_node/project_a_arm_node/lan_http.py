"""Cross-device LAN HTTP REST + SSE server shared by robot_node and lan_gateway."""
import ipaddress
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from project_a_arm_node.protocol import LAN_HEADER, LAN_TOKEN_HEADER, ProtocolError
from project_a_arm_node.workbench_link import PATH as INVENTORY_PATH

CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def is_allowed_lan_ip(addr_text, allow_public=False):
    if allow_public:
        return True
    try:
        ip = ipaddress.ip_address(addr_text.split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or (ip.version == 4 and ip in CGNAT_NETWORK)
        )
    except ValueError:
        return False


class LanEventHub:
    """Thread-safe ring buffer + SSE pub/sub hub assigning monotonic stream_id to events."""

    def __init__(self, max_events=500):
        self.condition = threading.Condition()
        self.stream_id = 0
        self.events = deque(maxlen=max_events)
        self.latest_state = None
        self.state_seen_mono = 0.0
        self.state_seq = 0
        self.closed = False
        self._waiters = {}

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()

    def record_event(self, event_dict):
        with self.condition:
            self.stream_id += 1
            entry = {"stream_id": self.stream_id, "event": event_dict}
            self.events.append(entry)
            rid = event_dict.get("request_id")
            if rid and rid in self._waiters:
                waiter = self._waiters[rid]
                if waiter["result"] is None:
                    waiter["result"] = event_dict
            self.condition.notify_all()
            return entry

    def record_state(self, state_dict):
        with self.condition:
            self.latest_state = state_dict
            self.state_seen_mono = time.monotonic()
            self.state_seq += 1
            self.condition.notify_all()

    def executor_online(self, timeout_sec=3.0):
        with self.condition:
            return (
                self.latest_state is not None
                and (time.monotonic() - self.state_seen_mono) < timeout_sec
            )

    def events_after(self, after_stream_id=0):
        with self.condition:
            items = [e for e in self.events if e["stream_id"] > after_stream_id]
            return items, self.stream_id

    def prepare_waiter(self, request_id):
        with self.condition:
            token = {"result": None}
            if request_id:
                self._waiters[request_id] = token
            return token

    def wait_for_ack(self, request_id, token, timeout_sec=2.0):
        deadline = time.monotonic() + timeout_sec
        with self.condition:
            try:
                while token["result"] is None and not self.closed:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self.condition.wait(timeout=min(0.1, remaining))
                return token["result"]
            finally:
                if self._waiters.get(request_id) is token:
                    self._waiters.pop(request_id, None)


class DaemonThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def create_lan_http_server(
    host,
    port,
    hub,
    submit_fn,
    mode_label,
    auth_token="",
    allow_public_ip=False,
    configure_fn=None,
    reset_world_fn=None,
    extra_health_fn=None,
    inventory_get=None,
    inventory_put=None,
):
    """Create a LAN-accessible HTTP + SSE server for cross-device Arm API v1 control.

    `submit_fn(data_dict, control_bool)` returns `(http_status, response_dict)`.
    """
    panel_path = Path(__file__).with_name("remote_panel.html")
    panel_bytes = panel_path.read_bytes() if panel_path.exists() else b"<h1>Arm LAN Node</h1>"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _respond(self, status, data, content_type="application/json; charset=utf-8"):
            body = (
                data
                if isinstance(data, bytes)
                else json.dumps(data, ensure_ascii=False).encode("utf-8")
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def _check_access(self, require_mutation_header=False, require_token=True):
            client_ip = self.client_address[0]
            if not is_allowed_lan_ip(client_ip, allow_public=allow_public_ip):
                self._respond(403, {"error": "Forbidden: private LAN IP required"})
                return False
            if auth_token and require_token:
                supplied = self.headers.get(LAN_TOKEN_HEADER, "")
                if supplied != auth_token:
                    self._respond(401, {"error": "Unauthorized: invalid or missing X-Arm-Token"})
                    return False
            if require_mutation_header:
                if self.headers.get(LAN_HEADER) != "1":
                    self._respond(403, {"error": f"Missing required header {LAN_HEADER}: 1"})
                    return False
                origin = self.headers.get("Origin")
                host_hdr = self.headers.get("Host")
                if origin and host_hdr and origin not in (f"http://{host_hdr}", f"https://{host_hdr}"):
                    self._respond(403, {"error": "Cross-origin browser POST forbidden"})
                    return False
            return True

        def do_GET(self):
            parsed = urlsplit(self.path)
            path = parsed.path
            # The page contains only static assets so operators can enter the token.
            if not self._check_access(require_token=path != "/"):
                return
            query = parse_qs(parsed.query)

            if path == "/":
                return self._respond(200, panel_bytes, "text/html; charset=utf-8")

            if path == INVENTORY_PATH and inventory_get is not None:
                oid = (query.get("object_id", [""])[0] or "").strip()
                return self._respond(200, {"objects": inventory_get(oid)})

            if path == "/api/arm/v1/health":
                state = hub.latest_state or {}
                extra = extra_health_fn() if extra_health_fn else {}
                return self._respond(
                    200,
                    {
                        "ok": True,
                        "mode": mode_label,
                        "server_time": time.time(),
                        "executor_online": hub.executor_online(),
                        "boot_id": state.get("boot_id"),
                        "state": state.get("state"),
                        "phase": state.get("phase"),
                        "held_object": state.get("held_object"),
                        "latest_stream_id": hub.stream_id,
                        **extra,
                    },
                )

            if path == "/api/arm/v1/state":
                after_id = int(query.get("after_stream_id", ["0"])[0] or 0)
                items, latest_id = hub.events_after(after_id)
                return self._respond(
                    200,
                    {
                        "server_time": time.time(),
                        "mode": mode_label,
                        "executor_online": hub.executor_online(),
                        "state_snapshot": hub.latest_state,
                        "events": items,
                        "latest_stream_id": latest_id,
                    },
                )

            if path == "/api/arm/v1/events":
                after_id = int(query.get("after_stream_id", ["0"])[0] or 0)
                items, latest_id = hub.events_after(after_id)
                return self._respond(
                    200,
                    {
                        "server_time": time.time(),
                        "events": items,
                        "latest_stream_id": latest_id,
                    },
                )

            if path == "/api/arm/v1/stream":
                after_id = int(query.get("after_stream_id", ["0"])[0] or 0)
                last_Event_hdr = self.headers.get("Last-Event-ID")
                if last_Event_hdr and last_Event_hdr.isdigit():
                    after_id = max(after_id, int(last_Event_hdr))
                return self._serve_sse(after_id)

            return self._respond(404, {"error": "Not found"})

        def _serve_sse(self, cursor_id):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            seen_state_seq = -1
            try:
                while not hub.closed:
                    with hub.condition:
                        pending = [e for e in hub.events if e["stream_id"] > cursor_id]
                        state_changed = (
                            hub.latest_state is not None and hub.state_seq != seen_state_seq
                        )
                        cur_state = hub.latest_state if state_changed else None
                        cur_state_seq = hub.state_seq
                        if not pending and not state_changed:
                            hub.condition.wait(timeout=1.0)
                            pending = [e for e in hub.events if e["stream_id"] > cursor_id]
                            if hub.latest_state is not None and hub.state_seq != seen_state_seq:
                                cur_state = hub.latest_state
                                cur_state_seq = hub.state_seq

                    if hub.closed:
                        break

                    chunks = []
                    for item in pending:
                        cursor_id = item["stream_id"]
                        payload = json.dumps(item, ensure_ascii=False)
                        chunks.append(f"id: {cursor_id}\nevent: arm_event\ndata: {payload}\n\n")
                    if cur_state is not None:
                        seen_state_seq = cur_state_seq
                        payload = json.dumps(cur_state, ensure_ascii=False)
                        chunks.append(f"event: arm_state\ndata: {payload}\n\n")
                    if not chunks:
                        chunks.append(f": keepalive {time.time():.3f}\n\n")
                    self.wfile.write("".join(chunks).encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def do_POST(self):
            if not self._check_access(require_mutation_header=True):
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError("Invalid request body length")
                raw = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("JSON object required")
                path = urlsplit(self.path).path

                if path in ("/api/arm/v1/command", "/api/arm/v1/control"):
                    status, body = submit_fn(raw, path == "/api/arm/v1/control")
                    return self._respond(status, body)

                if path == INVENTORY_PATH and inventory_put is not None:
                    return self._respond(200, inventory_put(raw))

                if path == "/api/arm/v1/config":
                    if configure_fn is None:
                        return self._respond(400, {"error": "Runtime config not supported in this mode"})
                    return self._respond(200, {"config": configure_fn(raw)})

                if path == "/api/arm/v1/world":
                    if reset_world_fn is None:
                        return self._respond(400, {"error": "World reset not supported in this mode"})
                    return self._respond(200, {"ok": True, "objects": reset_world_fn(raw)})

                return self._respond(404, {"error": "Not found"})
            except ProtocolError as perr:
                return self._respond(400, {"error": str(perr), "code": perr.code})
            except (ValueError, TypeError) as err:
                return self._respond(400, {"error": str(err), "code": "INVALID_REQUEST"})

    return DaemonThreadingHTTPServer((host, port), Handler)

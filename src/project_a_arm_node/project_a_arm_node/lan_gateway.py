"""Standalone LAN-to-ROS2 gateway node for bridging a teammate's custom TM5 ROS 2 node."""
import json
import threading
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

from project_a_arm_node.lan_http import LanEventHub, create_lan_http_server
from project_a_arm_node.protocol import (
    IMMEDIATE_STOP_CONTROLS,
    PREFIX,
    ProtocolError,
    SCHEMA_VERSION,
    VALID_LOCATIONS,
    validate_message,
)
from project_a_arm_node.workbench_link import TOPIC, WorkbenchLink


class ArmLanGatewayNode(Node):
    """Exposes LAN HTTP+SSE API and forwards to a custom ROS 2 arm node on the same machine."""

    def __init__(self):
        super().__init__("workbench_arm_lan_gateway")
        self.lan_host = str(self.declare_parameter("lan_host", "0.0.0.0").value)
        self.lan_port = int(self.declare_parameter("lan_port", 8769).value)
        self.auth_token = str(self.declare_parameter("auth_token", "").value)
        self.allow_public_ip = bool(self.declare_parameter("allow_public_ip", False).value)
        self.ack_timeout_sec = float(self.declare_parameter("ack_timeout_sec", 2.0).value)
        self.enable_workbench = bool(self.declare_parameter("enable_workbench", False).value)
        allow_motion = bool(self.declare_parameter("allow_motion_authorization", False).value)
        if allow_motion and (not self.enable_workbench or not self.auth_token):
            raise ValueError("Physical authorization requires enable_workbench and auth_token")
        self.workbench_state = self.create_publisher(
            String, TOPIC, QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        )
        self.workbench = WorkbenchLink(
            self.publish_inventory,
            allow_motion=allow_motion,
            seed_default=not self.enable_workbench,
        )
        if self.enable_workbench:
            from workbench_interfaces.srv import ArmAuthorize, Inventory

            self.create_service(Inventory, "/project_a/workbench/inventory", self.workbench.inventory_service)
            self.create_service(
                ArmAuthorize,
                "/project_a/workbench/arm_authorize",
                self.workbench.authorization_service,
            )

        self.hub = LanEventHub()
        self.started_wall = time.time()
        self.cmd_pub = self.create_publisher(String, PREFIX + "/command", 10)
        self.ctrl_pub = self.create_publisher(String, PREFIX + "/control", 10)
        self.create_subscription(String, PREFIX + "/event", self._on_event, 100)
        self.create_subscription(
            String,
            PREFIX + "/state",
            self._on_state,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )

    def _on_event(self, msg):
        try:
            data = json.loads(msg.data)
            if isinstance(data, dict):
                if self.workbench:
                    self.workbench.observe_event(data)
                self.hub.record_event(data)
        except (ValueError, TypeError) as err:
            self.get_logger().warning(f"Ignored invalid JSON on {PREFIX}/event: {err}")

    def _on_state(self, msg):
        try:
            data = json.loads(msg.data)
            if isinstance(data, dict):
                # DDS can replay the last latched snapshot when the gateway joins.
                # Only a snapshot published during this gateway run proves liveness.
                stamp = data.get("timestamp")
                if isinstance(stamp, (int, float)) and stamp < self.started_wall:
                    return
                if self.workbench:
                    self.workbench.observe_state(data)
                self.hub.record_state(data)
        except (ValueError, TypeError) as err:
            self.get_logger().warning(f"Ignored invalid JSON on {PREFIX}/state: {err}")

    def submit_to_ros(self, raw, control=False):
        rid = raw.get("request_id", "") if isinstance(raw, dict) else ""
        if not isinstance(rid, str):
            rid = ""
        try:
            validated = validate_message(raw, control=control, allow_retrieve=self.enable_workbench)
            for key in ("source_location", "target_location"):
                if key in validated and validated[key] not in VALID_LOCATIONS:
                    raise ProtocolError("UNKNOWN_LOCATION", validated[key])
        except ProtocolError as err:
            return 409, {
                "schema_version": SCHEMA_VERSION,
                "request_id": rid,
                "event": "rejected",
                "error": {"code": err.code, "message": str(err)},
                "terminal": True,
            }

        pub = self.ctrl_pub if control else self.cmd_pub
        topic_name = PREFIX + ("/control" if control else "/command")
        if pub.get_subscription_count() == 0:
            reason = f"No ROS 2 arm node subscribed to {topic_name}"
        elif validated["command"] not in IMMEDIATE_STOP_CONTROLS and not self.hub.executor_online():
            reason = "No fresh Arm API v1 state heartbeat from the ROS 2 executor"
        else:
            reason = None
        if reason:
            return 503, {
                "schema_version": SCHEMA_VERSION,
                "request_id": validated["request_id"],
                "event": "rejected",
                "error": {
                    "code": "EXECUTOR_OFFLINE",
                    "message": reason,
                },
                "terminal": True,
            }

        if self.enable_workbench and not control:
            try:
                validated = self.workbench.reserve(validated, self.hub.latest_state or {})
            except ValueError as err:
                return 409, {
                    "schema_version": SCHEMA_VERSION,
                    "request_id": rid,
                    "event": "rejected",
                    "error": {"code": "INVENTORY_REJECTED", "message": str(err)},
                    "terminal": True,
                }

        token = self.hub.prepare_waiter(validated["request_id"])
        pub.publish(String(data=json.dumps(validated, ensure_ascii=False)))
        ack = self.hub.wait_for_ack(
            validated["request_id"], token, timeout_sec=self.ack_timeout_sec
        )
        if ack is None:
            return 202, {
                "schema_version": SCHEMA_VERSION,
                "request_id": validated["request_id"],
                "event": "dispatched",
                "terminal": False,
            }
        status = 409 if ack.get("event") == "rejected" else 202
        return status, ack

    def publish_inventory(self, snapshot):
        self.workbench_state.publish(String(data=json.dumps(snapshot, ensure_ascii=False)))

    def replace_inventory(self, body):
        return self.workbench.replace(body, self.hub.latest_state)


def main():
    rclpy.init()
    node = ArmLanGatewayNode()
    server = create_lan_http_server(
        host=node.lan_host,
        port=node.lan_port,
        hub=node.hub,
        submit_fn=node.submit_to_ros,
        mode_label="lan_gateway:ros2_bridge",
        auth_token=node.auth_token,
        allow_public_ip=node.allow_public_ip,
        inventory_get=node.workbench.query if node.workbench else None,
        inventory_put=node.replace_inventory if node.workbench else None,
        extra_health_fn=lambda: {
            "command_subscribers": node.cmd_pub.get_subscription_count(),
            "control_subscribers": node.ctrl_pub.get_subscription_count(),
        },
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    actual_port = server.server_address[1]
    node.get_logger().info(
        f"Arm LAN Gateway listening on http://{node.lan_host}:{actual_port} "
        f"-> ROS 2 {PREFIX}/*"
    )
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.hub.close()
        server.shutdown()
        server.server_close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

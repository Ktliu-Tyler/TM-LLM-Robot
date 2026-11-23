"""Publish simulated speaker observations without opening the microphone."""
import json
import time

import rclpy
from rclpy.node import Node
from rcl_interfaces.msg import SetParametersResult
from std_msgs.msg import String

from project_a_llm.speaker_identity import TOPIC, validate_identity


class MockSpeakerNode(Node):
    def __init__(self):
        super().__init__("mock_speaker_identity")
        self.declare_parameter("user_id", "")
        self.declare_parameter("location", "")
        self.declare_parameter("azimuth_deg", 0.0)
        self.observation()
        self.add_on_set_parameters_callback(self.check_parameters)
        self.publisher = self.create_publisher(String, TOPIC, 10)
        self.timer = self.create_timer(0.5, self.publish_identity)
        self.get_logger().info("Simulated identity -> " + TOPIC)

    def observation(self, changes=None):
        values = {key: self.get_parameter(key).value for key in ("user_id", "location", "azimuth_deg")}
        values.update(changes or {})
        return validate_identity(dict(values, timestamp=time.time(), source="mock"))

    def check_parameters(self, parameters):
        try:
            self.observation({p.name: p.value for p in parameters if p.name in ("user_id", "location", "azimuth_deg")})
            return SetParametersResult(successful=True)
        except ValueError as error:
            return SetParametersResult(successful=False, reason=str(error))

    def publish_identity(self):
        self.publisher.publish(String(data=json.dumps(self.observation(), ensure_ascii=False)))


def main(args=None):
    rclpy.init(args=args)
    node = MockSpeakerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()

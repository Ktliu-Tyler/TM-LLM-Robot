"""Run the teammate's ROS executor with its fake actuator and eight-slot layout."""

import argparse
import sys
from pathlib import Path

import rclpy
from rclpy.executors import ExternalShutdownException

from project_a_arm_node.protocol import DEMO_SLOT_OBJECTS, TEAM_LOCATIONS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("team_repo", type=Path)
    args = parser.parse_args()
    team_repo = args.team_repo.resolve()
    if not (team_repo / "arm_node.py").is_file():
        parser.error("team_repo must contain the teammate's arm_node.py")
    sys.path.insert(0, str(team_repo))
    from arm_backend import VisionFakeArm
    from arm_node import ArmNode

    rclpy.init(args=[])
    class EightSlotMock(VisionFakeArm):
        locations = set(TEAM_LOCATIONS)

    node = ArmNode(lambda _owner: EightSlotMock(dict(DEMO_SLOT_OBJECTS)))
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

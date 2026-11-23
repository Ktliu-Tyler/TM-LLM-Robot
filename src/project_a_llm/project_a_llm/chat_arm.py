"""Bounded sequential v1 arm execution from the conversation worker thread."""
import json
import threading
import time
import uuid

from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String


class ChatArm:
    def __init__(self, node):
        self.condition = threading.Condition()
        self.state, self.seen = {}, 0
        self.pending = {}
        self.command = node.create_publisher(String, '/project_a/arm/v1/command', 10)
        self.control = node.create_publisher(String, '/project_a/arm/v1/control', 10)
        node.create_subscription(String, '/project_a/arm/v1/state', self.on_state,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        node.create_subscription(String, '/project_a/arm/v1/event', self.on_event, 100)
        node.create_subscription(String, '/project_a/workbench/arm_result', self.on_result, 100)

    def on_state(self, msg):
        with self.condition:
            self.state, self.seen = json.loads(msg.data), time.monotonic()
            self.condition.notify_all()

    def on_event(self, msg):
        data = json.loads(msg.data)
        with self.condition:
            item = self.pending.get(data.get('request_id'))
            if item is not None and data.get('boot_id') == item['boot']:
                item['events'].append(data)
                if data.get('event') == 'rejected':
                    item['result'] = dict(execution='rejected', error=data.get('error'), terminal=True)
                self.condition.notify_all()

    def on_result(self, msg):
        data = json.loads(msg.data)
        with self.condition:
            item = self.pending.get(data.get('request_id'))
            if item is not None and data.get('boot_id') == item['boot'] and data.get('terminal'):
                item['result'] = data
                self.condition.notify_all()

    def snapshot(self):
        with self.condition:
            return {**self.state, 'online': time.monotonic()-self.seen < 3}

    def execute(self, tasks, actor, turn_id, emit):
        receipts = []
        # Bound an entire voice turn, including batches.
        deadline = time.monotonic() + 300
        for index, task in enumerate(tasks):
            rid = str(uuid.uuid5(uuid.NAMESPACE_URL, f'arm-v1/{turn_id}/{index}/{task}'))
            request = dict(schema_version='1.0', request_id=rid, command='handover',
                sent_at=time.time(), timeout_sec=min(90, max(1, deadline-time.monotonic())), user_id=actor,
                **{k: task[k] for k in ('object_id', 'source_location', 'target_location')})
            with self.condition:
                # Event/DB receipt can precede the next 10 Hz state heartbeat.
                settle = time.monotonic()+2
                while index and self.state.get('active_request_id') == receipts[-1].get('request_id') and time.monotonic()<settle:
                    self.condition.wait(.1)
                state = self.snapshot()
                if not state['online'] or state.get('state') != 'IDLE' or state.get('held_object'):
                    receipts.append(dict(execution='unavailable', object_id=task['object_id'],
                        error='手臂離線、忙碌、持物或故障', state=state))
                    break
                item = dict(boot=state['boot_id'], events=[], result=None)
                self.pending[rid] = item
            try:
                emit('arm_dispatch', api='/project_a/arm/v1/command', command=request)
                self.command.publish(String(data=json.dumps(request, ensure_ascii=False)))
                expires = min(deadline, time.monotonic()+request['timeout_sec']+5)
                while True:
                    with self.condition:
                        events, item['events'] = item['events'], []
                        result = item['result']
                        unavailable = time.monotonic()-self.seen > 3 or self.state.get('boot_id') != item['boot']
                        if not result and not unavailable and time.monotonic() < expires:
                            self.condition.wait(.2)
                    for event in events:
                        emit('arm_progress', result=event)
                    if result:
                        receipts.append({**result, 'object_id': task['object_id']})
                        break
                    if unavailable or time.monotonic() >= expires:
                        self.control.publish(String(data=json.dumps(dict(schema_version='1.0',
                            request_id=str(uuid.uuid4()), command='cancel', target_request_id=rid, sent_at=time.time()))))
                        receipts.append(dict(execution='uncertain', request_id=rid,
                            error='手臂或資料庫回報逾時；已要求取消，禁止自動重送，請查看主控台'))
                        break
                if receipts[-1]['execution'] != 'completed':
                    break
            finally:
                with self.condition:
                    self.pending.pop(rid, None)
        return dict(execution='simulated_completed' if len(receipts) == len(tasks) and
            all(r['execution'] == 'completed' for r in receipts) else 'incomplete',
            receipts=receipts, remaining=len(tasks)-len(receipts), physical_completion=False)

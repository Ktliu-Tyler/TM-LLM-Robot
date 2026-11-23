import sqlite3
import time
import uuid

import pytest

from project_a_llm.arm_sim_core import ArmSimulator
from project_a_llm.arm_tracking import ArmTracking


@pytest.mark.parametrize('fault,expected,outcome', [
    ('none', '交付區', 'completed'),
    ('object_not_found', 'A1', 'failed'),
    ('grasp_failed', 'A1', 'failed'),
    ('place_verification_failed', 'UNKNOWN', 'failed'),
])
def test_confirmed_milestones(fault, expected, outcome):
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE objects(object_id TEXT PRIMARY KEY, location TEXT)')
    db.execute("INSERT INTO objects VALUES ('P01','A1')")
    tracker = ArmTracking(db)
    clock = [0.0]
    receipts, events = [], []
    def receive(event):
        events.append(event)
        result = tracker.consume(event)
        if result:
            receipts.append(result)
    sim = ArmSimulator(publish=receive, clock=lambda: clock[0])
    sim.configure(dict(vision_sec=.1, motion_sec=.1, gripper_sec=.1, fault=fault))
    sim.submit(dict(schema_version='1.0', request_id=str(uuid.uuid4()), sent_at=time.time(),
        command='handover', object_id='P01', source_location='A1', target_location='交付區'))
    assert db.execute('SELECT location FROM objects').fetchone()[0] == 'A1'
    for _ in range(100):
        clock[0] += .1
        sim.tick()
    assert receipts[-1]['execution'] == outcome
    assert db.execute('SELECT location FROM objects').fetchone()[0] == expected
    assert tracker.consume(events[-1]) == receipts[-1]
    assert not tracker.busy()


def test_restart_marks_unfinished_unknown():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE objects(object_id TEXT PRIMARY KEY, location TEXT)')
    db.execute("INSERT INTO objects VALUES ('P01','A1')")
    tracker = ArmTracking(db)
    sim = ArmSimulator(publish=tracker.consume)
    sim.submit(dict(schema_version='1.0', request_id=str(uuid.uuid4()), sent_at=time.time(),
        command='pick', object_id='P01', source_location='A1'))
    tracker = ArmTracking(db)
    assert not tracker.busy()
    assert db.execute('SELECT location FROM objects').fetchone()[0] == 'UNKNOWN'

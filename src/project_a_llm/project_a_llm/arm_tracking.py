"""Durable simulated-arm receipts; only confirmed milestones change inventory."""
import json


class ArmTracking:
    def __init__(self, db):
        self.db = db
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS arm_receipts (boot TEXT, request_id TEXT, request TEXT, seq INTEGER, location TEXT, terminal INTEGER, receipt TEXT, PRIMARY KEY(boot,request_id))')
            # A restarted tracker cannot prove what happened while it was offline.
            self.abandon('TRACKER_RESTARTED')

    def abandon(self, reason):
        receipts = []
        with self.db:
            for row in self.db.execute('SELECT * FROM arm_receipts WHERE terminal=0').fetchall():
                obj = json.loads(row['request']).get('object_id')
                self.db.execute("UPDATE objects SET location='UNKNOWN' WHERE object_id=?", (obj,))
                receipt = dict(schema_version='1.0', boot_id=row['boot'], request_id=row['request_id'],
                    simulated=True, execution='uncertain', error=reason, terminal=True,
                    database_location='UNKNOWN' if obj else None, physical_completion=False)
                self.db.execute('UPDATE arm_receipts SET terminal=1,receipt=? WHERE boot=? AND request_id=?',
                    (json.dumps(receipt), row['boot'], row['request_id']))
                receipts.append(receipt)
        return receipts

    def busy(self):
        return self.db.execute('SELECT 1 FROM arm_receipts WHERE terminal=0 LIMIT 1').fetchone() is not None

    def consume(self, event):
        if event.get('schema_version') != '1.0' or event.get('simulated') is not True:
            return None
        boot, rid, seq = event['boot_id'], event['request_id'], event['seq']
        if not rid:
            return None
        with self.db:
            row = self.db.execute('SELECT * FROM arm_receipts WHERE boot=? AND request_id=?', (boot, rid)).fetchone()
            if row and seq <= row['seq']:
                return json.loads(row['receipt']) if row['receipt'] else None
            if event['event'] == 'accepted' and not row:
                req = event['request']
                obj = self.db.execute('SELECT location FROM objects WHERE object_id=?', (req.get('object_id'),)).fetchone()
                location = obj[0] if obj else None
                expected = 'GRIPPER' if req['command'] == 'place' else req.get('source_location')
                error = None
                if req['command'] != 'home' and (not obj or location != expected):
                    error = 'DATABASE_SOURCE_CONFLICT'
                receipt = dict(schema_version='1.0', boot_id=boot, request_id=rid,
                    simulated=True, execution='tracking_error' if error else 'running',
                    error=error, database_location=location, terminal=bool(error))
                self.db.execute('INSERT INTO arm_receipts VALUES (?,?,?,?,?,?,?)',
                    (boot, rid, json.dumps(req), seq, location, int(bool(error)), json.dumps(receipt)))
                return receipt
            if not row or row['terminal']:
                return json.loads(row['receipt']) if row and row['receipt'] else None
            req = json.loads(row['request'])
            location = row['location']
            target = location
            kind = event['event']
            if kind == 'pick_completed':
                target = 'GRIPPER'
            elif kind == 'place_completed' and event.get('verified') is True:
                target = req.get('target_location')
                if event.get('target_location') != target:
                    raise ValueError('Arm destination does not match request')
            elif kind == 'task_completed' and req.get('object_id'):
                if event.get('held_object') == req['object_id']:
                    target = 'GRIPPER'
                elif location == 'GRIPPER' or event.get('object_location') != location:
                    # Released without confirmed placement (including emergency stop).
                    target = 'UNKNOWN'
            error = None
            if target != location:
                changed = self.db.execute('UPDATE objects SET location=? WHERE object_id=? AND location=?',
                    (target, req.get('object_id'), location))
                if changed.rowcount != 1:
                    error = 'DATABASE_LOCATION_CONFLICT'
                else:
                    location = target
            terminal = kind == 'task_completed' or bool(error)
            if kind == 'task_completed' and event.get('outcome') == 'SUCCEEDED' and req['command'] != 'home':
                expected = 'GRIPPER' if req['command'] == 'pick' else req['target_location']
                if location != expected:
                    error = error or 'MISSING_VERIFIED_MILESTONE'
            receipt = dict(schema_version='1.0', boot_id=boot, request_id=rid, simulated=True,
                execution=('completed' if event.get('outcome') == 'SUCCEEDED' else 'failed') if terminal else 'running',
                outcome=event.get('outcome'), error=error or event.get('error'),
                database_location=location, terminal=terminal, milestone=kind,
                physical_completion=False)
            if error:
                receipt['execution'] = 'tracking_error'
            self.db.execute('UPDATE arm_receipts SET seq=?,location=?,terminal=?,receipt=? WHERE boot=? AND request_id=?',
                (seq, location, int(terminal), json.dumps(receipt), boot, rid))
            return receipt

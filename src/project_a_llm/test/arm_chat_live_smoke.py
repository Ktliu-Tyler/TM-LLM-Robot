"""Real LLM -> Chat -> ROS arm -> durable DB receipt using a disposable DB."""
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
import time
import uuid
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

from project_a_llm.inventory import initialize


def main():
    root = Path(__file__).resolve().parents[3]
    opener = build_opener(ProxyHandler({}))
    with tempfile.TemporaryDirectory(prefix='arm-chat-test-') as folder:
        database = Path(folder)/'workbench.sqlite3'
        with sqlite3.connect(f"file:{root/'data/workbench.sqlite3'}?mode=ro", uri=True) as source:
            with sqlite3.connect(database) as dest:
                source.backup(dest)
                initialize(dest)
                dest.execute("UPDATE objects SET location=home_location")
                dest.execute("""INSERT OR IGNORE INTO objects
                    (object_id,name,owner,location,home_location) VALUES ('LEAD01','筆芯盒','U_B','B2','B2')""")
        env = dict(os.environ, ROS_DOMAIN_ID='95', PROJECT_A_DB=str(database), XDG_STATE_HOME=folder)
        def api(port, path, data=None):
            request = Request(f'http://127.0.0.1:{port}'+path,
                data=None if data is None else json.dumps(data).encode(),
                headers={'Content-Type':'application/json', 'X-Workbench':'1', 'X-Arm-Sim':'1'})
            with opener.open(request, timeout=10) as response:
                return json.load(response)
        def until(fn, seconds=30):
            end = time.monotonic()+seconds
            while time.monotonic()<end:
                try:
                    result = fn()
                    if result:
                        return result
                except OSError:
                    pass
                time.sleep(.1)
            raise AssertionError('Timeout')
        def location(obj):
            with sqlite3.connect(database) as db:
                return db.execute('SELECT location FROM objects WHERE object_id=?', (obj,)).fetchone()[0]
        process = subprocess.Popen(['ros2','run','project_a_llm','admin','--ros-args',
            '-p','port:=19065','-p','chat_port:=19067','-p','arm_port:=19068'], env=env, start_new_session=True)
        try:
            until(lambda: api(19065,'/api/state'))
            for name in ('state','arm_sim','chat'):
                api(19065,'/api/control',dict(node=name,action='start',mode='arm_simulation'))
            until(lambda: api(19068,'/api/state').get('snapshot_available'))
            sid = until(lambda: api(19067,'/api/session',dict(user_id='')))['session_id']
            try:
                api(19067, '/api/session', dict(user_id='U_C'))
                raise AssertionError('Retired user accepted in a new session')
            except HTTPError as error:
                assert error.code == 400
            until(lambda: api(19067,'/api/state?session_id='+sid)['service_ready'])
            api(19068,'/api/config',dict(vision_sec=.3,motion_sec=.4,gripper_sec=.2))
            def turn(text, expected, object_id=None):
                tid = api(19067,'/api/chat',dict(session_id=sid,text=text))['turn_id']
                state = until(lambda: (s if not s['busy'] else None)
                    if (s := api(19067,'/api/state?session_id='+sid)) else None, 240)
                receipts = [e['result'] for e in state['events'] if e.get('turn_id')==tid and e['kind']=='action_result']
                if expected is None:
                    assert not receipts and not state['turns'][-1]['error'], state['turns'][-1]
                    assert location('P01') == 'A1'
                    print('PASS unassigned/unknown identity: no movement, no tool loop', flush=True)
                    return state
                assert receipts and receipts[-1]['execution']==expected, dict(receipts=receipts,
                    turn=state['turns'][-1], tools=[e for e in state['events'] if e.get('turn_id')==tid and e['kind'] in ('tool_end','tool_error')])
                assert not state['turns'][-1]['error'], state['turns'][-1]
                if object_id:
                    assert location(object_id)=='Workbrench'
                print(json.dumps(dict(text=text,receipt=receipts[-1],answer=state['turns'][-1]), ensure_ascii=False), flush=True)
                return receipts[-1]
            turn('幫我把筆從原本的地方拿到桌面。', None)
            unknown = turn('我是員工C。', None)
            assert not unknown['actor']
            turn('我是員工A。', 'simulated_completed','P01')
            assert api(19067,'/api/state?session_id='+sid)['actor']=='U_A'
            turn('幫我把我的橡皮擦拿到工作檯桌面。', 'simulated_completed','E01')
            result = turn('清理桌面。', 'simulated_completed')
            assert len(result.get('store_result', {}).get('stored_objects', [])) >= 2
            assert location('P01')=='A1' and location('E01')=='A4'
            api(19068,'/api/config',dict(fault='object_not_found'))
            turn('把我的筆拿到工作檯桌面。', 'incomplete')
            assert location('P01')=='UNKNOWN'
            print('PASS real LLM, camera store batch, ROS milestones, DB confirmation, object_not_found marks DB UNKNOWN',flush=True)
            with sqlite3.connect(database) as db:
                db.execute("UPDATE objects SET location='A1' WHERE object_id='P01'")
            api(19068,'/api/world',dict(source='demo'))
            api(19068,'/api/config',dict(fault='none'))
            api(19065,'/api/control',dict(node='chat',action='stop'))
            api(19065,'/api/control',dict(node='chat',action='start',use_speaker_identity=True))
            sid = until(lambda: api(19067,'/api/session',dict(user_id='')))['session_id']
            until(lambda: api(19067,'/api/state?session_id='+sid)['service_ready'])
            turn('幫我把筆拿到桌面。', None)
            try:
                api(19067,'/api/identity',dict(session_id=sid,bypass_speaker_identity=True,user_id='U_C'))
                raise AssertionError('Invalid user accepted')
            except HTTPError as error:
                assert error.code==400
            api(19067,'/api/identity',dict(session_id=sid,bypass_speaker_identity=True,user_id='U_A'))
            turn('幫我把我的筆拿到桌面。', 'simulated_completed','P01')
            snapshot=api(19067,'/api/state?session_id='+sid)
            assert snapshot['turns'][-1]['identity_source']=='manual_override'
            api(19067, '/api/identity', dict(session_id=sid, bypass_speaker_identity=True, user_id='U_B'))
            turn('請把我的筆芯盒拿到右交付區。', 'simulated_completed')
            assert location('LEAD01') == 'Place_R'
            api(19067,'/api/identity',dict(session_id=sid,bypass_speaker_identity=False))
            assert api(19067,'/api/state?session_id='+sid)['identity_source']=='speaker'
            tid=api(19067,'/api/chat',dict(session_id=sid,text='幫我把筆歸位。'))['turn_id']
            end=until(lambda: (s if not s['busy'] else None)
                if (s:=api(19067,'/api/state?session_id='+sid)) else None,240)
            assert not end['turns'][-1]['error']
            assert not any(e['kind']=='arm_dispatch' and e.get('turn_id')==tid for e in end['events'])
            assert location('P01')=='Workbrench'
            print('PASS speaker missing blocked; manual override enables arm + DB; invalid user rejected; disable restores speaker gate',flush=True)
        finally:
            os.killpg(process.pid, signal.SIGINT)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


if __name__ == '__main__':
    main()

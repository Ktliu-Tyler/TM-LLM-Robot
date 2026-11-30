import pytest
import sqlite3
from project_a_llm.chat_actions import finish_action
from project_a_llm.chat_core import run_turn, validate_tool
from project_a_llm.inventory import initialize, seed_objects, execute, storage_command
from project_a_llm.workbench_layout import DEMO_USERS, DELIVERY_LOCATIONS


def call(action, **fields):
    return {"function": {"name": "workbench_action", "arguments": {"action": action, **fields}}}


def test_pick_with_destination_becomes_placement():
    args = validate_tool(call("pick", item="筆", location="工作檯桌面"), "U_A")
    assert args["action"] == "place"
    assert args["location"] == "工作檯桌面"


@pytest.mark.parametrize("action", ["pick", "place", "restore", "tidy", "set_home", "move"])
def test_actions_require_actor(action):
    with pytest.raises(ValueError):
        validate_tool(call(action, item="筆", location="A"), "")


def test_simulation_never_dispatches_arm():
    sent = []
    data = {"tasks": [{"object_id": "P01", "source_location": "A", "target_location": "工作檯桌面"}], "simulated": True}
    result = finish_action({"action": "pick"}, "U_A", "turn", data, sent.append, lambda *a, **k: None)
    assert not sent
    assert result["execution"] == "simulated"
    assert result["physical_completion"] is False


def test_dispatch_is_stable_and_not_completion():
    sent = []
    data = {"tasks": [{"object_id": "P01", "source_location": "A", "target_location": "工作檯桌面"}]}
    result = finish_action({"action": "pick"}, "U_A", "turn", data, sent.append, lambda *a, **k: None)
    assert sent[0]["api"] == "place_object"
    assert result["execution"] == "dispatched" and result["physical_completion"] is False
    again = finish_action({"action": "pick"}, "U_A", "turn", data, lambda _: None, lambda *a, **k: None)
    assert again["commands"][0]["task_id"] == sent[0]["task_id"]


@pytest.mark.parametrize("fails", [False, True])
def test_repeated_model_mutation_is_not_reexecuted(fails):
    executed = []
    class Model:
        count = 0
        def stream(self, *a):
            self.count += 1
            return {"role": "assistant", "content": "處理結果"} if self.count == 3 else {
                "role": "assistant", "content": "", "tool_calls": [call("pick", item="筆")]}
    def tool(*a):
        executed.append(a)
        if fails:
            raise TimeoutError("unknown outcome")
        return {"execution": "dispatched", "commands": [{"args": {"object_id": "P01"}}]}
    result = run_turn(Model(), [], "拿筆", "U_A", False, tool, lambda *a, **k: None)
    assert len(executed) == 1
    if not fails:
        assert "尚未收到手臂完成回報" in result[-1]["content"]


@pytest.mark.parametrize("person,expected", [("", {"P01", "R01", "CAL01"}), ("@me", {"P01"})])
def test_tidy_scope_excludes_delivery_area(person, expected):
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        initialize(db)
        db.executemany("INSERT INTO users VALUES (?,?,?)", DEMO_USERS)
        seed_objects(db)
        db.execute("UPDATE objects SET location='工作檯桌面'")
        db.execute("UPDATE objects SET location='右交付區' WHERE object_id='E01'")
        db.commit()
        data = execute(db, dict(action="tidy", item="", location="", person=person), "清理我的桌面", "U_A")
        assert {task["object_id"] for task in data["tasks"]} == expected
        assert all(task["source_location"] == "工作檯桌面" for task in data["tasks"])


def test_legacy_layout_migrates_idempotently():
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
            CREATE TABLE users (user_id TEXT PRIMARY KEY, name TEXT NOT NULL);
            INSERT INTO users VALUES ('U_A', '小安'), ('U_B', '小林');
            CREATE TABLE locations (location TEXT PRIMARY KEY, zone TEXT NOT NULL, capacity INTEGER);
            INSERT INTO locations VALUES ('A1', 'A', 1), ('交付區', '交付區', NULL);
            CREATE TABLE objects (
                object_id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL,
                location TEXT NOT NULL, home_location TEXT REFERENCES locations(location));
            INSERT INTO objects VALUES ('P01', '筆', 'U_A', '交付區', 'A1');
        """)
        initialize(db)
        migrated = list(db.iterdump())
        initialize(db)
        assert list(db.iterdump()) == migrated
        assert db.execute("SELECT user_id, storage_zone FROM users ORDER BY user_id").fetchall() == [
            ("U_A", "A"), ("U_B", "B"), ("U_C", "C")]
        assert db.execute("SELECT * FROM objects").fetchall() == [
            ("P01", "筆", "U_A", "前交付區", "A"), ("CAL01", "計算機", "U_C", "C", "C")]
        assert db.execute("SELECT count(*) FROM locations").fetchone()[0] == 7


def test_storage_zone_accepts_multiple_home_objects():
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        initialize(db)
        db.executemany("INSERT INTO users VALUES (?,?,?)", DEMO_USERS)
        seed_objects(db)
        db.commit()
        query = dict(action="objects", item="", location="A", person="")
        assert {row["object_id"] for row in execute(db, query, "看看Ａ區", "U_A")["objects"]} == {"P01", "E01"}
        phrase = "把筆的預設位置改為Ａ區"
        assert execute(db, storage_command(phrase), phrase, "U_A")["home_location"] == "A"


@pytest.mark.parametrize("spoken,target", zip(("左側交付區", "交付區（前）", "右交付區"), DELIVERY_LOCATIONS))
def test_delivery_plans_use_canonical_targets(spoken, target):
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        initialize(db)
        db.executemany("INSERT INTO users VALUES (?,?,?)", DEMO_USERS)
        seed_objects(db)
        db.commit()
        phrase = "把我的計算機放到" + spoken
        assert execute(db, storage_command(phrase), phrase, "U_C") == {
            "tasks": [{"object_id": "CAL01", "source_location": "C", "target_location": target}]}
        db.rollback()
        phrase = "把計算機放到交付區"
        with pytest.raises(ValueError, match="明確指定"):
            execute(db, storage_command(phrase), phrase, "U_C")
        db.rollback()
        phrase = "把計算機的預設位置改為B"
        with pytest.raises(ValueError, match="物主的 C 區"):
            execute(db, storage_command(phrase), phrase, "U_C")

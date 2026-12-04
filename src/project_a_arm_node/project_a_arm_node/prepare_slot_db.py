"""Create a separate eight-slot SQLite database for the LAN test panel."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from project_a_arm_node.protocol import DEMO_SLOT_OBJECTS, STORAGE_SLOTS, STORAGE_ZONES, TEAM_LOCATIONS


def copy_for_slots(source, target):
    source = source.resolve()
    target = target.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    # Refuse to replace a prior test database or the source database.
    target.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(target)) as test_db:
                original.backup(test_db)
                test_db.execute("PRAGMA foreign_keys=ON")
                with test_db:
                    test_db.executemany(
                        """INSERT INTO locations(location, zone, capacity) VALUES (?, ?, 1)
                           ON CONFLICT(location) DO UPDATE SET zone=excluded.zone, capacity=1""",
                        [(slot, slot[0]) for slot in STORAGE_SLOTS],
                    )
                    records = test_db.execute(
                        "SELECT object_id, location, home_location FROM objects ORDER BY object_id"
                    ).fetchall()
                    if not records:
                        raise ValueError("The source database has no registered objects")
                    occupied = {"location": set(), "home_location": set()}
                    for obj, location, home in records:
                        proposed = {"location": location, "home_location": home}
                        for field, value in proposed.items():
                            if value in STORAGE_ZONES:
                                slot = DEMO_SLOT_OBJECTS.get(obj)
                                if not slot or slot[0] != value:
                                    raise ValueError(f"Choose an exact slot for {obj} {field} ({value}) in a test copy")
                                proposed[field] = slot
                            if proposed[field] in STORAGE_SLOTS:
                                if proposed[field] in occupied[field]:
                                    raise ValueError(f"Shared slot {proposed[field]} in {field}")
                                occupied[field].add(proposed[field])
                        if (proposed["location"] not in (*TEAM_LOCATIONS, "GRIPPER", "UNKNOWN")
                                or (proposed["home_location"] is not None
                                    and proposed["home_location"] not in STORAGE_SLOTS)):
                            raise ValueError(f"Invalid eight-slot inventory record for {obj}")
                        test_db.execute(
                            "UPDATE objects SET location=?, home_location=? WHERE object_id=?",
                            (proposed["location"], proposed["home_location"], obj),
                        )
                    test_db.execute("DELETE FROM locations WHERE location IN (?, ?)", STORAGE_ZONES)
    except (OSError, sqlite3.Error, ValueError):
        target.unlink(missing_ok=True)
        raise


def create_demo(target):
    """Make a reproducible fixture for operators with only the Git checkout."""
    target.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("""CREATE TABLE objects (
                object_id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL,
                location TEXT NOT NULL, home_location TEXT
            )""")
            db.execute("""CREATE TABLE locations (
                location TEXT PRIMARY KEY, zone TEXT NOT NULL, capacity INTEGER
            )""")
            db.executemany("INSERT INTO locations VALUES (?, ?, ?)", [
                (name, name[0], 1) if name in STORAGE_SLOTS else (name, name, None)
                for name in TEAM_LOCATIONS
            ])
            labels = {"P01": "筆", "E01": "橡皮擦", "R01": "尺", "CAL01": "計算機"}
            db.executemany("INSERT INTO objects VALUES (?, ?, ?, ?, ?)", [
                (obj, labels[obj], f"U_{slot[0]}", slot, slot)
                for obj, slot in DEMO_SLOT_OBJECTS.items()
            ])
    except (OSError, sqlite3.Error):
        target.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    input_mode = parser.add_mutually_exclusive_group(required=True)
    input_mode.add_argument("--source", type=Path)
    input_mode.add_argument("--demo", action="store_true", help="Create the four sample objects")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.demo:
            create_demo(args.output)
        else:
            copy_for_slots(args.source, args.output)
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(f"Eight-slot test database: {args.output.resolve()}")


if __name__ == "__main__":
    main()

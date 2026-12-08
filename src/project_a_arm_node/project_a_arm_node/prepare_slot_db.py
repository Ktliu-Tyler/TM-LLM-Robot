"""Create a separate eight-slot SQLite database for the LAN test panel."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from project_a_arm_node.protocol import (
    TEAM_LOCATIONS, migrate_inventory_positions,
)
from project_a_arm_node.workbench_db import create_tables, ensure_locations, seed_workbench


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
                    ensure_locations(test_db)
                    records = test_db.execute(
                        "SELECT object_id, location, home_location FROM objects ORDER BY object_id"
                    ).fetchall()
                    if not records:
                        raise ValueError("The source database has no registered objects")
                    test_db.executemany(
                        "UPDATE objects SET location=?, home_location=? WHERE object_id=?",
                        migrate_inventory_positions(records),
                    )
                    markers = ",".join("?" for _ in TEAM_LOCATIONS)
                    test_db.execute(f"DELETE FROM locations WHERE location NOT IN ({markers})", TEAM_LOCATIONS)
    except (OSError, sqlite3.Error, ValueError):
        target.unlink(missing_ok=True)
        raise


def create_demo(target):
    """Make a reproducible fixture for operators with only the Git checkout."""
    target.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            create_tables(db)
            ensure_locations(db)
            seed_workbench(db)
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

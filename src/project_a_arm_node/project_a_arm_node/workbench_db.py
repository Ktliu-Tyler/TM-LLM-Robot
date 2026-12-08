"""Shared SQLite schema and seed for Project A workbench fixtures and Inventory."""

from project_a_arm_node.protocol import DEFAULT_INVENTORY, DEFAULT_USERS, LOCATION_ROWS, STORAGE_ZONES


STORAGE_ZONE_COLUMN = "TEXT CHECK(storage_zone IN (" + ", ".join(repr(zone) for zone in STORAGE_ZONES) + "))"


def create_tables(db):
    db.execute(f"""CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY, name TEXT NOT NULL, storage_zone {STORAGE_ZONE_COLUMN}
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS locations (
        location TEXT PRIMARY KEY, zone TEXT NOT NULL, capacity INTEGER
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS objects (
        object_id TEXT PRIMARY KEY, name TEXT NOT NULL,
        owner TEXT NOT NULL REFERENCES users(user_id), location TEXT NOT NULL,
        home_location TEXT REFERENCES locations(location)
    )""")


def ensure_locations(db):
    db.executemany(
        """INSERT INTO locations(location, zone, capacity) VALUES (?, ?, ?)
           ON CONFLICT(location) DO UPDATE SET zone=excluded.zone, capacity=excluded.capacity
           WHERE zone IS NOT excluded.zone OR capacity IS NOT excluded.capacity""",
        LOCATION_ROWS,
    )


def seed_objects(db):
    db.executemany(
        "INSERT INTO objects(object_id, name, owner, location, home_location) VALUES (?, ?, ?, ?, ?)",
        [(*record, record[-1]) for record in DEFAULT_INVENTORY],
    )


def seed_workbench(db):
    db.executemany("INSERT INTO users(user_id, name, storage_zone) VALUES (?, ?, ?)", DEFAULT_USERS)
    seed_objects(db)

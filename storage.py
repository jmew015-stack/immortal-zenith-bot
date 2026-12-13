import sqlite3
import csv
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


class Storage:
    def __init__(self, path: str = "stats.db"):
        self.path = Path(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self):
        c = self.conn.cursor()
        c.execute("""CREATE TABLE IF NOT EXISTS battles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT, enemy_name TEXT, result TEXT,
            hp_min INTEGER, hp_last INTEGER, hp_max INTEGER, duration INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS rewards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            battle_id INTEGER, timestamp TEXT,
            category TEXT, name TEXT, rank TEXT, quantity INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS weapon_xp (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            battle_id INTEGER, timestamp TEXT,
            weapon_type TEXT, xp_gained INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS technique_mastery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            battle_id INTEGER, timestamp TEXT,
            technique_name TEXT, technique_slot INTEGER,
            level_before INTEGER, level_after INTEGER, uses_count INTEGER)""")
        self.conn.commit()

    def add_battle(self, enemy: str, result: str, hp_min: int, hp_last: int,
                   hp_max: int, duration: int) -> int:
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO battles (timestamp, enemy_name, result, hp_min, hp_last, hp_max, duration) "
            "VALUES (?,?,?,?,?,?,?)",
            (datetime.now().isoformat(), enemy, result, hp_min, hp_last, hp_max, duration),
        )
        self.conn.commit()
        return c.lastrowid

    def add_reward(self, battle_id: int, category: str, name: str,
                   rank: Optional[str] = None, quantity: int = 1):
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO rewards (battle_id, timestamp, category, name, rank, quantity) "
            "VALUES (?,?,?,?,?,?)",
            (battle_id, datetime.now().isoformat(), category, name, rank, quantity),
        )
        self.conn.commit()

    def add_weapon_xp(self, battle_id: int, weapon: str, xp: int):
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO weapon_xp (battle_id, timestamp, weapon_type, xp_gained) "
            "VALUES (?,?,?,?)",
            (battle_id, datetime.now().isoformat(), weapon, xp),
        )
        self.conn.commit()

    def add_mastery(self, battle_id: int, name: str, slot: int,
                    lvl_before: int, lvl_after: int, uses: int):
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO technique_mastery "
            "(battle_id, timestamp, technique_name, technique_slot, level_before, level_after, uses_count) "
            "VALUES (?,?,?,?,?,?,?)",
            (battle_id, datetime.now().isoformat(), name, slot, lvl_before, lvl_after, uses),
        )
        self.conn.commit()

    def export_csv(self, path: str):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["type", "time", "category", "name", "rank", "quantity"])
            c = self.conn.cursor()
            c.execute("SELECT timestamp, category, name, rank, quantity FROM rewards ORDER BY timestamp")
            for r in c.fetchall():
                w.writerow(["reward", *r])
            c.execute("SELECT timestamp, enemy_name, result, hp_min, hp_last, hp_max, duration FROM battles ORDER BY timestamp")
            for r in c.fetchall():
                w.writerow(["battle", *r])

    def close(self):
        self.conn.close()

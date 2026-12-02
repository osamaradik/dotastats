"""Работа с базой данных SQLite."""
import os
import re
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS heroes (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    localized_name TEXT NOT NULL,
    primary_attr TEXT NOT NULL,          -- str / agi / int / all
    attack_type TEXT,
    roles TEXT NOT NULL DEFAULT '',      -- роли через запятую
    img TEXT,
    base_health REAL, base_mana REAL, base_armor REAL,
    attack_min REAL, attack_max REAL,
    base_str REAL, base_agi REAL, base_int REAL,
    str_gain REAL, agi_gain REAL, int_gain REAL,
    attack_range REAL, move_speed REAL
);
CREATE TABLE IF NOT EXISTS hero_stats (
    hero_id INTEGER NOT NULL REFERENCES heroes(id),
    patch TEXT NOT NULL,
    picks INTEGER NOT NULL,
    wins INTEGER NOT NULL,
    PRIMARY KEY (hero_id, patch)
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,
    name TEXT NOT NULL,
    cost INTEGER,
    img TEXT,
    notes TEXT,
    components TEXT NOT NULL DEFAULT ''  -- ключи компонентов через запятую
);
CREATE TABLE IF NOT EXISTS patches (
    name TEXT PRIMARY KEY,
    date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS patch_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patch TEXT NOT NULL,
    kind TEXT NOT NULL,                  -- hero / item
    target_name TEXT NOT NULL,
    category TEXT NOT NULL,              -- buff / nerf / rework / change
    text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'admin' -- admin (внесено вручную) / import (загружено автоматически)
);
CREATE TABLE IF NOT EXISTS hero_builds (
    hero_id INTEGER NOT NULL REFERENCES heroes(id),
    phase TEXT NOT NULL,                 -- start_game_items / early_game_items / mid_game_items / late_game_items
    item_id INTEGER NOT NULL,
    uses INTEGER NOT NULL,
    PRIMARY KEY (hero_id, phase, item_id)
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE INDEX IF NOT EXISTS idx_heroes_name ON heroes(localized_name);
CREATE INDEX IF NOT EXISTS idx_changes_patch ON patch_changes(patch);
"""


def connect(path):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(path):
    conn = connect(path)
    conn.executescript(SCHEMA)
    # миграция для баз, созданных первой версией проекта (без столбца source)
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(patch_changes)")]
    if "source" not in cols:
        conn.execute("ALTER TABLE patch_changes ADD COLUMN source TEXT NOT NULL DEFAULT 'admin'")
    conn.commit()
    conn.close()


def patch_key(name):
    """Ключ сортировки патчей: '7.41f' -> (7, 41, 'f'). Нестандартные названия идут в начало."""
    m = re.match(r"^(\d+)\.(\d+)([a-z]*)$", name or "")
    if not m:
        return (-1, 0, name or "")
    return (int(m.group(1)), int(m.group(2)), m.group(3))


def set_meta(conn, key, value):
    conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default

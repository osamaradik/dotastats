"""Демонстрационные данные для запуска БЕЗ интернета.

ВАЖНО: значения героев приблизительные, патчи и изменения вымышленные ("DEMO"), статистика
случайная. Они нужны только чтобы сайт можно было показать без доступа к OpenDota.
Реальные данные загружаются командой:  python manage.py update
"""
import random

from db import connect, init_db, set_meta

# id, name, localized_name, attr, attack_type, roles, str, agi, int, str_gain, agi_gain, int_gain, armor, att_min, att_max, range, speed
HEROES = [
    (2, "axe", "Axe", "str", "Melee", "Initiator,Durable,Disabler,Jungler", 25, 20, 18, 2.8, 2.2, 1.6, 0, 29, 33, 150, 310),
    (1, "antimage", "Anti-Mage", "agi", "Melee", "Carry,Escape,Nuker", 21, 24, 12, 1.6, 2.8, 1.8, 0, 29, 33, 150, 310),
    (8, "juggernaut", "Juggernaut", "agi", "Melee", "Carry,Pusher,Escape", 22, 26, 14, 2.2, 2.8, 1.4, 0, 33, 37, 150, 300),
    (14, "pudge", "Pudge", "str", "Melee", "Disabler,Initiator,Durable,Nuker", 25, 14, 16, 3.2, 1.5, 1.5, 1, 27, 33, 150, 280),
    (11, "nevermore", "Shadow Fiend", "agi", "Ranged", "Carry,Nuker", 21, 20, 18, 2.5, 2.0, 2.0, 0, 20, 26, 500, 320),
    (74, "invoker", "Invoker", "all", "Ranged", "Carry,Nuker,Disabler,Escape,Pusher", 22, 14, 20, 2.0, 2.0, 2.5, 0, 23, 29, 600, 280),
    (5, "crystal_maiden", "Crystal Maiden", "int", "Ranged", "Support,Disabler,Nuker", 16, 16, 18, 2.0, 1.5, 3.3, 0, 27, 29, 600, 280),
    (86, "rubick", "Rubick", "int", "Ranged", "Support,Disabler,Nuker", 18, 21, 25, 2.2, 1.8, 3.0, 1, 26, 32, 550, 290),
    (35, "sniper", "Sniper", "agi", "Ranged", "Carry", 19, 21, 15, 1.8, 3.2, 1.8, 0, 36, 42, 550, 290),
    (36, "necrolyte", "Necrophos", "int", "Ranged", "Carry,Support,Durable,Nuker,Disabler", 19, 18, 23, 2.2, 1.8, 2.5, 0, 32, 40, 450, 285),
]
ITEMS = [
    (1, "blink", "Blink Dagger", 2250, "Позволяет мгновенно переместиться на короткое расстояние.", ""),
    (2, "magic_wand", "Magic Wand", 450, "Накапливает заряды и восстанавливает здоровье и ману.", "branches,branches,magic_stick"),
    (3, "black_king_bar", "Black King Bar", 3975, "Даёт иммунитет к магии на короткое время.", "ogre_axe,mithril_hammer"),
    (4, "boots", "Boots of Speed", 500, "Базовые ботинки, увеличивают скорость передвижения.", ""),
    (5, "force_staff", "Force Staff", 2200, "Толкает цель на небольшое расстояние.", "staff_of_wizardry,ring_of_regen"),
    (6, "aghanims_shard", "Aghanim's Shard", 1400, "Улучшает способности героя.", ""),
]
PATCHES = [("DEMO 1.0", "2025-01-10"), ("DEMO 1.1", "2025-03-20")]
CHANGES = [
    ("DEMO 1.1", "hero", "Axe", "buff", "Демо: увеличена базовая сила."),
    ("DEMO 1.1", "hero", "Pudge", "nerf", "Демо: уменьшено время перезарядки на вымышленное значение."),
    ("DEMO 1.1", "hero", "Invoker", "rework", "Демо: переработана одна из способностей."),
    ("DEMO 1.1", "item", "Blink Dagger", "nerf", "Демо: увеличена перезарядка."),
    ("DEMO 1.0", "hero", "Sniper", "buff", "Демо: увеличена дальность атаки."),
    ("DEMO 1.0", "item", "Magic Wand", "buff", "Демо: больше зарядов при использовании."),
]


def seed(db_path):
    init_db(db_path)
    conn = connect(db_path)
    rng = random.Random(42)
    for (hid, name, loc, attr, atype, roles, s, a, i, sg, ag, ig, arm, amin, amax, rng_, spd) in HEROES:
        conn.execute("INSERT OR REPLACE INTO heroes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (hid, f"npc_dota_hero_{name}", loc, attr, atype, roles,
                      f"/apps/dota2/images/dota_react/heroes/{name}.png",
                      120 + s * 22, 75 + i * 12, arm, amin, amax, s, a, i, sg, ag, ig, rng_, spd))
        for patch, _ in PATCHES:
            picks = rng.randint(8000, 30000)
            conn.execute("INSERT OR REPLACE INTO hero_stats VALUES (?,?,?,?)",
                         (hid, patch, picks, int(picks * rng.uniform(0.46, 0.55))))
    for iid, key, name, cost, notes, comps in ITEMS:
        conn.execute("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?)",
                     (iid, key, name, cost, f"/apps/dota2/images/dota_react/items/{key}.png", notes, comps))
    conn.executemany("INSERT OR REPLACE INTO patches VALUES (?,?)", PATCHES)
    for hid, *_ in HEROES:  # демо-сборки: случайные предметы из демо-каталога
        for phase in ("start_game_items", "early_game_items", "mid_game_items", "late_game_items"):
            for iid, *_ in rng.sample(ITEMS, 4):
                conn.execute("INSERT OR REPLACE INTO hero_builds VALUES (?,?,?,?)", (hid, phase, iid, rng.randint(200, 5000)))
    if conn.execute("SELECT COUNT(*) FROM patch_changes").fetchone()[0] == 0:
        conn.executemany("INSERT INTO patch_changes(patch,kind,target_name,category,text) VALUES (?,?,?,?,?)", CHANGES)
    set_meta(conn, "last_update", "демо-данные (не загружены из OpenDota)")
    conn.commit()
    conn.close()

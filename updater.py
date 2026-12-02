"""Модуль загрузки данных: забирает героев, предметы и патчи из OpenDota API и сохраняет в БД.

Если API недоступно или вернуло некорректные данные, старые данные в БД остаются нетронутыми,
а причина ошибки записывается в таблицу meta (её показывает админ-панель).
"""
import logging
from datetime import datetime, timezone

import requests

import config
from db import connect, init_db, set_meta

log = logging.getLogger("updater")
RANKS = range(1, 9)  # рейтинговые группы OpenDota: 1 — Herald ... 8 — Immortal


def fetch_json(path):
    resp = requests.get(f"{config.OPENDOTA_URL}{path}", timeout=config.REQUEST_TIMEOUT)
    resp.raise_for_status()
    return resp.json()


def parse_heroes(raw):
    """Проверка и приведение данных героев. Некорректные записи пропускаются."""
    heroes, stats = [], []
    for h in raw:
        if not isinstance(h, dict) or not h.get("id") or not h.get("localized_name"):
            continue
        heroes.append((
            h["id"], h.get("name", ""), h["localized_name"], h.get("primary_attr", "all"),
            h.get("attack_type"), ",".join(h.get("roles") or []), h.get("img"),
            h.get("base_health"), h.get("base_mana"), h.get("base_armor"),
            h.get("base_attack_min"), h.get("base_attack_max"),
            h.get("base_str"), h.get("base_agi"), h.get("base_int"),
            h.get("str_gain"), h.get("agi_gain"), h.get("int_gain"),
            h.get("attack_range"), h.get("move_speed"),
        ))
        picks = sum(int(h.get(f"{r}_pick") or 0) for r in RANKS)
        wins = sum(int(h.get(f"{r}_win") or 0) for r in RANKS)
        if wins <= picks:
            stats.append((h["id"], picks, wins))
    return heroes, stats


def parse_items(raw):
    items = []
    for key, it in raw.items():
        if not isinstance(it, dict) or not it.get("dname") or key.startswith("recipe_"):
            continue
        items.append((it.get("id"), key, it["dname"], it.get("cost"), it.get("img"),
                      it.get("notes") or "", ",".join(it.get("components") or [])))
    return items


def parse_patches(raw):
    return [(p["name"], str(p["date"])[:10]) for p in raw if p.get("name") and p.get("date")]


def update_all(db_path=None):
    """Полное обновление. Возвращает (успех, сообщение)."""
    db_path = db_path or config.DATABASE
    init_db(db_path)
    conn = connect(db_path)
    try:
        heroes, stats = parse_heroes(fetch_json("/heroStats"))
        items = parse_items(fetch_json("/constants/items"))
        patches = parse_patches(fetch_json("/constants/patch"))
        if not heroes:
            raise ValueError("API вернуло пустой список героев")

        conn.executemany("INSERT OR REPLACE INTO heroes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", heroes)
        conn.executemany("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?)", items)
        conn.executemany("INSERT OR REPLACE INTO patches VALUES (?,?)", patches)

        # статистика сохраняется под последним патчем; со временем накапливается история по патчам
        if patches:
            latest = max(patches, key=lambda p: p[1])[0]
            conn.executemany("INSERT OR REPLACE INTO hero_stats VALUES (?,?,?,?)",
                             [(hid, latest, pk, w) for hid, pk, w in stats])
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        set_meta(conn, "last_update", now)
        set_meta(conn, "last_error", "")
        conn.commit()
        msg = f"Обновлено: героев {len(heroes)}, предметов {len(items)}, патчей {len(patches)}"
        log.info(msg)
        return True, msg
    except Exception as exc:  # сеть, формат ответа, БД — данные в БД остаются прежними
        conn.rollback()
        set_meta(conn, "last_error", f"{type(exc).__name__}: {exc}")
        conn.commit()
        log.warning("Обновление не удалось: %s", exc)
        return False, f"Не удалось обновить данные: {exc}"
    finally:
        conn.close()

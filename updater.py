"""Модуль загрузки данных: герои, предметы, патчи, тексты патчей и популярные сборки.

Источники:
  * OpenDota API: герои, статистика, предметы, список патчей, популярные предметы героев;
  * dotaconstants (проект OpenDota): тексты изменений патчей (patchnotes.json).

Если источник недоступен или вернул некорректные данные, старые данные в БД остаются нетронутыми,
а причина ошибки записывается в таблицу meta (её показывает админ-панель).
"""
import logging
import re
import threading
import time

import requests

import config
from db import connect, init_db, patch_key, set_meta

log = logging.getLogger("updater")
RANKS = range(1, 9)  # рейтинговые группы OpenDota: 1 — Herald ... 8 — Immortal
HEADERS = {"User-Agent": "DotaStats-student-project"}
PATCHNOTES_URLS = [
    "https://raw.githubusercontent.com/odota/dotaconstants/master/build/patchnotes.json",
    "https://unpkg.com/dotaconstants/build/patchnotes.json",
    "https://cdn.jsdelivr.net/npm/dotaconstants/build/patchnotes.json",
]
PHASES = ("start_game_items", "early_game_items", "mid_game_items", "late_game_items")
_lock = threading.Lock()


def fetch_json(path):
    resp = requests.get(f"{config.OPENDOTA_URL}{path}", timeout=config.REQUEST_TIMEOUT, headers=HEADERS)
    resp.raise_for_status()
    return resp.json()


def fetch_patchnotes():
    """Тексты патчей: пробуем несколько зеркал по очереди."""
    last = None
    for url in PATCHNOTES_URLS:
        try:
            resp = requests.get(url, timeout=60, headers=HEADERS)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            last = exc
    raise last


# ---------- разбор данных ----------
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


_TAG = re.compile(r"<[^>]+>")
_REWORK = re.compile(r"\b(rework|reworked|new item|new hero)\b", re.I)


def clean_line(text):
    """Убирает HTML-теги и служебные приставки из строк патчноутов."""
    s = _TAG.sub(" ", str(text)).replace("&nbsp;", " ")
    s = re.sub(r"^\s*(General:)?Default:\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" :\t")
    return "" if not s or set(s) <= set("-–— ") else s


def _pretty(key):
    return key.replace("_", " ").title()


NAME_KEYS = ("name", "dname", "localized_name", "hero", "item", "key", "id")


def _lines(value):
    """Все строки из произвольно вложенной структуры (строка, список, словарь)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _lines(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _lines(v)


def _entries(container):
    """Пары (ключ, содержимое): из словаря или из списка словарей/строк (формат источника менялся)."""
    if isinstance(container, dict):
        return list(container.items())
    out = []
    if isinstance(container, list):
        for el in container:
            if isinstance(el, dict):
                name = next((str(el[k]) for k in NAME_KEYS if isinstance(el.get(k), (str, int)) and el.get(k) != ""), "")
                out.append((name, {k: v for k, v in el.items() if k not in NAME_KEYS}))
            elif isinstance(el, str):
                out.append(("", el))
    return out


def parse_patchnotes(raw, hero_names=None, item_names=None):
    """patchnotes.json -> список (патч, тип, объект, категория, текст).

    Основная структура источника: {"7_41": {"general": [...], "items": {ключ: [...]}, "heroes": {ключ: {раздел: [...]}}}},
    но у новых патчей вложенность другая, поэтому строки собираются обходом любой структуры.
    """
    hero_names, item_names = hero_names or {}, item_names or {}
    rows, seen = [], set()

    def add(patch, kind, target, line):
        text = clean_line(line)
        if not text:
            return
        key = (patch, kind, target, text)
        if key in seen:
            return
        seen.add(key)
        rows.append((patch, kind, target, "rework" if _REWORK.search(text) else "change", text))

    for pkey, body in raw.items():
        if not isinstance(body, dict):
            continue
        patch = pkey.replace("_", ".")
        try:
            for line in _lines(body.get("general")):
                add(patch, "general", "Общее", line)
            for ikey, content in _entries(body.get("items")):
                target = item_names.get(ikey) or (_pretty(ikey) if ikey else "Общее")
                for line in _lines(content):
                    add(patch, "item", target, line)
            for hkey, content in _entries(body.get("heroes")):
                target = hero_names.get(hkey) or (_pretty(hkey) if hkey else "Общее")
                for line in _lines(content):
                    add(patch, "hero", target, line)
        except Exception as exc:  # один необычный патч не должен ломать загрузку остальных
            log.warning("Патч %s пропущен: %s", pkey, exc)
    return rows


def parse_builds(hero_id, data, top=12):
    """itemPopularity -> список (hero_id, фаза, id предмета, число покупок)."""
    rows = []
    if not isinstance(data, dict):
        return rows
    for phase in PHASES:
        block = data.get(phase) or {}
        pairs = []
        for item_id, uses in block.items():
            try:
                pairs.append((int(item_id), int(uses)))
            except (TypeError, ValueError):
                continue
        pairs.sort(key=lambda p: p[1], reverse=True)
        rows += [(hero_id, phase, i, u) for i, u in pairs[:top] if u > 0]
    return rows


# ---------- обновление ----------
def import_patchnotes(conn, raw):
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Источник патчей вернул пустой или некорректный ответ")
    hero_names = {r["name"].replace("npc_dota_hero_", ""): r["localized_name"]
                  for r in conn.execute("SELECT name, localized_name FROM heroes")}
    item_names = {r["key"]: r["name"] for r in conn.execute("SELECT key, name FROM items")}
    rows = parse_patchnotes(raw, hero_names, item_names)
    if not rows:
        raise ValueError("не удалось распознать формат файла патчей")
    # заменяем только автоматически загруженные записи; внесённое вручную остаётся
    conn.execute("DELETE FROM patch_changes WHERE source = 'import'")
    conn.executemany("INSERT INTO patch_changes(patch, kind, target_name, category, text, source) "
                     "VALUES (?,?,?,?,?, 'import')", rows)
    for pkey in raw:
        conn.execute("INSERT OR IGNORE INTO patches(name, date) VALUES (?, '')", (pkey.replace("_", "."),))
    return len(rows)


def update_all(db_path=None):
    """Герои, предметы, патчи, статистика и тексты патчей. Возвращает (успех, сообщение)."""
    from datetime import datetime, timezone
    db_path = db_path or config.DATABASE
    init_db(db_path)
    conn = connect(db_path)
    warnings = []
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
            latest = max(patches, key=lambda p: patch_key(p[0]))[0]
            conn.executemany("INSERT OR REPLACE INTO hero_stats VALUES (?,?,?,?)",
                             [(hid, latest, pk, w) for hid, pk, w in stats])
        set_meta(conn, "last_update", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
        conn.commit()
    except Exception as exc:  # сеть, формат ответа, БД — данные в БД остаются прежними
        conn.rollback()
        set_meta(conn, "last_error", f"{type(exc).__name__}: {exc}")
        conn.commit()
        conn.close()
        log.warning("Обновление не удалось: %s", exc)
        return False, f"Не удалось обновить данные: {exc}"

    n_notes = 0
    try:
        n_notes = import_patchnotes(conn, fetch_patchnotes())
        conn.commit()
    except Exception as exc:
        conn.rollback()
        warnings.append(f"тексты патчей не загружены ({type(exc).__name__}: {exc})")
    set_meta(conn, "last_error", "; ".join(warnings))
    conn.commit()
    conn.close()
    msg = f"Обновлено: героев {len(heroes)}, предметов {len(items)}, патчей {len(patches)}, записей об изменениях {n_notes}"
    if warnings:
        msg += ". Внимание: " + "; ".join(warnings)
    log.info(msg)
    return True, msg


def update_builds(db_path=None, delay=1.1, progress=None):
    """Популярные предметы каждого героя (OpenDota: /heroes/{id}/itemPopularity).

    У бесплатного API лимит ~60 запросов в минуту, поэтому между запросами пауза: ~2,5 минуты на всех героев.
    """
    db_path = db_path or config.DATABASE
    init_db(db_path)
    conn = connect(db_path)
    ids = [r[0] for r in conn.execute("SELECT id FROM heroes ORDER BY id")]
    done, failed = 0, 0
    try:
        for n, hid in enumerate(ids, 1):
            try:
                try:
                    data = fetch_json(f"/heroes/{hid}/itemPopularity")
                except requests.HTTPError as exc:
                    if exc.response is not None and exc.response.status_code == 429:
                        time.sleep(30)  # превышен лимит — ждём и пробуем ещё раз
                        data = fetch_json(f"/heroes/{hid}/itemPopularity")
                    else:
                        raise
                rows = parse_builds(hid, data)
                if rows:
                    conn.execute("DELETE FROM hero_builds WHERE hero_id = ?", (hid,))
                    conn.executemany("INSERT OR REPLACE INTO hero_builds VALUES (?,?,?,?)", rows)
                    conn.commit()
                    done += 1
                failed = 0
            except Exception as exc:
                failed += 1
                log.warning("Сборки героя %s не загружены: %s", hid, exc)
                if failed >= 5:  # источник явно недоступен — не мучаем его дальше
                    raise RuntimeError("пять ошибок подряд, загрузка сборок остановлена") from exc
            if progress:
                progress(n, len(ids))
            time.sleep(delay)
        set_meta(conn, "builds_update", time.strftime("%Y-%m-%d %H:%M"))
        conn.commit()
        return True, f"Сборки загружены для {done} героев"
    except Exception as exc:
        conn.rollback()
        set_meta(conn, "last_error", f"Сборки: {exc}")
        conn.commit()
        return False, f"Сборки загружены частично ({done} героев): {exc}"
    finally:
        conn.close()


def update_everything(db_path=None, builds=True, progress=None):
    ok, msg = update_all(db_path)
    if ok and builds:
        ok2, msg2 = update_builds(db_path, progress=progress)
        return ok and ok2, f"{msg}. {msg2}"
    return ok, msg


def start_update_async(db_path=None):
    """Запуск полного обновления в фоне. Возвращает False, если оно уже идёт."""
    if not _lock.acquire(blocking=False):
        return False

    def job():
        try:
            update_everything(db_path)
        finally:
            _lock.release()

    threading.Thread(target=job, daemon=True, name="data-updater").start()
    return True

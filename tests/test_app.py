"""Автотесты (запуск: python -m unittest discover -s tests -v). Соответствуют чек-листу из лабораторной 9."""
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import updater  # noqa: E402
from app import create_app  # noqa: E402
from seed_data import seed  # noqa: E402


def query(db, sql, params=()):
    """Запрос к БД с обязательным закрытием файла (на Windows занятый файл нельзя удалить)."""
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql, params).fetchall()


def execute(db, sql, params=()):
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(sql, params)
        conn.commit()


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = os.path.join(self.tmp.name, "t.db")
        seed(self.db)
        self.app = create_app({"TESTING": True, "DATABASE": self.db, "ADMIN_PASSWORD": "pw"})
        self.c = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def get_text(self, url, status=200):
        r = self.c.get(url)
        self.assertEqual(r.status_code, status, url)
        return r.get_data(as_text=True)

    # --- страницы ---
    def test_main_pages_open(self):
        for url in ("/", "/heroes", "/items", "/patches", "/compare", "/search?q=axe"):
            self.get_text(url)

    def test_hero_page_and_patch_switch(self):
        t = self.get_text("/hero/2")
        self.assertIn("Axe", t)
        self.assertIn("Винрейт", t)
        self.assertIn("Данные обновлены", t)
        self.get_text("/hero/2?patch=DEMO 1.0")

    def test_hero_builds_shown(self):
        t = self.get_text("/hero/2")
        self.assertIn("Популярные сборки", t)
        self.assertIn("Ранняя игра", t)

    def test_item_page_shows_buyers(self):
        self.assertIn("Чаще всего покупают", self.get_text("/item/1"))

    def test_patch_sorting_is_natural(self):
        from db import patch_key
        names = ["7.9", "7.41", "7.41f", "7.41a", "7.5", "DEMO 1.0"]
        self.assertEqual(sorted(names, key=patch_key, reverse=True), ["7.41f", "7.41a", "7.41", "7.9", "7.5", "DEMO 1.0"])

    def test_unknown_hero_404(self):
        self.get_text("/hero/999999", 404)

    # --- фильтры ---
    def test_filter_by_attr(self):
        t = self.get_text("/heroes?attr=int")
        self.assertIn("Crystal Maiden", t)
        self.assertNotIn("Juggernaut", t)

    def test_filter_by_role_and_combination(self):
        t = self.get_text("/heroes?attr=str&role=Initiator")
        self.assertIn("Axe", t)
        self.assertNotIn("Anti-Mage", t)

    def test_filter_nothing_found_and_bad_input(self):
        self.assertIn("Ничего не найдено", self.get_text("/heroes?min_wr=99"))
        self.get_text("/heroes?min_wr=abc&attr=zzz&sort=zzz")  # мусор не должен ронять страницу

    # --- поиск ---
    def test_search_case_insensitive(self):
        self.assertIn("Axe", self.get_text("/search?q=aXe"))

    def test_search_not_found(self):
        self.assertIn("Ничего не найдено", self.get_text("/search?q=Qwerty123"))

    def test_search_special_chars_escaped(self):
        t = self.get_text("/search?q=<script>alert(1)</script>")
        self.assertNotIn("<script>alert(1)</script>", t)
        self.get_text("/search?q=%25")
        self.assertIn("Ничего не найдено", self.get_text("/search?q=%25"))  # % не работает как маска

    def test_api_search(self):
        data = self.c.get("/api/search?q=ax").get_json()
        self.assertTrue(any(x["name"] == "Axe" for x in data))
        self.assertEqual(self.c.get("/api/search?q=").get_json(), [])

    # --- сравнение ---
    def test_compare(self):
        t = self.get_text("/compare?a=2&b=1")
        self.assertIn("Axe", t)
        self.assertIn("Anti-Mage", t)

    def test_compare_errors(self):
        self.assertIn("двух разных", self.get_text("/compare?a=2&b=2"))
        self.assertIn("Выберите двух героев", self.get_text("/compare?a=2&b=abc"))

    # --- патчи ---
    def test_patch_changes_grouped(self):
        t = self.get_text("/patch/DEMO 1.1")
        self.assertIn("Усиление", t)
        self.assertIn("Ослабление", t)

    def test_patch_not_found(self):
        self.assertIn("Патч не найден", self.get_text("/patch/9.99", 404))

    # --- админ-панель ---
    def _login(self):
        self.c.get("/admin")
        with self.c.session_transaction() as s:
            token = s["csrf"]
        self.c.post("/admin/login", data={"password": "pw", "csrf": token})
        return token

    def test_admin_requires_login(self):
        self.assertIn("Вход в админ-панель", self.get_text("/admin"))
        self.c.get("/admin")
        with self.c.session_transaction() as s:
            token = s["csrf"]
        self.assertEqual(self.c.post("/admin/update", data={"csrf": token}).status_code, 403)

    def test_admin_wrong_password(self):
        self.c.get("/admin")
        with self.c.session_transaction() as s:
            token = s["csrf"]
        r = self.c.post("/admin/login", data={"password": "bad", "csrf": token}, follow_redirects=True)
        self.assertIn("Неверный пароль", r.get_data(as_text=True))

    def test_admin_csrf_required(self):
        self.assertEqual(self.c.post("/admin/login", data={"password": "pw"}).status_code, 400)

    def test_admin_add_change(self):
        token = self._login()
        self.c.post("/admin/change", data={"csrf": token, "patch": "DEMO 1.1", "kind": "hero",
                                           "category": "buff", "target": "Sniper", "text": "Новый тест"})
        self.assertIn("Новый тест", self.get_text("/hero/35"))

    def test_admin_update_starts_in_background(self):
        token = self._login()
        with mock.patch("app.start_update_async", return_value=True) as m:
            r = self.c.post("/admin/update", data={"csrf": token}, follow_redirects=True)
        m.assert_called_once()
        self.assertIn("запущено в фоне", r.get_data(as_text=True))


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = os.path.join(self.tmp.name, "u.db")

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, path):
        if path == "/heroStats":
            return [{"id": 1, "name": "npc_dota_hero_antimage", "localized_name": "Anti-Mage", "primary_attr": "agi",
                     "roles": ["Carry"], "img": "/x.png", "1_pick": 10, "1_win": 6, "2_pick": 10, "2_win": 4},
                    {"id": None, "localized_name": "Битая запись"}]
        if path == "/constants/items":
            return {"blink": {"id": 1, "dname": "Blink Dagger", "cost": 2250, "img": "/b.png"},
                    "recipe_x": {"id": 2, "dname": "Recipe"}}
        return [{"name": "7.99", "date": "2026-01-01T00:00:00Z", "id": 1}]

    NOTES = {"7_99": {"general": ["<br>", "Default: Что-то общее"],
                      "items": {"blink": ["Cooldown increased from 12 to 14"]},
                      "heroes": {"antimage": {"general": ["Base damage increased by 2"],
                                              "Title": ["<span>Hero Reworked</span>"]}}}}

    def run_update(self, notes=None):
        with mock.patch.object(updater, "fetch_json", self.fake), \
             mock.patch.object(updater, "fetch_patchnotes", return_value=notes or self.NOTES):
            return updater.update_all(self.db)

    def test_update_ok_skips_bad_records(self):
        ok, _ = self.run_update()
        self.assertTrue(ok)
        self.assertEqual(query(self.db, "SELECT COUNT(*) FROM heroes")[0][0], 1)
        self.assertEqual(query(self.db, "SELECT COUNT(*) FROM items")[0][0], 1)
        self.assertEqual(query(self.db, "SELECT picks, wins FROM hero_stats")[0], (20, 10))
        rows = [tuple(r) for r in query(self.db, "SELECT kind, target_name, category, text FROM patch_changes ORDER BY id")]
        self.assertIn(("general", "Общее", "change", "Что-то общее"), rows)          # HTML и «Default:» вычищены
        self.assertIn(("item", "Blink Dagger", "change", "Cooldown increased from 12 to 14"), rows)  # ключ -> название
        self.assertIn(("hero", "Anti-Mage", "rework", "Hero Reworked"), rows)       # переработка распознана
        self.assertEqual(query(self.db, "SELECT COUNT(*) FROM patches WHERE name='7.99'")[0][0], 1)

    def test_import_keeps_manual_changes_and_is_repeatable(self):
        self.run_update({"7_99": {"general": ["Один"], "items": {}, "heroes": {}}})
        execute(self.db, "INSERT INTO patch_changes(patch,kind,target_name,category,text) "
                         "VALUES ('7.99','hero','Anti-Mage','buff','Вручную')")
        self.run_update({"7_99": {"general": ["Один"], "items": {}, "heroes": {}}})  # повтор не дублирует и не стирает ручные
        self.assertEqual(query(self.db, "SELECT COUNT(*) FROM patch_changes WHERE source='import'")[0][0], 1)
        self.assertEqual(query(self.db, "SELECT COUNT(*) FROM patch_changes WHERE text='Вручную'")[0][0], 1)

    def test_patchnotes_failure_does_not_break_main_update(self):
        with mock.patch.object(updater, "fetch_json", self.fake), \
             mock.patch.object(updater, "fetch_patchnotes", side_effect=ConnectionError("нет сети")):
            ok, msg = updater.update_all(self.db)
        self.assertTrue(ok)
        self.assertIn("тексты патчей не загружены", msg)

    def test_api_down_keeps_old_data(self):
        seed(self.db)
        before = query(self.db, "SELECT COUNT(*) FROM heroes")[0][0]
        with mock.patch.object(updater, "fetch_json", side_effect=ConnectionError("нет сети")):
            ok, _ = updater.update_all(self.db)
        self.assertFalse(ok)
        self.assertEqual(query(self.db, "SELECT COUNT(*) FROM heroes")[0][0], before)
        self.assertIn("нет сети", query(self.db, "SELECT value FROM meta WHERE key='last_error'")[0][0])

    def test_patchnotes_odd_shapes(self):
        """Формат источника менялся: списки вместо словарей, вложенные словари, числа среди строк."""
        raw = {"7_50": {"general": "одна строка", "items": [{"name": "blink", "notes": ["Cooldown 15"]}, "Просто строка"],
                        "heroes": {"axe": ["Base damage +2"], "antimage": {"abilities": {"x": ["Nerf 1"]}, "n": 5}}},
               "7_51": {"general": {"a": ["Из словаря"]}, "items": {}, "heroes": [{"hero": "Axe", "changes": ["Глубже"]}]},
               "bad": 5}
        rows = updater.parse_patchnotes(raw, {"axe": "Axe"}, {"blink": "Blink Dagger"})
        texts = {(r[0], r[1], r[2], r[4]) for r in rows}
        self.assertIn(("7.50", "general", "Общее", "одна строка"), texts)
        self.assertIn(("7.50", "item", "Blink Dagger", "Cooldown 15"), texts)
        self.assertIn(("7.50", "item", "Общее", "Просто строка"), texts)
        self.assertIn(("7.50", "hero", "Axe", "Base damage +2"), texts)
        self.assertIn(("7.50", "hero", "Antimage", "Nerf 1"), texts)
        self.assertIn(("7.51", "general", "Общее", "Из словаря"), texts)
        self.assertIn(("7.51", "hero", "Axe", "Глубже"), texts)

    def test_parse_builds(self):
        rows = updater.parse_builds(1, {"start_game_items": {"44": 10, "x": 5, "16": 30}, "mid_game_items": {"1": 0}})
        self.assertEqual(rows, [(1, "start_game_items", 16, 30), (1, "start_game_items", 44, 10)])
        self.assertEqual(updater.parse_builds(1, None), [])

    def test_update_builds(self):
        seed(self.db)
        data = {"start_game_items": {"1": 50, "2": 10}, "late_game_items": {"3": 7}}
        with mock.patch.object(updater, "fetch_json", return_value=data):
            ok, _ = updater.update_builds(self.db, delay=0)
        self.assertTrue(ok)
        self.assertEqual(query(self.db, "SELECT uses FROM hero_builds WHERE hero_id=2 AND "
                                        "phase='start_game_items' AND item_id=1")[0][0], 50)

    def test_migration_adds_source_column(self):
        old = os.path.join(self.tmp.name, "old.db")
        execute(old, "CREATE TABLE patch_changes (id INTEGER PRIMARY KEY AUTOINCREMENT, patch TEXT, "
                     "kind TEXT, target_name TEXT, category TEXT, text TEXT)")
        from db import init_db
        init_db(old)
        self.assertIn("source", [r[1] for r in query(old, "PRAGMA table_info(patch_changes)")])


if __name__ == "__main__":
    unittest.main()

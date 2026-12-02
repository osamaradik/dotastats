"""Автотесты (запуск: python -m unittest discover -s tests -v). Соответствуют чек-листу из лабораторной 9."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import updater  # noqa: E402
from app import create_app  # noqa: E402
from seed_data import seed  # noqa: E402


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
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


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "u.db")

    def tearDown(self):
        import gc
        gc.collect()
        try:
            self.tmp.cleanup()
        except PermissionError:
            pass


    def fake(self, path):
        if path == "/heroStats":
            return [{"id": 1, "name": "npc_dota_hero_antimage", "localized_name": "Anti-Mage", "primary_attr": "agi",
                     "roles": ["Carry"], "img": "/x.png", "1_pick": 10, "1_win": 6, "2_pick": 10, "2_win": 4},
                    {"id": None, "localized_name": "Битая запись"}]
        if path == "/constants/items":
            return {"blink": {"id": 1, "dname": "Blink Dagger", "cost": 2250, "img": "/b.png"},
                    "recipe_x": {"id": 2, "dname": "Recipe"}}
        return [{"name": "7.99", "date": "2026-01-01T00:00:00Z", "id": 1}]

    def test_update_ok_skips_bad_records(self):
        with mock.patch.object(updater, "fetch_json", self.fake):
            ok, _ = updater.update_all(self.db)
        self.assertTrue(ok)
        import sqlite3
        c = sqlite3.connect(self.db)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM heroes").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT picks, wins FROM hero_stats").fetchone(), (20, 10))

    def test_api_down_keeps_old_data(self):
        seed(self.db)
        import sqlite3
        before = sqlite3.connect(self.db).execute("SELECT COUNT(*) FROM heroes").fetchone()[0]
        with mock.patch.object(updater, "fetch_json", side_effect=ConnectionError("нет сети")):
            ok, msg = updater.update_all(self.db)
        self.assertFalse(ok)
        c = sqlite3.connect(self.db)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM heroes").fetchone()[0], before)
        self.assertIn("нет сети", c.execute("SELECT value FROM meta WHERE key='last_error'").fetchone()[0])


if __name__ == "__main__":
    unittest.main()

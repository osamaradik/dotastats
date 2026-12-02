"""DotaStats — неофициальный сайт со статистикой Dota 2 (Flask + SQLite)."""
import hmac
import secrets
import threading
import time

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)

import config
from db import close_db, get_db, get_meta, init_db, patch_key
from updater import start_update_async

ATTRS = {"str": "Сила", "agi": "Ловкость", "int": "Интеллект", "all": "Универсал"}
ROLES_RU = {"Carry": "Керри", "Support": "Поддержка", "Nuker": "Нюкер", "Disabler": "Контроль",
            "Jungler": "Лесник", "Durable": "Стойкий", "Escape": "Побег", "Pusher": "Пушер",
            "Initiator": "Инициатор"}
CATEGORIES = {"buff": "Усиление", "nerf": "Ослабление", "rework": "Переработка", "change": "Изменение"}
KINDS = {"general": "Общие", "hero": "Герои", "item": "Предметы"}
PHASES = [("start_game_items", "Стартовые предметы"), ("early_game_items", "Ранняя игра"),
          ("mid_game_items", "Середина игры"), ("late_game_items", "Поздняя игра")]
SORTS = {"name": "по названию", "wr": "по винрейту", "pr": "по пикрейту"}


def like_pattern(q):
    """Экранирование спецсимволов LIKE, чтобы поиск работал только как подстрока."""
    q = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{q}%"


def stats_patches(db):
    rows = db.execute("SELECT DISTINCT patch FROM hero_stats").fetchall()
    return sorted((r["patch"] for r in rows), key=patch_key, reverse=True)


def latest_stats_patch(db):
    patches = stats_patches(db)
    return patches[0] if patches else None


def sorted_patches(db):
    """Все патчи от новых к старым (по номеру версии, а не по дате)."""
    return sorted(db.execute("SELECT * FROM patches").fetchall(), key=lambda p: patch_key(p["name"]), reverse=True)


def hero_builds(db, hero_id, top=6):
    """Самые популярные предметы героя по фазам игры."""
    rows = db.execute("SELECT b.phase, b.uses, i.id, i.name, i.img FROM hero_builds b "
                      "JOIN items i ON i.id = b.item_id WHERE b.hero_id = ? ORDER BY b.uses DESC", (hero_id,)).fetchall()
    out = []
    for key, label in PHASES:
        items = [dict(r) for r in rows if r["phase"] == key][:top]
        if items:
            biggest = items[0]["uses"]
            for it in items:
                it["pct"] = round(it["uses"] * 100 / biggest)
            out.append({"label": label, "entries": items})
    return out


def hero_rows(db, patch):
    """Герои со статистикой выбранного патча: винрейт и доля от всех пиков (пикрейт)."""
    total = 0
    if patch:
        total = db.execute("SELECT COALESCE(SUM(picks), 0) FROM hero_stats WHERE patch = ?", (patch,)).fetchone()[0]
    rows = db.execute("SELECT h.*, s.picks, s.wins FROM heroes h "
                      "LEFT JOIN hero_stats s ON s.hero_id = h.id AND s.patch = ? "
                      "ORDER BY h.localized_name", (patch,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["wr"] = round(r["wins"] * 100.0 / r["picks"], 1) if r["picks"] else None
        d["pr"] = round(r["picks"] * 100.0 / total, 2) if r["picks"] and total else None
        d["role_list"] = [x for x in (r["roles"] or "").split(",") if x]
        out.append(d)
    return out


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(DATABASE=config.DATABASE, SECRET_KEY=config.SECRET_KEY,
                            ADMIN_PASSWORD=config.ADMIN_PASSWORD)
    if test_config:
        app.config.update(test_config)
    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)

    # ---------- шаблонные помощники ----------
    @app.template_filter("attr_ru")
    def attr_ru(v):
        return ATTRS.get(v, v)

    @app.template_filter("role_ru")
    def role_ru(v):
        return ROLES_RU.get(v, v)

    @app.template_filter("img_url")
    def img_url(path):
        return f"{config.IMAGE_CDN}{path.split('?')[0]}" if path else ""

    @app.context_processor
    def inject():
        db = get_db()
        return {"last_update": get_meta(db, "last_update", "данных пока нет"),
                "ATTRS": ATTRS, "CATEGORIES": CATEGORIES, "KINDS": KINDS,
                "csrf_token": session.setdefault("csrf", secrets.token_hex(16))}

    # ---------- публичные страницы ----------
    @app.route("/")
    def index():
        db = get_db()
        patch = latest_stats_patch(db)
        heroes = [h for h in hero_rows(db, patch) if h["wr"] is not None]
        top = sorted(heroes, key=lambda h: h["wr"], reverse=True)[:8]
        all_patches = sorted_patches(db)
        latest_patch = all_patches[0] if all_patches else None
        n_heroes = db.execute("SELECT COUNT(*) FROM heroes").fetchone()[0]
        return render_template("index.html", top=top, patch=patch, latest_patch=latest_patch, n_heroes=n_heroes)

    @app.route("/heroes")
    def heroes():
        db = get_db()
        patch = latest_stats_patch(db)
        attr = request.args.get("attr", "")
        role = request.args.get("role", "")
        sort = request.args.get("sort", "name")
        try:
            min_wr = float(request.args.get("min_wr", "") or 0)
        except ValueError:
            min_wr = 0.0
        rows = hero_rows(db, patch)
        all_roles = sorted({r for h in rows for r in h["role_list"]})
        if attr in ATTRS:
            rows = [h for h in rows if h["primary_attr"] == attr]
        if role in all_roles:
            rows = [h for h in rows if role in h["role_list"]]
        if min_wr > 0:
            rows = [h for h in rows if h["wr"] is not None and h["wr"] >= min_wr]
        if sort == "wr":
            rows.sort(key=lambda h: h["wr"] or 0, reverse=True)
        elif sort == "pr":
            rows.sort(key=lambda h: h["pr"] or 0, reverse=True)
        return render_template("heroes.html", heroes=rows, patch=patch, all_roles=all_roles,
                               ROLES_RU=ROLES_RU, SORTS=SORTS,
                               f={"attr": attr, "role": role, "min_wr": request.args.get("min_wr", ""), "sort": sort})

    @app.route("/hero/<int:hero_id>")
    def hero(hero_id):
        db = get_db()
        patches = stats_patches(db)
        patch = request.args.get("patch")
        if patch not in patches:
            patch = latest_stats_patch(db)
        row = next((h for h in hero_rows(db, patch) if h["id"] == hero_id), None)
        if row is None:
            abort(404)
        rows = db.execute("SELECT * FROM patch_changes WHERE kind = 'hero' AND target_name = ? ORDER BY id",
                          (row["localized_name"],)).fetchall()
        by_patch = {}
        for r in rows:
            by_patch.setdefault(r["patch"], []).append(r)
        order = sorted(by_patch, key=patch_key, reverse=True)
        total_patches = len(order)
        show_all = request.args.get("all") == "1"
        if not show_all:
            order = order[:8]
        changes = [(p, by_patch[p]) for p in order]
        return render_template("hero.html", h=row, patch=patch, patches=patches, changes=changes,
                               total_patches=total_patches, show_all=show_all,
                               builds=hero_builds(db, hero_id), ROLES_RU=ROLES_RU)

    @app.route("/compare")
    def compare():
        db = get_db()
        patch = latest_stats_patch(db)
        rows = hero_rows(db, patch)
        by_id = {h["id"]: h for h in rows}
        picked = []
        for key in ("a", "b"):
            try:
                picked.append(by_id.get(int(request.args.get(key, ""))))
            except ValueError:
                picked.append(None)
        a, b = picked
        error = None
        if request.args.get("a") or request.args.get("b"):
            if not a or not b:
                error = "Выберите двух героев из списка."
            elif a["id"] == b["id"]:
                error = "Выберите двух разных героев."
        return render_template("compare.html", heroes=rows, a=a, b=b, error=error, patch=patch)

    @app.route("/items")
    def items():
        db = get_db()
        q = request.args.get("q", "").strip()
        if q:
            rows = db.execute("SELECT * FROM items WHERE name LIKE ? ESCAPE '\\' ORDER BY name",
                              (like_pattern(q),)).fetchall()
        else:
            rows = db.execute("SELECT * FROM items ORDER BY name").fetchall()
        return render_template("items.html", items=rows, q=q)

    @app.route("/item/<int:item_id>")
    def item(item_id):
        db = get_db()
        it = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if it is None:
            abort(404)
        keys = [k for k in (it["components"] or "").split(",") if k]
        comps = []
        for k in keys:
            c = db.execute("SELECT id, name FROM items WHERE key = ?", (k,)).fetchone()
            comps.append({"key": k, "id": c["id"] if c else None, "name": c["name"] if c else k})
        changes = db.execute("SELECT * FROM patch_changes WHERE kind = 'item' AND target_name = ? "
                             "ORDER BY patch DESC, id", (it["name"],)).fetchall()
        buyers = db.execute("SELECT h.id, h.localized_name, SUM(b.uses) AS uses FROM hero_builds b "
                            "JOIN heroes h ON h.id = b.hero_id WHERE b.item_id = ? "
                            "GROUP BY h.id ORDER BY uses DESC LIMIT 8", (item_id,)).fetchall()
        by_patch = {}
        for c in changes:
            by_patch.setdefault(c["patch"], []).append(c)
        grouped_changes = [(p, by_patch[p]) for p in sorted(by_patch, key=patch_key, reverse=True)[:8]]
        return render_template("item.html", it=it, comps=comps, changes=grouped_changes, buyers=buyers)

    @app.route("/patches")
    def patches():
        db = get_db()
        counts = {r["patch"]: r["n"] for r in db.execute("SELECT patch, COUNT(*) AS n FROM patch_changes GROUP BY patch")}
        rows = [{"name": p["name"], "date": p["date"], "n": counts.get(p["name"], 0)} for p in sorted_patches(db)]
        return render_template("patches.html", patches=rows)

    @app.route("/patch/<path:name>")
    def patch(name):
        db = get_db()
        p = db.execute("SELECT * FROM patches WHERE name = ?", (name,)).fetchone()
        if p is None:
            abort(404, description="Патч не найден")
        rows = db.execute("SELECT * FROM patch_changes WHERE patch = ? ORDER BY id", (name,)).fetchall()
        grouped = {}
        for r in rows:
            grouped.setdefault(r["kind"], {}).setdefault(r["target_name"], []).append(r)
        for k in grouped:  # внутри раздела — по алфавиту
            grouped[k] = dict(sorted(grouped[k].items()))
        kind = request.args.get("kind", "")
        hero_ids = {h["localized_name"]: h["id"] for h in db.execute("SELECT id, localized_name FROM heroes")}
        item_ids = {i["name"]: i["id"] for i in db.execute("SELECT id, name FROM items")}
        return render_template("patch.html", p=p, grouped=grouped, total=len(rows), hero_ids=hero_ids,
                               item_ids=item_ids, kind=kind if kind in KINDS else "")

    @app.route("/search")
    def search():
        db = get_db()
        q = request.args.get("q", "").strip()
        res_h, res_i = [], []
        if q:
            res_h = db.execute("SELECT id, localized_name, img FROM heroes WHERE localized_name LIKE ? ESCAPE '\\' "
                               "ORDER BY localized_name LIMIT 30", (like_pattern(q),)).fetchall()
            res_i = db.execute("SELECT id, name, img FROM items WHERE name LIKE ? ESCAPE '\\' "
                               "ORDER BY name LIMIT 30", (like_pattern(q),)).fetchall()
        return render_template("search.html", q=q, res_h=res_h, res_i=res_i)

    @app.route("/api/search")
    def api_search():
        q = request.args.get("q", "").strip()
        if len(q) < 1:
            return jsonify([])
        db = get_db()
        out = [{"type": "Герой", "name": r["localized_name"], "url": url_for("hero", hero_id=r["id"])}
               for r in db.execute("SELECT id, localized_name FROM heroes WHERE localized_name LIKE ? ESCAPE '\\' "
                                   "ORDER BY localized_name LIMIT 6", (like_pattern(q),))]
        out += [{"type": "Предмет", "name": r["name"], "url": url_for("item", item_id=r["id"])}
                for r in db.execute("SELECT id, name FROM items WHERE name LIKE ? ESCAPE '\\' "
                                    "ORDER BY name LIMIT 4", (like_pattern(q),))]
        return jsonify(out)

    # ---------- админ-панель ----------
    def is_admin():
        return session.get("admin") is True

    def check_csrf():
        if not hmac.compare_digest(request.form.get("csrf", ""), session.get("csrf", "x")):
            abort(400, description="Неверный токен формы")

    @app.route("/admin")
    def admin():
        db = get_db()
        if not is_admin():
            return render_template("admin_login.html")
        patches = sorted_patches(db)
        changes = db.execute("SELECT * FROM patch_changes ORDER BY patch DESC, id DESC LIMIT 50").fetchall()
        return render_template("admin.html", patches=patches, changes=changes,
                               last_error=get_meta(db, "last_error", ""))

    @app.post("/admin/login")
    def admin_login():
        check_csrf()
        if hmac.compare_digest(request.form.get("password", ""), app.config["ADMIN_PASSWORD"]):
            session["admin"] = True
        else:
            flash("Неверный пароль", "error")
        return redirect(url_for("admin"))

    @app.post("/admin/logout")
    def admin_logout():
        check_csrf()
        session.pop("admin", None)
        return redirect(url_for("index"))

    @app.post("/admin/change")
    def admin_add_change():
        check_csrf()
        if not is_admin():
            abort(403)
        db = get_db()
        patch, kind = request.form.get("patch", ""), request.form.get("kind", "")
        category, target = request.form.get("category", ""), request.form.get("target", "").strip()
        text = request.form.get("text", "").strip()
        known = db.execute("SELECT 1 FROM patches WHERE name = ?", (patch,)).fetchone()
        if not (known and kind in KINDS and category in CATEGORIES and target and text):
            flash("Заполните все поля корректно", "error")
        else:
            db.execute("INSERT INTO patch_changes(patch, kind, target_name, category, text) VALUES (?,?,?,?,?)",
                       (patch, kind, target, category, text))
            db.commit()
            flash("Изменение добавлено", "ok")
        return redirect(url_for("admin"))

    @app.post("/admin/change/<int:cid>/delete")
    def admin_delete_change(cid):
        check_csrf()
        if not is_admin():
            abort(403)
        db = get_db()
        db.execute("DELETE FROM patch_changes WHERE id = ?", (cid,))
        db.commit()
        return redirect(url_for("admin"))

    @app.post("/admin/update")
    def admin_update():
        check_csrf()
        if not is_admin():
            abort(403)
        if start_update_async(app.config["DATABASE"]):
            flash("Обновление запущено в фоне (герои, патчи, сборки), это займёт около 3 минут. "
                  "Обновите страницу позже.", "ok")
        else:
            flash("Обновление уже выполняется.", "error")
        return redirect(url_for("admin"))

    # ---------- страницы ошибок ----------
    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, title="Страница не найдена",
                               message=getattr(e, "description", None) or "Такой страницы нет."), 404

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("error.html", code=403, title="Доступ запрещён",
                               message="Войдите в админ-панель."), 403

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, title="Некорректный запрос",
                               message=getattr(e, "description", "")), 400

    @app.errorhandler(500)
    def server_error(_e):
        return render_template("error.html", code=500, title="Ошибка загрузки страницы",
                               message="Обновите страницу, при повторе зайдите позже."), 500

    if config.UPDATE_INTERVAL_HOURS > 0 and not app.testing:
        start_background_updater(app)
    return app


def start_background_updater(app):
    """Периодическое обновление данных в фоне (модуль загрузки данных из лабораторной 7)."""
    from updater import update_everything

    def loop():
        while True:
            update_everything(app.config["DATABASE"])
            time.sleep(config.UPDATE_INTERVAL_HOURS * 3600)
    threading.Thread(target=loop, daemon=True, name="data-updater").start()


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)

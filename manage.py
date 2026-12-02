"""Команды управления:
    python manage.py seed     — загрузить демо-данные (без интернета)
    python manage.py update   — загрузить реальные данные: герои, предметы, патчи, тексты патчей, сборки
                                (сборки грузятся ~3 минуты из-за лимита запросов OpenDota)
    python manage.py update --no-builds   — то же, но без сборок (быстро)
    python manage.py run      — запустить сайт (http://127.0.0.1:5000)
"""
import sys

import config
from db import connect, init_db


def is_empty():
    init_db(config.DATABASE)
    conn = connect(config.DATABASE)
    n = conn.execute("SELECT COUNT(*) FROM heroes").fetchone()[0]
    conn.close()
    return n == 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "seed":
        from seed_data import seed
        seed(config.DATABASE)
        print("Демо-данные загружены.")
    elif cmd == "update":
        from updater import update_all, update_everything
        if "--no-builds" in sys.argv:
            ok, msg = update_all()
        else:
            print("Загрузка данных, сборки героев займут около 3 минут...")
            ok, msg = update_everything(progress=lambda n, total: print(f"\r  сборки: {n}/{total}", end="", flush=True))
            print()
        print(msg)
        sys.exit(0 if ok else 1)
    elif cmd == "run":
        if is_empty():
            print("База пуста: пробую загрузить данные из OpenDota...")
            from updater import update_all
            ok, msg = update_all()
            print(msg)
            if not ok:
                from seed_data import seed
                seed(config.DATABASE)
                print("Загружены демо-данные (OpenDota недоступен).")
        from updater import start_update_async
        conn = connect(config.DATABASE)
        no_builds = conn.execute("SELECT COUNT(*) FROM hero_builds").fetchone()[0] == 0
        conn.close()
        if no_builds and start_update_async():
            print("Сборки героев и тексты патчей догружаются в фоне, обновите страницу через пару минут.")
        from app import app
        app.run(debug=False)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

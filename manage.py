"""Команды управления:
    python manage.py seed     — загрузить демо-данные (без интернета)
    python manage.py update   — загрузить реальные данные из OpenDota API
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
        from updater import update_all
        ok, msg = update_all()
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
        from app import app
        app.run(debug=False)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

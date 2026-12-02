"""Настройки приложения. Значения можно переопределить переменными окружения."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATABASE = os.environ.get("DOTASTATS_DB", os.path.join(BASE_DIR, "instance", "dotastats.db"))
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin")

OPENDOTA_URL = "https://api.opendota.com/api"
IMAGE_CDN = "https://cdn.cloudflare.steamstatic.com"
REQUEST_TIMEOUT = 20

# Автообновление данных в фоне (часы). 0 — отключено, обновлять командой `python manage.py update`.
UPDATE_INTERVAL_HOURS = float(os.environ.get("UPDATE_INTERVAL_HOURS", "0"))

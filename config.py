import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

BOT_TOKEN = "8394704298:AAG822SaGzppCrGPw21TOxtw-7Ju0MIGXOU"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

DB_PATH = BASE_DIR / "bloggers.db"

MEDIA_DIR = BASE_DIR / "media"
MEDIA_DIR.mkdir(exist_ok=True)

ADMIN_TOKEN = "nurdan-2025"

DEFAULT_RULES = """
1) Если ER < 3% — красный флаг.
2) Если охваты < 10% от подписчиков — высокий риск накрутки.
3) Приоритет тематики: fashion / lifestyle / beauty / travel.
4) В приоритете аудитория: ОАЭ, Казахстан, Кыргызстан, Россия, Индонезия.
""".strip()

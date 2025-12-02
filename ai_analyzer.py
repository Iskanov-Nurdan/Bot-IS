# ai_analyzer.py
import asyncio
import base64
import json
from typing import Dict, Optional

from openai import OpenAI
from config import OPENAI_API_KEY
from db import load_rules


def _encode_image_to_base64(path: str) -> Optional[str]:
    """Читает файл картинки и возвращает base64-строку, либо None."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return None


def _get_client() -> OpenAI:
    """
    Лениво создаём клиента OpenAI.
    Если key нет – всё равно создадим, но анализ отрубим выше.
    """
    return OpenAI(api_key=OPENAI_API_KEY or None)


async def _call_openai_vision(messages: list) -> str:
    """
    Обёртка, чтобы sync-вызов OpenAI не блокировал event loop aiogram.
    """

    def _inner() -> str:
        client = _get_client()
        resp = client.chat.completions.create(
            model="gpt-4o",
            messages=messages,
            response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content

    return await asyncio.to_thread(_inner)


def _first_of(d: dict, *names):
    """Возвращает первое непустое поле из нескольких вариантов ключей."""
    for name in names:
        if name in d and d[name] not in (None, ""):
            return d[name]
    return None


async def analyze_application_with_ai(
    link: str,
    stats_image_path: Optional[str],
) -> Dict:
    """
    Основная функция анализа заявки.
    Возвращает dict, который сразу можно писать в БД через update_application_fields.
    """

    # Если ключа нет – сразу отдаём заглушку, OpenAI не трогаем.
    if not OPENAI_API_KEY:
        return {
            "topic": None,
            "followers": None,
            "avg_reach": None,
            "er": None,
            "city": None,
            "country": None,
            "audience_country": None,
            "age_main": None,
            "gender": None,
            "decision": "maybe",
            "score": 0.5,
            "reason": "OPENAI_API_KEY не настроен, заявка отправлена на ручную проверку.",
            "raw_ai_json": '{"error": "no_api_key"}',
        }

    rules_text = load_rules() or ""
    image_b64 = _encode_image_to_base64(stats_image_path) if stats_image_path else None

    user_text = f"""
У тебя есть заявка от блогера на бартер/рекламу.

1) Ссылка на блог:
{link}

2) Правила оценки (учитывай их при финальном решении):
{rules_text}

3) На изображении (скрине) находится статистика аккаунта (чаще всего Instagram):
- Количество подписчиков (Followers, Подписчики)
- Охваты постов и/или Reels (Reach, Охват аккаунта, Accounts reached)
- ER / Engagement Rate / Уровень вовлеченности
- Страна/город аудитории
- Возраст аудитории
- Пол аудитории.

Твоя задача:
Аккуратно СЧИТАТЬ данные со скрина. Не придумывай числа, если их нет.
Если показатель явно виден – используй его.
Если конкретного значения нет, но можно примерно оценить из видимых чисел – оцени.
Если нет вообще никакой информации – ставь null.

Нужно вернуть строго один JSON-объект со следующими полями (ИМЕНА ПОЛЕЙ ОБЯЗАТЕЛЬНО ТАКИЕ, КАК ЗДЕСЬ):

- topic: строка, тематика блога (например: "fashion / lifestyle", "beauty", "travel", "business", "education").
- followers: целое число, количество подписчиков.
- avg_reach: целое число, примерный средний охват (на пост/рилс или общий, выбери более репрезентативный).
- er: число, ER в процентах (например: 3.5). Если на скрине нет ER, поставь null, но поле всё равно должно быть.
- city: строка, город автора (если есть).
- country: строка, страна автора.
- audience_country: строка, основная страна аудитории.
- age_main: строка, основной возрастной диапазон аудитории (например "18-24", "25-34").
- gender: строка, преобладающий пол аудитории ("женщины", "мужчины", "смешанная").
- decision: одно из значений: "approved", "maybe", "rejected".
- score: число от 0 до 1 — твоя уверенность/общий рейтинг.
- reason: строка, короткое объяснение.

Учитывай:
- Если охваты < 10% от подписчиков — это минус.
- Если ER < 3% — красный флаг.
- Если тематика далеко от fashion / lifestyle / beauty / travel (если это указано в правилах) — скорее "rejected" или "maybe".

JSON должен быть строго валидным, без комментариев и лишнего текста.
Если чего-то нет на скрине, всё равно верни это поле со значением null.
"""

    # ---- Новый формат messages для OpenAI (без input_text/input_image) ----
    messages = [
        {
            "role": "system",
            "content": (
                "Ты эксперт по аналитике блогеров. "
                "Всегда возвращаешь строго один JSON-объект с нужными полями, без лишнего текста."
            ),
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": user_text,
                },
            ],
        },
    ]

    if image_b64:
        messages[1]["content"].append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{image_b64}",
                },
            }
        )

    try:
        raw = await _call_openai_vision(messages)
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        data["raw_ai_json"] = raw
    except Exception as e:
        data = {
            "topic": None,
            "followers": None,
            "avg_reach": None,
            "er": None,
            "city": None,
            "country": None,
            "audience_country": None,
            "age_main": None,
            "gender": None,
            "decision": "maybe",
            "score": 0.5,
            "reason": f"Ошибка при обращении к OpenAI: {e}. Нужна ручная проверка.",
            "raw_ai_json": f'{{"error": "exception", "detail": "{str(e)}"}}',
        }

    def to_int(x):
        try:
            return int(x)
        except Exception:
            return None

    def to_float(x):
        try:
            return float(x)
        except Exception:
            return None

    # ---- Фоллбеки на разные имена полей от модели ----
    topic = _first_of(data, "topic", "niche", "blog_topic", "theme")
    followers = to_int(_first_of(data, "followers", "subs", "subscribers"))
    avg_reach = to_int(_first_of(data, "avg_reach", "reach", "average_reach"))
    er_val = _first_of(data, "er", "engagement_rate", "engagement", "er_percent")

    cleaned = {
        "topic": topic,
        "followers": followers,
        "avg_reach": avg_reach,
        "er": to_float(er_val) if er_val is not None else None,
        "city": _first_of(data, "city", "author_city"),
        "country": _first_of(data, "country", "author_country"),
        "audience_country": _first_of(
            data, "audience_country", "main_audience_country", "aud_country"
        ),
        "age_main": _first_of(data, "age_main", "main_age", "audience_age_main"),
        "gender": _first_of(data, "gender", "audience_gender", "main_gender"),
        "decision": data.get("decision") or "maybe",
        "score": to_float(data.get("score")) if data.get("score") is not None else 0.5,
        "reason": data.get("reason") or "Автоанализ выполнен, но без пояснения.",
        "raw_ai_json": data.get("raw_ai_json", ""),
    }

    if cleaned["decision"] not in ("approved", "maybe", "rejected"):
        cleaned["decision"] = "maybe"

    s = cleaned["score"]
    if isinstance(s, (int, float)):
        if s < 0:
            s = 0.0
        if s > 1:
            s = 1.0
    else:
        s = 0.5
    cleaned["score"] = s

    return cleaned

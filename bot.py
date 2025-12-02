# bot.py
import asyncio
import logging
from pathlib import Path
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove,
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from config import BOT_TOKEN, MEDIA_DIR
from db import init_db, create_application, update_application_fields
from ai_analyzer import analyze_application_with_ai

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


class ApplicationState(StatesGroup):
    waiting_tariff = State()
    waiting_link = State()
    waiting_stats = State()
    processing = State()


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Оставить заявку на бартер/рекламу")]],
        resize_keyboard=True,
    )


def tariff_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🔵 Разовый подбор — 990 ₽")],
            [KeyboardButton(text="🔵 Подписка Lite — 1990 ₽ / месяц")],
            [KeyboardButton(text="🔵 Подписка Standard — 3990 ₽ / месяц")],
            [KeyboardButton(text="🔵 Подписка Pro — 6990 ₽ / месяц")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def normalize_tariff(text: str) -> str | None:
    t = (text or "").lower()
    if "разовый" in t:
        return "one_time"
    if "lite" in t:
        return "lite"
    if "standard" in t:
        return "standard"
    if "pro" in t:
        return "pro"
    return None


async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    text = (
        "Привет! Я бот-ассистент для отбора блогеров.\n\n"
        "Я соберу данные о твоём блоге, проанализирую статистику и передам заявку "
        "на проверку.\n\n"
        "Нажми кнопку ниже, чтобы начать."
    )
    await message.answer(text, reply_markup=main_keyboard())


async def start_application(message: Message, state: FSMContext):
    """
    Первый шаг — выбор тарифа.
    """
    await state.set_state(ApplicationState.waiting_tariff)
    text = (
        "Выбери тариф, по которому хочешь подать заявку:\n\n"
        "🔵 Разовый подбор — 990 ₽\n"
        "1 подбор = до 2000 заявок.\n\n"
        "🔵 Подписка Lite — 1990 ₽ / месяц (лимит 4 подборки)\n"
        "🔵 Подписка Standard — 3990 ₽ / месяц (лимит 10 подборок)\n"
        "🔵 Подписка Pro — 6990 ₽ / месяц (лимит 20 подборок)\n\n"
        "Просто нажми на кнопку с нужным вариантом 👇"
    )
    await message.answer(text, reply_markup=tariff_keyboard())


async def tariff_chosen(message: Message, state: FSMContext):
    tariff_code = normalize_tariff(message.text)
    if not tariff_code:
        await message.answer(
            "Пожалуйста, выбери один из тарифов по кнопке ниже 👇",
            reply_markup=tariff_keyboard(),
        )
        return

    await state.update_data(tariff=tariff_code)

    await state.set_state(ApplicationState.waiting_link)
    await message.answer(
        "Отправь, пожалуйста, ссылку на свой блог (Instagram / TikTok / YouTube).",
        reply_markup=ReplyKeyboardRemove(),
    )


async def link_received(message: Message, state: FSMContext):
    link = (message.text or "").strip()
    await state.update_data(link=link)
    await state.set_state(ApplicationState.waiting_stats)
    await message.answer(
        "Спасибо! Теперь пришли скрин статистики за последние 30 дней "
        "(из Instagram-аналитики). Можно несколько фото.",
    )


# ===== обработка фото статистики =====

async def stats_photo(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    link = data.get("link")
    tariff = data.get("tariff")  # <<< достаём тариф из state

    if not link:
        await message.answer("Сначала отправь ссылку на блог. Нажми /start и пройди шаги заново.")
        return

    # 👉 если уже получили одно фото – не анализируем повторно
    if data.get("stats_received"):
        await message.answer(
            "Я уже получил твою статистику и анализирую её 🙌\n"
            "Если хочешь отправить новую заявку – просто нажми /start."
        )
        return

    # сохраняем фото
    photo = message.photo[-1]  # самое большое по размеру
    file = await bot.get_file(photo.file_id)
    file_path = file.file_path

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    local_path = MEDIA_DIR / f"{message.from_user.id}_{ts}.jpg"
    await bot.download_file(file_path, destination=local_path)

    # помечаем, что статистику уже получили
    await state.update_data(stats_received=True)

    await state.set_state(ApplicationState.processing)
    await message.answer("Супер, анализирую твою статистику, это займёт пару секунд…")

    # создаём запись в БД + ПЕРЕДАЁМ tariff
    app_id = create_application(
        tg_user_id=message.from_user.id,
        tg_username=message.from_user.username,
        link=link,
        stats_image_path=str(local_path),
        tariff=tariff,
    )

    # AI-анализ
    try:
        ai_data = await analyze_application_with_ai(link, str(local_path))
    except Exception as e:
        log.exception("AI error: %s", e)
        ai_data = {
            "decision": "maybe",
            "reason": "Не получилось автоматически проанализировать, нужна ручная проверка.",
            "raw_ai_json": "{}",
        }

    update_application_fields(app_id, ai_data)

    decision = ai_data.get("decision", "maybe")
    reason = ai_data.get("reason", "Заявка отправлена на ручную проверку.")

    if decision == "approved":
        verdict_text = "✅ Предварительно подходит!"
    elif decision == "rejected":
        verdict_text = "❌ Пока не подходит."
    else:
        verdict_text = "🤔 Под вопросом, нужна ручная проверка."

    answer = (
        f"{verdict_text}\n\n"
        f"Причина: {reason}\n\n"
        "Спасибо за заявку! Я передал её в админ-панель. "
        "С тобой свяжутся, если мы решим сотрудничать 🙌"
    )

    await message.answer(answer, reply_markup=main_keyboard())
    await state.clear()


async def stats_not_photo(message: Message, state: FSMContext):
    await message.answer("Пожалуйста, отправь именно фото со статистикой (как изображение).")


def setup_routes(dp: Dispatcher):
    dp.message.register(cmd_start, CommandStart())
    dp.message.register(start_application, F.text == "Оставить заявку на бартер/рекламу")
    dp.message.register(tariff_chosen, ApplicationState.waiting_tariff, F.text)
    dp.message.register(link_received, ApplicationState.waiting_link, F.text)
    dp.message.register(stats_photo, ApplicationState.waiting_stats, F.photo)
    dp.message.register(stats_not_photo, ApplicationState.waiting_stats)


async def main():
    init_db()
    bot = Bot(BOT_TOKEN, parse_mode="HTML")
    dp = Dispatcher()
    setup_routes(dp)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

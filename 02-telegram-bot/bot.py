"""Telegram-бот для запису клієнтів: послуга → дата → час → ім'я й телефон → підтвердження.

Запуск:  python bot.py   (токен і ваш Telegram ID — у файлі .env, див. .env.example)
Зупинка: Ctrl+C
"""
import asyncio
import logging
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                           Message, ReplyKeyboardMarkup, ReplyKeyboardRemove)
from aiogram.utils.callback_answer import CallbackAnswer, CallbackAnswerMiddleware
from dotenv import load_dotenv

from db import Database, SlotTaken

# ---------- Налаштування ----------
TZ = ZoneInfo("Europe/Kyiv")
SERVICES = ["Стрижка", "Манікюр", "Консультація"]
WORK_DAYS = {0, 1, 2, 3, 4, 5}        # пн–сб (неділя — вихідний)
WORK_HOURS = range(10, 18)            # сеанси по годині: перший о 10:00, останній о 17:00
DAYS_AHEAD = 7                        # на скільки днів уперед можна записатися
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "нд"]

HERE = Path(__file__).parent
router = Router()
db = Database(os.environ.get("DB_PATH") or HERE / "bookings.db")   # за замовчуванням — поруч із bot.py


class Booking(StatesGroup):
    service = State()
    day = State()
    time = State()
    name = State()
    phone = State()
    confirm = State()


def now() -> datetime:
    return datetime.now(TZ).replace(tzinfo=None)


def admin_id() -> int:
    try:
        return int(os.environ.get("ADMIN_ID") or 0)
    except ValueError:                 # у .env ще заглушка замість числа
        return 0


def kb(*rows: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    """Інлайн-клавіатура з рядків [(текст, callback_data), ...]."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows])


MAIN_MENU = kb([("📅 Записатися", "book")], [("🗂 Мої записи", "mine")])


async def show(call: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None):
    """Замінити текст повідомлення з кнопками (повторне натискання не ламає бота)."""
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:         # «message is not modified» — текст і так уже такий
        pass


def free_times(day: date) -> list[str]:
    """Вільні години дня: робочий графік мінус зайняте мінус те, що вже минуло."""
    busy = db.busy_times(day.isoformat())
    return [f"{h:02d}:00" for h in WORK_HOURS
            if f"{h:02d}:00" not in busy and datetime(day.year, day.month, day.day, h) > now()]


def free_days() -> list[date]:
    today = now().date()
    days = [today + timedelta(d) for d in range(DAYS_AHEAD)]
    return [d for d in days if d.weekday() in WORK_DAYS and free_times(d)]


def fmt_day(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"


# ---------- Старт і меню ----------
@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Вітаю! Я допоможу записатися на прийом.", reply_markup=ReplyKeyboardRemove())
    await message.answer("Що бажаєте зробити?", reply_markup=MAIN_MENU)


@router.message(Command("myid"))
async def my_id(message: Message):
    """Власник дізнається свій ID, щоб вписати його в .env як ADMIN_ID."""
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")


@router.message(Command("today"), F.from_user.id.func(lambda uid: uid == admin_id()))
async def today(message: Message):
    """Лише для власника: розклад на сьогодні."""
    rows = db.on_day(now().date().isoformat())
    if not rows:
        await message.answer("Сьогодні записів немає.")
        return
    lines = [f"{r['starts_at'][11:16]} — {r['service']}, {r['name']}, {r['phone']}" for r in rows]
    await message.answer("Сьогодні:\n" + "\n".join(lines))


# ---------- Запис: послуга → дата → час ----------
@router.callback_query(F.data == "book")
async def choose_service(call: CallbackQuery, state: FSMContext):
    await state.set_state(Booking.service)
    await show(call, "Оберіть послугу:", kb(*[[(s, f"svc:{i}")] for i, s in enumerate(SERVICES)]))


@router.callback_query(Booking.service, F.data.startswith("svc:"))
async def choose_day(call: CallbackQuery, state: FSMContext):
    service = SERVICES[int(call.data.split(":")[1])]
    await state.update_data(service=service)
    days = free_days()
    if not days:
        await state.clear()
        await show(call, "На найближчий тиждень вільних місць немає 😔", MAIN_MENU)
        return
    await state.set_state(Booking.day)
    rows = [[(fmt_day(d), f"day:{d.isoformat()}") for d in days[i:i + 3]] for i in range(0, len(days), 3)]
    await show(call, f"{service}. Оберіть день:", kb(*rows))


@router.callback_query(Booking.day, F.data.startswith("day:"))
async def choose_time(call: CallbackQuery, state: FSMContext, callback_answer: CallbackAnswer):
    day = date.fromisoformat(call.data.split(":", 1)[1])
    times = free_times(day)
    if not times:
        callback_answer.text, callback_answer.show_alert = "На цей день вільного часу вже немає", True
        return
    await state.update_data(day=day.isoformat())
    await state.set_state(Booking.time)
    rows = [[(t, f"time:{t}") for t in times[i:i + 4]] for i in range(0, len(times), 4)]
    await show(call, f"{fmt_day(day)}. Оберіть час:", kb(*rows))


# ---------- Ім'я й телефон ----------
@router.callback_query(Booking.time, F.data.startswith("time:"))
async def ask_name(call: CallbackQuery, state: FSMContext):
    await state.update_data(time=call.data.split(":", 1)[1])
    await state.set_state(Booking.name)
    await show(call, "Як до вас звертатися? Напишіть ім'я.")


@router.message(Booking.name, F.text, ~F.text.startswith("/"))
async def ask_phone(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip()[:50])
    await state.set_state(Booking.phone)
    share = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📱 Надіслати номер", request_contact=True)]],
                                resize_keyboard=True, one_time_keyboard=True)
    await message.answer("Ваш номер телефону? Натисніть кнопку або напишіть номер.", reply_markup=share)


@router.message(Booking.phone)
async def confirm(message: Message, state: FSMContext):
    raw = message.contact.phone_number if message.contact else (message.text or "")
    phone = re.sub(r"[\s\-().]", "", raw)
    if not re.fullmatch(r"\+?\d{10,13}", phone):
        await message.answer("Не схоже на номер телефону. Приклад: +380 00 123 45 67")
        return
    await state.update_data(phone=phone)
    await state.set_state(Booking.confirm)
    d = await state.get_data()
    await message.answer("Дякую!", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        f"Перевірте запис:\n\n"
        f"💈 {d['service']}\n📅 {fmt_day(date.fromisoformat(d['day']))} о {d['time']}\n"
        f"👤 {d['name']}\n📱 {phone}",
        reply_markup=kb([("✅ Підтвердити", "ok"), ("✖️ Скасувати", "stop")]))


# ---------- Підтвердження ----------
@router.callback_query(Booking.confirm, F.data == "ok")
async def save(call: CallbackQuery, state: FSMContext, bot: Bot):
    d = await state.get_data()
    starts_at = datetime.fromisoformat(f"{d['day']}T{d['time']}")
    try:
        if starts_at <= now():         # поки клієнт заповнював, цей час минув
            raise SlotTaken
        db.add(call.from_user.id, d["name"], d["phone"], d["service"], starts_at)
    except SlotTaken:
        await state.clear()
        await show(call, "Цей час уже недоступний 😔 Оберіть інший:", kb([("📅 Обрати знову", "book")]))
        return
    await state.clear()
    when = f"{fmt_day(starts_at.date())} о {d['time']}"
    await show(call, f"Готово! Ви записані: {d['service']}, {when}.", MAIN_MENU)
    await notify_owner(bot, f"🆕 Новий запис\n{d['service']}, {when}\n{d['name']}, {d['phone']}")


@router.callback_query(F.data == "stop")
async def stop(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(call, "Запис скасовано. Чим ще допомогти?", MAIN_MENU)


# ---------- Мої записи й скасування ----------
@router.callback_query(F.data == "mine")
async def my_bookings(call: CallbackQuery):
    rows = db.upcoming(call.from_user.id, now())
    if not rows:
        await show(call, "У вас немає майбутніх записів.", MAIN_MENU)
        return
    lines, buttons = [], []
    for r in rows:
        t = datetime.fromisoformat(r["starts_at"])
        lines.append(f"• {r['service']}, {fmt_day(t.date())} о {t:%H:%M}")
        buttons.append([(f"✖️ Скасувати {fmt_day(t.date())} {t:%H:%M}", f"del:{r['id']}")])
    buttons.append([("⬅️ Меню", "menu")])
    await show(call, "Ваші записи:\n" + "\n".join(lines), kb(*buttons))


@router.callback_query(F.data.startswith("del:"))
async def cancel_booking(call: CallbackQuery, bot: Bot, callback_answer: CallbackAnswer):
    booking = db.get(int(call.data.split(":")[1]))
    if booking and db.cancel(booking["id"], call.from_user.id):
        t = datetime.fromisoformat(booking["starts_at"])
        await notify_owner(bot, f"❌ Скасовано\n{booking['service']}, {fmt_day(t.date())} о {t:%H:%M}\n"
                                f"{booking['name']}, {booking['phone']}")
        callback_answer.text = "Запис скасовано"
    await my_bookings(call)


@router.callback_query(F.data == "menu")
async def menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(call, "Чим допомогти?", MAIN_MENU)


# ---------- Усе інше: застарілі кнопки й випадкові повідомлення ----------
@router.callback_query()
async def stale_button(call: CallbackQuery, callback_answer: CallbackAnswer):
    callback_answer.text, callback_answer.show_alert = "Ця кнопка вже не діє. Натисніть /start", True


@router.message()
async def unknown(message: Message):
    await message.answer("Не зрозумів 🙂 Натисніть /start, щоб почати.")


# ---------- Сповіщення власнику ----------
async def notify_owner(bot: Bot, text: str):
    try:
        await bot.send_message(admin_id(), text)
    except Exception as e:                     # власник ще не писав боту — запис усе одно збережено
        logging.warning("Не вдалося сповістити власника: %s", e)


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.callback_query.middleware(CallbackAnswerMiddleware())   # прибирає «годинник» на кнопках
    dp.include_router(router)
    return dp


async def main():
    load_dotenv(HERE / ".env")
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("aiogram.dispatcher").setLevel(logging.CRITICAL)   # без службових повідомлень про з'єднання
    bot = Bot(os.environ["BOT_TOKEN"])
    me = await bot.get_me()
    print(f"Бот @{me.username} запущено. Зупинити: Ctrl+C")
    await build_dispatcher().start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:                  # Ctrl+C у консолі — зупиняємося без трасування помилки
        print("Бот зупинено.")

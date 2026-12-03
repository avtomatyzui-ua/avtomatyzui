"""Прогін реальних обробників бота без мережі й без токена.

Підставна сесія aiogram перехоплює запити до Telegram API, а тест надсилає боту
оновлення так, ніби їх надсилає клієнт. Перевіряє весь сценарій і зберігає діалог
у dialog.json — з нього будується анімований чат для відео.

    .venv/Scripts/python.exe tests/run_dialog.py
"""
import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))
os.chdir(tempfile.mkdtemp())            # bookings.db тесту — у тимчасовій папці
os.environ["ADMIN_ID"] = "777"
os.environ["DB_PATH"] = "test.db"

from aiogram import Bot                                    # noqa: E402
from aiogram.client.session.base import BaseSession                    # noqa: E402
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage  # noqa: E402
from aiogram.types import Update                                       # noqa: E402

import bot as app                                                      # noqa: E402

FIXED_NOW = datetime(2026, 12, 7, 9, 30)   # понеділок, 09:30 — до відкриття
app.now = lambda: FIXED_NOW
CLIENT, OTHER, OWNER = 1001, 1002, 777


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.log, self.msg_id, self.last_tap_chat = [], 100, None

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, AnswerCallbackQuery):
            if method.text:            # порожні відповіді — це лише прибраний «годинник» на кнопці
                self.log.append({"op": "toast", "chat": self.last_tap_chat, "text": method.text,
                                 "alert": bool(method.show_alert)})
            return True
        kb = method.reply_markup
        buttons = None
        if kb is not None and hasattr(kb, "inline_keyboard"):
            buttons = [[b.text for b in row] for row in kb.inline_keyboard]
        elif kb is not None and hasattr(kb, "keyboard"):
            buttons = [[b.text for b in row] for row in kb.keyboard]
        if isinstance(method, SendMessage):
            self.msg_id += 1
            mid, op = self.msg_id, "send"
        elif isinstance(method, EditMessageText):
            mid, op = method.message_id, "edit"
        else:
            raise AssertionError(f"неочікуваний метод {type(method).__name__}")
        self.log.append({"op": op, "chat": method.chat_id, "id": mid, "text": method.text, "buttons": buttons})
        from aiogram.types import Message
        return Message.model_validate(
            {"message_id": mid, "date": 1765000000, "chat": {"id": method.chat_id, "type": "private"},
             "text": method.text}, context={"bot": bot})

    async def close(self):
        pass

    async def stream_content(self, *a, **kw):
        yield b""


session = FakeSession()
bot = Bot("123456:TEST", session=session)
dp = app.build_dispatcher()
uid = 0
last_bot_msg = {}


def user(u):
    return {"id": u, "is_bot": False, "first_name": "Клієнт"}


async def say(u, text=None, contact=None):
    global uid
    uid += 1
    m = {"message_id": 10_000 + uid, "date": 1765000000, "chat": {"id": u, "type": "private"}, "from": user(u)}
    if contact:
        m["contact"] = {"phone_number": contact, "first_name": "Клієнт", "user_id": u}
    else:
        m["text"] = text
        if text.startswith("/"):
            m["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text)}]
    session.log.append({"op": "user", "chat": u, "text": text or f"📱 {contact}"})
    await dp.feed_update(bot, Update.model_validate({"update_id": uid, "message": m}, context={"bot": bot}))


async def tap(u, data, label):
    """Натиснути інлайн-кнопку під останнім повідомленням бота в чаті u."""
    global uid
    uid += 1
    msg = {"message_id": last_id(u), "date": 1765000000, "chat": {"id": u, "type": "private"}, "text": "…"}
    session.log.append({"op": "tap", "chat": u, "text": label})
    session.last_tap_chat = u
    await dp.feed_update(bot, Update.model_validate(
        {"update_id": uid, "callback_query": {"id": str(uid), "from": user(u), "chat_instance": "x",
                                              "data": data, "message": msg}}, context={"bot": bot}))


def last_id(u):
    return [e for e in session.log if e.get("chat") == u and e["op"] in ("send", "edit")][-1]["id"]


def last_text(u):
    return [e for e in session.log if e.get("chat") == u and e["op"] in ("send", "edit")][-1]["text"]


def last_buttons(u):
    return [e for e in session.log if e.get("chat") == u and e["op"] in ("send", "edit")][-1]["buttons"]


async def main():
    sys.stdout.reconfigure(encoding="utf-8")
    checks = []

    def check(name, cond):
        checks.append((name, bool(cond)))
        print(("✅" if cond else "❌"), name)

    await say(OWNER, "/myid")
    check("/myid повертає ID", last_text(OWNER) == f"Ваш Telegram ID: {OWNER}")

    # 1. Повний запис клієнта
    await say(CLIENT, "/start")
    check("старт: меню з двома кнопками", last_buttons(CLIENT) == [["📅 Записатися"], ["🗂 Мої записи"]])
    await tap(CLIENT, "book", "📅 Записатися")
    check("список послуг", "Оберіть послугу" in last_text(CLIENT))
    await tap(CLIENT, "svc:0", "Стрижка")
    days = sum(last_buttons(CLIENT), [])
    check("6 робочих днів без неділі", len(days) == 6 and not any(d.startswith("нд") for d in days))
    await tap(CLIENT, "day:2026-12-07", "пн 07.12")
    times = sum(last_buttons(CLIENT), [])
    check("8 слотів 10:00–17:00", times == [f"{h}:00" for h in range(10, 18)])
    await tap(CLIENT, "time:14:00", "14:00")
    await say(CLIENT, "Олена")
    check("кнопка «Надіслати номер»", last_buttons(CLIENT) == [["📱 Надіслати номер"]])
    await say(CLIENT, "067 12")
    check("неправильний номер відхилено", "Не схоже" in last_text(CLIENT))
    await say(CLIENT, contact="+380001234567")
    check("підсумок перед підтвердженням", "14:00" in last_text(CLIENT) and "Олена" in last_text(CLIENT))
    owner_before = sum(1 for e in session.log if e.get("chat") == OWNER)
    await tap(CLIENT, "ok", "✅ Підтвердити")
    check("запис збережено", "Готово" in last_text(CLIENT))
    check("власнику прийшло сповіщення",
          sum(1 for e in session.log if e.get("chat") == OWNER) == owner_before + 1
          and "Новий запис" in last_text(OWNER))

    # 2. Інший клієнт не бачить зайнятий слот
    await say(OTHER, "/start")
    await tap(OTHER, "book", "📅 Записатися")
    await tap(OTHER, "svc:2", "Консультація")
    await tap(OTHER, "day:2026-12-07", "пн 07.12")
    check("14:00 зник для іншого клієнта", "14:00" not in sum(last_buttons(OTHER), []))

    # 3. Гонка: двоє обрали той самий час, підтверджує другий
    await tap(OTHER, "time:15:00", "15:00")
    await say(OTHER, "Ігор")
    await say(OTHER, "+380007654321")
    app.db.add(CLIENT, "Олена", "+380001234567", "Манікюр", datetime(2026, 12, 7, 15))  # хтось випередив
    await tap(OTHER, "ok", "✅ Підтвердити")
    check("подвійний запис неможливий", "уже недоступний" in last_text(OTHER))

    # 4. Мої записи й скасування
    await tap(CLIENT, "mine", "🗂 Мої записи")
    check("мої записи: 2 записи", last_text(CLIENT).count("•") == 2)
    first_id = app.db.upcoming(CLIENT, FIXED_NOW)[0]["id"]
    await tap(CLIENT, f"del:{first_id}", "✖️ Скасувати пн 07.12 14:00")
    check("скасовано, лишився 1 запис", last_text(CLIENT).count("•") == 1)
    check("власнику прийшло скасування", "Скасовано" in last_text(OWNER))
    left_id = app.db.upcoming(CLIENT, FIXED_NOW)[0]["id"]
    await tap(OTHER, f"del:{left_id}", "✖️ (чужа кнопка)")
    check("чужий запис скасувати не можна", app.db.get(left_id) is not None)

    # 4а. Команда замість імені не зберігається як ім'я
    await tap(CLIENT, "menu", "⬅️ Меню")
    await tap(CLIENT, "book", "📅 Записатися")
    await tap(CLIENT, "svc:1", "Манікюр")
    await tap(CLIENT, "day:2026-12-08", "вт 08.12")
    await tap(CLIENT, "time:11:00", "11:00")
    await say(CLIENT, "/today")
    check("«/today» не стає ім'ям", "Не зрозумів" in last_text(CLIENT))
    await say(CLIENT, "/start")

    # 4б. Власник бачить розклад, клієнт — ні
    await say(OWNER, "/today")
    check("/today: розклад власника", "Сьогодні:" in last_text(OWNER) and "15:00" in last_text(OWNER))
    await say(CLIENT, "/today")
    check("/today недоступний клієнту", "Не зрозумів" in last_text(CLIENT))

    os.environ["ADMIN_ID"] = "ваш-Telegram-ID-числом"
    await say(CLIENT, "/today")
    check("заглушка ADMIN_ID не ламає бота", "Не зрозумів" in last_text(CLIENT))
    os.environ["ADMIN_ID"] = "777"

    # 4в. Перезапуск бота: старі кнопки не «зависають»
    from aiogram.fsm.storage.memory import MemoryStorage
    dp.fsm.storage = MemoryStorage()            # стан у пам'яті зник, як після рестарту
    await tap(CLIENT, "time:16:00", "16:00 (стара кнопка)")
    toast = session.log[-1]
    check("стара кнопка після рестарту → підказка /start",
          toast["op"] == "toast" and "/start" in toast["text"] and toast["alert"])

    # 5. Минулий час не пропонується
    app.now = lambda: datetime(2026, 12, 7, 13, 10)
    await say(OTHER, "/start")
    await tap(OTHER, "book", "📅 Записатися")
    await tap(OTHER, "svc:1", "Манікюр")
    await tap(OTHER, "day:2026-12-07", "пн 07.12")
    check("о 13:10 немає слотів до 14:00", min(sum(last_buttons(OTHER), [])) == "14:00")

    # 6. Час минув, поки клієнт заповнював
    await tap(OTHER, "time:16:00", "16:00")
    await say(OTHER, "Ігор")
    await say(OTHER, "+380007654321")
    app.now = lambda: datetime(2026, 12, 7, 16, 5)
    await tap(OTHER, "ok", "✅ Підтвердити")
    check("минулий час не записується", "уже недоступний" in last_text(OTHER))

    out = Path(__file__).parent / "dialog.json"
    out.write_text(json.dumps(session.log, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(c for _, c in checks)
    print(f"\n{ok}/{len(checks)} перевірок пройдено; діалог → {out.name}")
    app.db.conn.close()
    return ok == len(checks)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)

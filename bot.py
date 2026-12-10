# ============================================================
#   VOX BOT — Render + Supabase + UptimeRobot
#   aiogram 3, PostgreSQL (asyncpg), DeepSeek AI
# ============================================================
import asyncio
import html
import json
import logging
import os
import random
import re
import secrets
import ssl
import string
import time
import urllib.parse

import aiohttp
import asyncpg
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, Message, CallbackQuery,
    BotCommand, BusinessConnection, BusinessMessagesDeleted,
    LabeledPrice, PreCheckoutQuery, FSInputFile, URLInputFile,
)
from aiogram.enums import DiceEmoji, ParseMode, ChatAction
from aiogram.client.default import DefaultBotProperties

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except Exception:
    HAS_PIL = False

try:
    import yt_dlp
    HAS_YTDLP = True
except Exception:
    HAS_YTDLP = False

try:
    from gtts import gTTS
    HAS_GTTS = True
except Exception:
    HAS_GTTS = False


# ==================== НАСТРОЙКИ ====================
BOT_TOKEN        = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
ADMIN_ID         = int(os.getenv("ADMIN_ID", "1218585792"))
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip().strip('"').strip("'")
DATABASE_URL     = os.getenv("DATABASE_URL", "").strip().strip('"').strip("'")
PORT             = int(os.getenv("PORT", "10000"))
BOT_USERNAME     = os.getenv("BOT_USERNAME", "VoxHelper_bot")
ADMIN_USERNAME   = "@fluckwh_666"
REQUIRE_SUB      = True

PLANS = {
    "1m":   ("1 месяц",   30,    119),
    "3m":   ("3 месяца",  90,    299),
    "6m":   ("6 месяцев", 180,   549),
    "life": ("Навсегда",  36500, 999),
}

DEEPSEEK_MODEL = "deepseek-chat"
TMP_DIR = "/tmp/vox"
os.makedirs(TMP_DIR, exist_ok=True)

print(f"[CHECK] BOT_TOKEN длина={len(BOT_TOKEN)}, двоеточие={':' in BOT_TOKEN}")
print(f"[CHECK] DATABASE_URL есть={bool(DATABASE_URL)}, начало={DATABASE_URL[:15]!r}")
print(f"[CHECK] DEEPSEEK_API_KEY есть={bool(DEEPSEEK_API_KEY)}")
# ===================================================

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vox")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp  = Dispatcher()

pool: asyncpg.Pool = None


# ==================== БАЗА ДАННЫХ ====================
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id     BIGINT PRIMARY KEY,
    username    TEXT,
    first_name  TEXT,
    sub_days    INTEGER DEFAULT 0,
    referrer_id BIGINT,
    joined      BIGINT DEFAULT 0,
    banned      INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS connections (
    connection_id TEXT PRIMARY KEY,
    owner_id      BIGINT,
    owner_chat_id BIGINT,
    enabled       INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS messages (
    message_id    BIGINT,
    chat_id       BIGINT,
    connection_id TEXT,
    user_id       BIGINT,
    username      TEXT,
    text          TEXT,
    media_type    TEXT,
    media_file_id TEXT,
    from_owner    INTEGER DEFAULT 0,
    date          BIGINT,
    PRIMARY KEY (message_id, chat_id)
);
CREATE TABLE IF NOT EXISTS settings (
    connection_id TEXT,
    chat_id       BIGINT,
    key           TEXT,
    value         TEXT,
    PRIMARY KEY (connection_id, chat_id, key)
);
CREATE TABLE IF NOT EXISTS mutes (
    connection_id TEXT,
    chat_id       BIGINT,
    user_id       BIGINT,
    PRIMARY KEY (connection_id, chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS payments (
    charge_id TEXT PRIMARY KEY,
    user_id   BIGINT,
    plan      TEXT,
    stars     INTEGER,
    date      BIGINT
);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id BIGSERIAL PRIMARY KEY,
    user_id   BIGINT,
    topic     TEXT,
    text      TEXT,
    status    TEXT DEFAULT 'open',
    date      BIGINT
);
"""


async def db_init():
    global pool
    if not DATABASE_URL:
        raise RuntimeError("Нет DATABASE_URL")
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE
    pool = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=5,
        command_timeout=30, statement_cache_size=0, ssl=ssl_ctx)
    async with pool.acquire() as c:
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            await c.execute(stmt)
    log.info("Database connected OK")


async def fetchrow(sql, *args):
    async with pool.acquire() as c:
        return await c.fetchrow(sql, *args)


async def fetchall(sql, *args):
    async with pool.acquire() as c:
        return await c.fetch(sql, *args)


async def execute(sql, *args):
    async with pool.acquire() as c:
        return await c.execute(sql, *args)


async def get_user(uid):
    return await fetchrow("SELECT * FROM users WHERE user_id = $1", uid)


async def add_user(user: types.User = None, uid: int = None, referrer_id=None) -> bool:
    uid = uid or (user.id if user else None)
    if uid is None:
        return False
    row = await get_user(uid)
    if row:
        if user:
            await execute(
                "UPDATE users SET username=$1, first_name=$2 WHERE user_id=$3",
                user.username, user.first_name, uid)
        return False
    await execute(
        """INSERT INTO users (user_id, username, first_name, referrer_id, joined)
           VALUES ($1,$2,$3,$4,$5) ON CONFLICT (user_id) DO NOTHING""",
        uid,
        user.username if user else None,
        user.first_name if user else None,
        referrer_id,
        int(time.time()))
    if referrer_id and await get_user(referrer_id):
        await execute("UPDATE users SET sub_days = sub_days + 1 WHERE user_id = $1", referrer_id)
        await execute("UPDATE users SET sub_days = sub_days + 1 WHERE user_id = $1", uid)
        return True
    return False


async def save_connection(bc: BusinessConnection):
    await execute(
        """INSERT INTO connections (connection_id, owner_id, owner_chat_id, enabled)
           VALUES ($1,$2,$3,$4)
           ON CONFLICT (connection_id) DO UPDATE SET
             owner_id=EXCLUDED.owner_id,
             owner_chat_id=EXCLUDED.owner_chat_id,
             enabled=EXCLUDED.enabled""",
        bc.id, bc.user.id, bc.user_chat_id,
        1 if getattr(bc, "is_enabled", True) else 0)


async def owner_of(connection_id: str):
    row = await fetchrow(
        "SELECT owner_id, owner_chat_id FROM connections WHERE connection_id = $1",
        connection_id)
    if row:
        return row["owner_id"], row["owner_chat_id"]
    return ADMIN_ID, ADMIN_ID


async def sub_ok(owner_id: int) -> bool:
    if not REQUIRE_SUB or owner_id == ADMIN_ID:
        return True
    row = await get_user(owner_id)
    return bool(row and row["sub_days"] > 0)


async def get_set(cid, chat_id, key, default=""):
    row = await fetchrow(
        "SELECT value FROM settings WHERE connection_id=$1 AND chat_id=$2 AND key=$3",
        cid, chat_id, key)
    return row["value"] if row else default


async def set_set(cid, chat_id, key, value):
    await execute(
        """INSERT INTO settings (connection_id, chat_id, key, value) VALUES ($1,$2,$3,$4)
           ON CONFLICT (connection_id, chat_id, key) DO UPDATE SET value=EXCLUDED.value""",
        cid, chat_id, key, str(value))


async def toggle_set(cid, chat_id, key) -> bool:
    new = "0" if await get_set(cid, chat_id, key, "0") == "1" else "1"
    await set_set(cid, chat_id, key, new)
    return new == "1"


async def is_muted(cid, chat_id, uid) -> bool:
    return await fetchrow(
        "SELECT 1 FROM mutes WHERE connection_id=$1 AND chat_id=$2 AND user_id=$3",
        cid, chat_id, uid) is not None


# ==================== ВНЕШНИЕ API ====================
async def http_json(url, method="GET", **kw):
    async with aiohttp.ClientSession() as s:
        async with s.request(method, url, timeout=aiohttp.ClientTimeout(total=90), **kw) as r:
            return await r.json(content_type=None)


async def http_text(url):
    async with aiohttp.ClientSession() as s:
        async with s.get(url, timeout=aiohttp.ClientTimeout(total=30)) as r:
            return await r.text()


async def ai_text(prompt: str, system: str = None) -> str:
    url = "https://api.deepseek.com/chat/completions"
    headers = {"Authorization": f"Bearer {DEEPSEEK_API_KEY}",
               "Content-Type": "application/json"}
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    body = {"model": DEEPSEEK_MODEL, "messages": messages,
            "temperature": 0.7, "max_tokens": 800}
    try:
        data = await http_json(url, "POST", json=body, headers=headers)
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        log.warning("DeepSeek error: %s", e)
        return "⚠️ AI сейчас недоступен."


async def translate_text(text: str, lang: str) -> str:
    return await ai_text(
        text,
        system=(f"Переведи текст пользователя на язык с кодом '{lang}'. "
                f"Верни ТОЛЬКО перевод, без кавычек и пояснений."))


async def run_ff(args) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL)
        await proc.communicate()
        return proc.returncode == 0
    except FileNotFoundError:
        return False


def tmp(name):
    return os.path.join(TMP_DIR, f"{int(time.time()*1000)}_{random.randint(100,999)}_{name}")


# ==================== МЕНЮ ====================
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start",  description="Запустить бота"),
        BotCommand(command="menu",   description="Главное меню"),
        BotCommand(command="help",   description="Что умеет бот"),
        BotCommand(command="ref",    description="Реферальная ссылка"),
        BotCommand(command="buy",    description="Купить подписку"),
        BotCommand(command="dice",   description="Кинуть кубик"),
    ])


def kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📖 Информация", callback_data="m_info"),
         InlineKeyboardButton(text="💎 Подписка",   callback_data="m_sub")],
        [InlineKeyboardButton(text="📜 Команды",    callback_data="m_cmds"),
         InlineKeyboardButton(text="❓ FAQ",        callback_data="m_faq")],
        [InlineKeyboardButton(text="🤝 Реферальная программа", callback_data="m_ref")],
        [InlineKeyboardButton(text="🆘 Поддержка",  callback_data="m_support")],
    ])


def kb_back(to="m_root"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="« Вернуться назад", callback_data=to)]])


CMD_PAGES = {
"info": """<b>ℹ️ Информация</b>
<code>.help</code> — список команд
<code>.ping</code> — проверка связи
<code>.online</code> — вечный онлайн
<code>.fuck</code> — чёрная анимация
<code>.love</code> — сердечко
<code>.gay</code> — шуточный процент
<code>.secret текст</code> — спойлер с анимацией
<code>.type текст</code> — печать по буквам
<code>.podkat</code> — случайный подкат
<code>.troll</code> — автоответы-подколы
<code>.info</code> — инфо о пользователе
<code>.who</code> — WHOIS пользователя
<code>.calc выражение</code> — калькулятор
<code>.weather город</code> — погода
<code>.time город</code> — время по городу
<code>.password N</code> — генератор пароля
<code>.crypto 1 btc usd</code> — курсы крипты""",

"style": """<b>🎨 Оформление</b>
<code>.kawaii</code> — кавай-режим
<code>.bold</code> — жирный текст
<code>.italic</code> — курсив
<code>.underline</code> — подчёркнутый
<code>.monospace</code> — моноширинный
<code>.clone</code> — повтор сообщений собеседника
<code>.language ru|en|...</code> — автоперевод
<code>.language off</code> — выключить перевод""",

"games": """<b>🎮 Игры</b>
<code>.xo</code> — крестики-нолики (ходы: .xo 5)
<code>.mins</code> — сапёр (открыть: .mins 7)
<code>.dice</code> — Telegram-кубик
<code>.casino</code> — слот-машина
<code>.tod</code> — правда или действие""",

"voice": """<b>🎙 Голос</b>
<code>.tts текст</code> — текст в голосовое
<code>.voicefx бас|хелий|робот|эхо</code> — эффекты""",

"media": """<b>🖼 Медиа</b>
<code>.watermark текст</code> — водяной знак на фото
<code>.story</code> — разрезать фото на сетку 3×3
<code>.circle</code> — кружок из видео
<code>.round</code> — быстрый кружок
<code>.qr текст</code> — QR-код
<code>.tt ссылка</code> — скачать TikTok
<code>.inst ссылка</code> — скачать Instagram
<code>.yt ссылка</code> — скачать YouTube
<code>.music запрос</code> — найти музыку""",

"profile": """<b>👤 Профиль</b>
<code>.copytg</code> — скопировать профиль (реплай)
<code>.who</code> — WHOIS пользователя""",

"ai": """<b>🤖 AI</b>
<code>.ai вопрос</code> — спросить AI
<code>.autoai</code> — автоответы AI в этом чате""",

"mod": """<b>🛡 Модерация</b>
<code>.mute</code> / <code>.unmute</code> — мут по реплаю
<code>.pin</code> / <code>.unpin</code> — закреп по реплаю
<code>.spam N текст</code> — спам N сообщений
<code>.stop</code> — остановить спам
<code>.del N</code> — удалить N своих сообщений""",
}


def kb_cmds():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="ℹ️ Информация", callback_data="c_info"),
         InlineKeyboardButton(text="🎨 Оформление", callback_data="c_style")],
        [InlineKeyboardButton(text="🎮 Игры",       callback_data="c_games"),
         InlineKeyboardButton(text="🎙 Голос",      callback_data="c_voice")],
        [InlineKeyboardButton(text="🖼 Медиа",      callback_data="c_media"),
         InlineKeyboardButton(text="👤 Профиль",    callback_data="c_profile")],
        [InlineKeyboardButton(text="🤖 AI",         callback_data="c_ai"),
         InlineKeyboardButton(text="🛡 Модерация",  callback_data="c_mod")],
        [InlineKeyboardButton(text="« Вернуться назад", callback_data="m_root")],
    ])


FAQ_TEXT = (
    "<b>Часто задаваемые вопросы:</b>\n\n"
    "• <i>Может ли Vox украсть мои данные?</i>\n"
    "— Нет. Сообщения хранятся только для функции анти-удаления.\n\n"
    "• <i>Какие команды доступны?</i>\n"
    "— Все команды через <code>.help</code> или в меню.\n\n"
    "• <i>Почему бот не реагирует в моих чатах?</i>\n"
    "— Нужен Telegram Premium и подключение в разделе «Telegram для бизнеса».\n\n"
    "• <i>Куда приходят удалённые сообщения?</i>\n"
    "— В личный чат с ботом, тому кто его подключил."
)


# ==================== СТАРТ И МЕНЮ ====================
@dp.message(CommandStart())
async def cmd_start(message: Message):
    args = (message.text or "").split()
    ref = None
    if len(args) > 1 and args[1].isdigit():
        ref = int(args[1])
        if ref == message.from_user.id:
            ref = None
    bonus = await add_user(message.from_user, referrer_id=ref)
    if bonus and ref:
        await message.answer("🎉 Ты пришёл по приглашению! Вам обоим +1 день подписки.")
        try:
            await bot.send_message(ref, "🎉 По твоей ссылке зашёл новый пользователь! +1 день.")
        except Exception:
            pass
    await message.answer(
        f"👋 Привет, {html.escape(message.from_user.first_name or '')}!\n\n"
        f"Это <b>Vox</b> — помощник для Telegram Business.\n"
        f"Сохраняю удалённые и изменённые сообщения, 40+ команд в твоих чатах.\n\n"
        f"Выбери раздел:", reply_markup=kb_main())


@dp.message(Command("menu"))
async def cmd_menu(message: Message):
    await add_user(message.from_user)
    await message.answer("Главное меню:", reply_markup=kb_main())


@dp.message(Command("help"))
async def cmd_help_pm(message: Message):
    await message.answer("📜 Навигация по командам:", reply_markup=kb_cmds())


@dp.message(Command("ref"))
async def cmd_ref(message: Message):
    link = f"https://t.me/{BOT_USERNAME}?start={message.from_user.id}"
    await message.answer(f"🤝 Твоя ссылка:\n<code>{link}</code>\nЗа каждого друга +1 день.")


@dp.message(Command("dice"))
async def cmd_dice_pm(message: Message):
    await message.answer_dice(emoji=DiceEmoji.DICE)


@dp.callback_query(F.data.startswith("c_"))
async def cb_cmds(cb: CallbackQuery):
    await cb.message.edit_text(CMD_PAGES.get(cb.data[2:], "Пусто"),
                               reply_markup=kb_back("m_cmds"))
    await cb.answer()


@dp.callback_query(F.data.startswith("m_"))
async def cb_menu(cb: CallbackQuery):
    act = cb.data[2:]
    uid = cb.from_user.id
    await add_user(cb.from_user)

    if act == "root":
        await cb.message.edit_text("Главное меню:", reply_markup=kb_main())
    elif act == "info":
        await cb.message.edit_text(
            "ℹ️ <b>Vox</b> — бот для Telegram Business.\n\n"
            "• Ловлю удалённые и изменённые сообщения\n"
            "• 40+ команд прямо в личных чатах\n"
            "• AI-ответы, оформление, игры, медиа\n\n"
            f"Подключение: Настройки → Telegram для бизнеса → Чат-боты → @{BOT_USERNAME}",
            reply_markup=kb_back())
    elif act == "cmds":
        await cb.message.edit_text("📜 Навигация по командам:", reply_markup=kb_cmds())
    elif act == "faq":
        await cb.message.edit_text(FAQ_TEXT, reply_markup=kb_back())
    elif act == "sub":
        row = await get_user(uid)
        days = row["sub_days"] if row else 0
        status = (f"💎 Подписка активна. Осталось дней: <b>{days}</b>"
                  if days > 0 else "💎 Подписка <b>неактивна</b>")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🛒 Купить за ⭐", callback_data="buy_open")],
            [InlineKeyboardButton(text="🤝 Пригласить друга (+1 день)", callback_data="m_ref")],
            [InlineKeyboardButton(text="« Вернуться назад", callback_data="m_root")]])
        await cb.message.edit_text(f"{status}\n\nВыбери действие:", reply_markup=kb)
    elif act == "ref":
        link = f"https://t.me/{BOT_USERNAME}?start={uid}"
        row = await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id = $1", uid)
        await cb.message.edit_text(
            f"🤝 <b>Реферальная программа</b>\n\nТвоя ссылка:\n<code>{link}</code>\n\n"
            f"Приглашено: <b>{row['c']}</b>\nЗа каждого друга +1 день обоим.",
            reply_markup=kb_back())
    elif act == "support":
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎫 Новый тикет", callback_data="t_new")],
            [InlineKeyboardButton(text="📁 Мои тикеты",  callback_data="t_my")],
            [InlineKeyboardButton(text="« Вернуться назад", callback_data="m_root")]])
        await cb.message.edit_text(
            "🆘 <b>Поддержка Vox</b>\n\nОпиши проблему — создадим тикет.\n\n"
            f"Срочно: {ADMIN_USERNAME}", reply_markup=kb)
    await cb.answer()


# ==================== ПОКУПКА ЗА ЗВЁЗДЫ ====================
def kb_plans():
    rows = [[InlineKeyboardButton(text=f"{t} — {p} ⭐", callback_data=f"buy_{k}")]
            for k, (t, d, p) in PLANS.items()]
    rows.append([InlineKeyboardButton(text="« Вернуться назад", callback_data="m_sub")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(Command("buy"))
async def cmd_buy(message: Message):
    await add_user(message.from_user)
    await message.answer("🛒 <b>Выбери тариф.</b>\nОплата — Telegram Stars ⭐",
                         reply_markup=kb_plans())


@dp.callback_query(F.data == "buy_open")
async def cb_buy_open(cb: CallbackQuery):
    await cb.message.edit_text("🛒 <b>Выбери тариф.</b>\nОплата — Telegram Stars ⭐",
                               reply_markup=kb_plans())
    await cb.answer()


@dp.callback_query(F.data.startswith("buy_"))
async def cb_buy_plan(cb: CallbackQuery):
    key = cb.data[4:]
    if key not in PLANS:
        await cb.answer()
        return
    title, days, price = PLANS[key]
    await cb.answer()
    await bot.send_invoice(
        chat_id=cb.from_user.id,
        title=f"Подписка Vox — {title}",
        description=f"Полный доступ ко всем функциям Vox на {days} дн.",
        payload=f"plan:{key}",
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=price)],
        start_parameter="vox-sub")


@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(q.id, ok=True)


@dp.message(F.successful_payment)
async def on_paid(message: Message):
    sp  = message.successful_payment
    key = sp.invoice_payload.split("plan:", 1)[-1]
    if key not in PLANS:
        return
    title, days, price = PLANS[key]
    await add_user(message.from_user)
    await execute("UPDATE users SET sub_days = sub_days + $1 WHERE user_id = $2",
                  days, message.from_user.id)
    await execute(
        """INSERT INTO payments (charge_id, user_id, plan, stars, date)
           VALUES ($1,$2,$3,$4,$5) ON CONFLICT (charge_id) DO NOTHING""",
        sp.telegram_payment_charge_id, message.from_user.id, key, price, int(time.time()))
    row = await get_user(message.from_user.id)
    await message.answer(
        f"✅ <b>Оплата прошла!</b>\nТариф: <b>{title}</b> (+{days} дн.)\n"
        f"💎 Всего дней: <b>{row['sub_days']}</b>\n\n"
        f"Теперь подключи бота: Настройки → Telegram для бизнеса → Чат-боты.")
    try:
        await bot.send_message(
            ADMIN_ID,
            f"💰 Оплата: {price} ⭐\nТариф: {title}\n"
            f"User: <code>{message.from_user.id}</code> @{message.from_user.username}\n"
            f"charge_id: <code>{sp.telegram_payment_charge_id}</code>")
    except Exception:
        pass


# ==================== ТИКЕТЫ ====================
awaiting_ticket: set = set()


@dp.callback_query(F.data == "t_new")
async def cb_ticket_new(cb: CallbackQuery):
    awaiting_ticket.add(cb.from_user.id)
    await cb.message.edit_text(
        "✍️ Напиши описание проблемы следующим сообщением.\nОтмена — /menu",
        reply_markup=kb_back("m_support"))
    await cb.answer()


@dp.callback_query(F.data == "t_my")
async def cb_ticket_my(cb: CallbackQuery):
    rows = await fetchall(
        "SELECT * FROM tickets WHERE user_id = $1 ORDER BY ticket_id DESC LIMIT 10",
        cb.from_user.id)
    if not rows:
        txt = "📁 У тебя пока нет тикетов."
    else:
        txt = "📁 <b>Мои тикеты:</b>\n\n" + "\n".join(
            f"#{r['ticket_id']} — {'🟢 открыт' if r['status']=='open' else '⚪️ закрыт'}\n"
            f"<i>{html.escape((r['text'] or '')[:60])}</i>" for r in rows)
    await cb.message.edit_text(txt, reply_markup=kb_back("m_support"))
    await cb.answer()


@dp.message(lambda m: m.from_user and m.from_user.id in awaiting_ticket)
async def on_ticket_text(message: Message):
    if message.text and message.text.startswith("/"):
        awaiting_ticket.discard(message.from_user.id)
        return
    awaiting_ticket.discard(message.from_user.id)
    text = message.text or message.caption or "(медиа)"
    row = await fetchrow(
        "INSERT INTO tickets (user_id, topic, text, date) VALUES ($1,$2,$3,$4) RETURNING ticket_id",
        message.from_user.id, "general", text, int(time.time()))
    tid = row["ticket_id"]
    await message.answer(f"✅ Тикет <b>#{tid}</b> создан. Ответ придёт сюда.",
                         reply_markup=kb_back("m_support"))
    try:
        u = message.from_user
        await bot.send_message(
            ADMIN_ID,
            f"🎫 <b>Новый тикет #{tid}</b>\n"
            f"От: {html.escape(u.full_name or '')} @{u.username or '—'} (<code>{u.id}</code>)\n\n"
            f"{html.escape(text)}\n\nОтветить: <code>/answer {tid} текст</code>")
        if not message.text:
            await message.copy_to(ADMIN_ID)
    except Exception:
        pass


# ==================== АДМИН-ПАНЕЛЬ ====================
@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    total  = (await fetchrow("SELECT COUNT(*) c FROM users"))["c"]
    active = (await fetchrow("SELECT COUNT(*) c FROM users WHERE sub_days > 0"))["c"]
    conns  = (await fetchrow("SELECT COUNT(*) c FROM connections WHERE enabled = 1"))["c"]
    stars  = (await fetchrow("SELECT COALESCE(SUM(stars),0) s FROM payments"))["s"]
    msgs   = (await fetchrow("SELECT COUNT(*) c FROM messages"))["c"]
    await message.answer(
        f"🛠 <b>Админ-панель</b>\n\n"
        f"👥 Пользователей: <b>{total}</b>\n"
        f"💎 С подпиской: <b>{active}</b>\n"
        f"🔌 Активных подключений: <b>{conns}</b>\n"
        f"⭐ Заработано: <b>{stars}</b>\n"
        f"💾 Сообщений в базе: <b>{msgs}</b>\n\n"
        f"<code>/give ID дни</code>\n"
        f"<code>/take ID дни</code>\n"
        f"<code>/refund ID charge_id</code>\n"
        f"<code>/answer ID текст</code>\n"
        f"<code>/broadcast текст</code>")


@dp.message(Command("give"))
async def cmd_give(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, days = message.text.split()
        await add_user(uid=int(uid))
        await execute("UPDATE users SET sub_days = sub_days + $1 WHERE user_id = $2",
                      int(days), int(uid))
        await message.answer(f"✅ Выдано {days} дн. пользователю {uid}")
        try:
            await bot.send_message(int(uid), f"🎁 Тебе начислено <b>{days}</b> дней подписки!")
        except Exception:
            pass
    except Exception as e:
        await message.answer(f"Формат: /give ID дни\n{e}")


@dp.message(Command("take"))
async def cmd_take(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, days = message.text.split()
        await execute(
            "UPDATE users SET sub_days = GREATEST(0, sub_days - $1) WHERE user_id = $2",
            int(days), int(uid))
        await message.answer(f"✅ Снято {days} дн. у {uid}")
    except Exception as e:
        await message.answer(f"Формат: /take ID дни\n{e}")


@dp.message(Command("refund"))
async def cmd_refund(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, charge = message.text.split()
        await bot.refund_star_payment(user_id=int(uid), telegram_payment_charge_id=charge)
        await message.answer("✅ Звёзды возвращены.")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@dp.message(Command("answer"))
async def cmd_answer(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Формат: /answer ID текст")
        return
    tid, text = int(parts[1]), parts[2]
    row = await fetchrow("SELECT * FROM tickets WHERE ticket_id = $1", tid)
    if not row:
        await message.answer("Тикет не найден.")
        return
    try:
        await bot.send_message(row["user_id"],
                               f"💬 <b>Ответ по тикету #{tid}:</b>\n\n{html.escape(text)}")
        await execute("UPDATE tickets SET status='closed' WHERE ticket_id = $1", tid)
        await message.answer("✅ Отправлено, тикет закрыт.")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@dp.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Формат: /broadcast текст")
        return
    rows = await fetchall("SELECT user_id FROM users")
    ok = fail = 0
    for r in rows:
        try:
            await bot.send_message(r["user_id"], parts[1])
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await message.answer(f"📣 Отправлено: {ok}, ошибок: {fail}")


# ==================== BUSINESS: ПОДКЛЮЧЕНИЕ ====================
@dp.business_connection()
async def on_business_connection(bc: BusinessConnection):
    await save_connection(bc)
    await add_user(bc.user)
    try:
        if getattr(bc, "is_enabled", True):
            await bot.send_message(
                bc.user_chat_id,
                "✅ <b>Vox подключён!</b>\n\n"
                "Слежу за удалением и изменением сообщений в твоих чатах.\n"
                "Команды — через точку: <code>.help</code>, <code>.ping</code> и т.д.")
        else:
            await bot.send_message(bc.user_chat_id, "⚠️ Vox отключён от бизнес-аккаунта.")
    except Exception as e:
        log.warning("connection notify: %s", e)


# ==================== BUSINESS: ПРИЁМ СООБЩЕНИЙ ====================
bg_tasks: dict = {}

KAOMOJI = ["(｡•́‿•̀｡)", "(≧◡≦)", "ʕ•ᴥ•ʔ", "(＾• ω •＾)", "(´｡• ᵕ •｡`)", "♡(ᐢ ᴥ ᐢ)"]
PODKATY = [
    "Ты случайно не Wi-Fi? Потому что я чувствую связь.",
    "У тебя есть карта? Я заблудился в твоих глазах.",
    "Если бы красота была преступлением, тебе дали бы пожизненное.",
    "Я не фотограф, но могу представить нас вместе.",
    "Твоя улыбка — лучшее, что случилось с этим чатом.",
    "Говорят, счастье не купишь. А твой номер сколько стоит?",
    "Ты не устала? Весь день бегаешь у меня в голове.",
]
TROLL_REPLIES = [
    "ага, конечно 🙂", "это ты сейчас серьёзно?", "сильное заявление",
    "я записал, потом посмеёмся", "ну ты и выдал", "допустим...",
    "звучит как план, который точно провалится",
]
TOD_TRUTH = [
    "Какой самый странный поиск был в твоём браузере?",
    "Кому ты писал(а) последним в 3 часа ночи?",
    "Самый стыдный момент за последний год?",
    "Сколько раз ты перечитывал(а) сообщение перед отправкой?",
    "За кем ты тайно следишь в соцсетях?",
]
TOD_DARE = [
    "Отправь последнее фото из галереи.",
    "Напиши бывшему(ей) 'привет' и покажи скрин.",
    "Поставь мою аватарку на час.",
    "Отправь голосовое, где поёшь припев любимой песни.",
    "Напиши в сторис случайную цитату без объяснений.",
]


@dp.business_message()
async def on_business_message(message: types.Message):
    cid = message.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)
    if not message.from_user:
        return
    is_owner = message.from_user.id == owner_id

    text   = message.text or message.caption
    m_type = m_file = None
    if message.photo:        m_type, m_file = "photo",      message.photo[-1].file_id
    elif message.video:      m_type, m_file = "video",      message.video.file_id
    elif message.video_note: m_type, m_file = "video_note", message.video_note.file_id
    elif message.document:   m_type, m_file = "document",   message.document.file_id
    elif message.voice:      m_type, m_file = "voice",      message.voice.file_id
    elif message.audio:      m_type, m_file = "audio",      message.audio.file_id
    elif message.sticker:    m_type, m_file = "sticker",    message.sticker.file_id

    await execute(
        """INSERT INTO messages
             (message_id, chat_id, connection_id, user_id, username,
              text, media_type, media_file_id, from_owner, date)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
           ON CONFLICT (message_id, chat_id) DO UPDATE SET
             text=EXCLUDED.text,
             media_type=EXCLUDED.media_type,
             media_file_id=EXCLUDED.media_file_id""",
        message.message_id, message.chat.id, cid,
        message.from_user.id, message.from_user.username,
        text, m_type, m_file,
        1 if is_owner else 0, int(message.date.timestamp()))

    if not is_owner:
        if await is_muted(cid, message.chat.id, message.from_user.id):
            try:
                await bot.delete_business_messages(business_connection_id=cid,
                                                   message_ids=[message.message_id])
            except Exception:
                pass
            return

        if await get_set(cid, message.chat.id, "clone", "0") == "1" and text:
            try:
                await message.answer(html.escape(text))
            except Exception:
                pass

        if await get_set(cid, message.chat.id, "troll", "0") == "1" and text:
            await asyncio.sleep(random.uniform(1, 2.5))
            try:
                await message.reply(random.choice(TROLL_REPLIES))
            except Exception:
                pass

        if await get_set(cid, message.chat.id, "autoai", "0") == "1" and text:
            try:
                await bot.send_chat_action(message.chat.id, ChatAction.TYPING,
                                           business_connection_id=cid)
            except Exception:
                pass
            ans = await ai_text(
                text,
                system="Ты — владелец этого аккаунта. Отвечай коротко, "
                       "по-человечески, в 1-2 предложения, на языке собеседника.")
            try:
                await message.reply(html.escape(ans)[:3000])
            except Exception:
                pass
        return

    if text and text.startswith("."):
        if not await sub_ok(owner_id):
            try:
                await message.reply("💎 Нужна активная подписка. Открой бота — /buy")
            except Exception:
                pass
            return
        await handle_business_command(message, cid, owner_id, owner_chat_id)
        return

    if message.text:
        await apply_style(message, cid)


async def apply_style(message: types.Message, cid: str):
    chat_id = message.chat.id
    out     = message.text
    lang    = await get_set(cid, chat_id, "language", "")
    changed = False

    if lang:
        out     = await translate_text(out, lang)
        changed = True

    esc = html.escape(out)

    if await get_set(cid, chat_id, "kawaii",    "0") == "1":
        esc = f"{esc} {random.choice(KAOMOJI)}"; changed = True
    if await get_set(cid, chat_id, "monospace", "0") == "1":
        esc = f"<code>{esc}</code>";              changed = True
    if await get_set(cid, chat_id, "bold",      "0") == "1":
        esc = f"<b>{esc}</b>";                    changed = True
    if await get_set(cid, chat_id, "italic",    "0") == "1":
        esc = f"<i>{esc}</i>";                    changed = True
    if await get_set(cid, chat_id, "underline", "0") == "1":
        esc = f"<u>{esc}</u>";                    changed = True

    if changed:
        try:
            await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id,
                                        message_id=message.message_id, text=esc)
        except Exception:
            pass


# ==================== BUSINESS: КОМАНДЫ ====================
HELP_BUSINESS = (
    "📜 <b>Команды Vox</b>\n\n"
    "<b>Инфо:</b> .help .ping .online .info .who .calc .weather .time .password .crypto\n"
    "<b>Веселье:</b> .fuck .love .gay .secret .type .podkat .troll\n"
    "<b>Стиль:</b> .kawaii .bold .italic .underline .monospace .clone .language\n"
    "<b>Игры:</b> .xo .mins .dice .casino .tod\n"
    "<b>Голос:</b> .tts .voicefx\n"
    "<b>Медиа:</b> .watermark .story .circle .round .qr .tt .inst .yt .music\n"
    "<b>AI:</b> .ai .autoai\n"
    "<b>Мод:</b> .mute .unmute .pin .unpin .spam .stop .del"
)


async def handle_business_command(message: types.Message, cid, owner_id, owner_chat_id):
    raw   = message.text
    parts = raw.split(maxsplit=1)
    cmd   = parts[0].lower()
    arg   = parts[1].strip() if len(parts) > 1 else ""
    chat_id = message.chat.id
    reply   = message.reply_to_message

    async def edit(txt):
        try:
            await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id,
                                        message_id=message.message_id, text=txt)
        except Exception:
            pass

    # --- ИНФО ---
    if cmd == ".help":
        await edit(HELP_BUSINESS)

    elif cmd == ".ping":
        t0 = time.monotonic()
        await edit("🏓 pong")
        await edit(f"🏓 pong — {int((time.monotonic()-t0)*1000)} мс")

    elif cmd == ".online":
        on  = await toggle_set(cid, chat_id, "online")
        key = (cid, chat_id, "online")
        old = bg_tasks.pop(key, None)
        if old:
            old.cancel()
        if on:
            async def keep_online():
                while True:
                    try:
                        await bot.send_chat_action(chat_id, ChatAction.TYPING,
                                                   business_connection_id=cid)
                    except Exception:
                        return
                    await asyncio.sleep(4)
            bg_tasks[key] = asyncio.create_task(keep_online())
            await edit("🟢 Вечный онлайн включён")
        else:
            await edit("⚪️ Вечный онлайн выключен")

    elif cmd == ".fuck":
        for f in ["⬛","⬛⬛","⬛⬛⬛","⬛⬛⬛⬛","⬛⬛⬛⬛⬛",
                  "⬛⬛⬛⬛","⬛⬛⬛","⬛⬛","⬛"]:
            await edit(f); await asyncio.sleep(0.25)
        await edit("<b>ПОШЁЛ НАХУЙ</b>")

    elif cmd == ".love":
        for f in ["❤️","❤️🧡","❤️🧡💛","❤️🧡💛💚","❤️🧡💛💚💙",
                  "❤️🧡💛💚💙💜","💜💙💚💛🧡❤️","💖","💘","💝"]:
            await edit(f); await asyncio.sleep(0.3)
        await edit("💖 я тебя люблю 💖")

    elif cmd == ".gay":
        target = reply.from_user.first_name if reply else message.from_user.first_name
        for _ in range(5):
            await edit(f"🌈 Сканирую {html.escape(target or '')}... {random.randint(0,100)}%")
            await asyncio.sleep(0.3)
        await edit(f"🌈 {html.escape(target or '')} — <b>{random.randint(0,100)}%</b> гей.")

    elif cmd == ".secret":
        hidden = arg or "это секрет"
        for f in ["▱▱▱▱▱","▰▱▱▱▱","▰▰▱▱▱","▰▰▰▱▱","▰▰▰▰▱","▰▰▰▰▰"]:
            await edit(f"🔐 {f}"); await asyncio.sleep(0.3)
        await edit(f"🔓 <tg-spoiler>{html.escape(hidden)}</tg-spoiler>")

    elif cmd == ".type":
        if not arg:
            await edit("Формат: .type текст"); return
        cur = ""
        for ch in arg:
            cur += ch
            await asyncio.sleep(0.08)
            await edit(html.escape(cur) + "▌")
        await edit(html.escape(arg))

    elif cmd == ".podkat":
        await edit(random.choice(PODKATY))

    elif cmd == ".troll":
        on = await toggle_set(cid, chat_id, "troll")
        await edit("😈 Подколы включены" if on else "😇 Подколы выключены")

    elif cmd == ".info":
        u = reply.from_user if reply else message.from_user
        await edit(
            f"👤 <b>Информация</b>\n"
            f"Имя: {html.escape(u.first_name or '')} {html.escape(u.last_name or '')}\n"
            f"@{u.username or '—'}\n"
            f"ID: <code>{u.id}</code>\n"
            f"Премиум: {'да' if u.is_premium else 'нет'}\n"
            f"Язык: {u.language_code or '—'}")

    elif cmd == ".who":
        u   = reply.from_user if reply else message.from_user
        ava = "—"
        try:
            ch = await bot.get_chat(u.id)
            if ch.photo:
                ava = "есть"
        except Exception:
            pass
        await edit(
            f"╭─────────────────\n│ 🪪 <b>WHOIS</b>\n├─────────────────\n"
            f"│ Имя: {html.escape(u.full_name or '')}\n│ @{u.username or 'нет'}\n"
            f"│ ID: <code>{u.id}</code>\n│ Premium: {'⭐ да' if u.is_premium else '— нет'}\n"
            f"│ Бот: {'да' if u.is_bot else 'нет'}\n│ Аватар: {ava}\n╰─────────────────")

    elif cmd == ".calc":
        expr = arg.replace("^","**").replace(",",".").replace("×","*").replace("÷","/")
        if not expr or not re.fullmatch(r"[0-9+\-*/(). %]+", expr):
            await edit("🧮 Формат: .calc 2+2*5"); return
        try:
            res = eval(expr, {"__builtins__": {}}, {})
            await edit(f"🧮 <code>{html.escape(arg)}</code> = <b>{res}</b>")
        except Exception:
            await edit("🧮 Не могу посчитать.")

    elif cmd == ".weather":
        city = arg or "Москва"
        try:
            t = await http_text(
                f"https://wttr.in/{urllib.parse.quote(city)}"
                f"?format=%l:+%c+%t,+ощущается+%f,+ветер+%w,+влажность+%h&lang=ru")
            await edit(f"🌤 {html.escape(t.strip())}")
        except Exception:
            await edit("🌤 Не удалось получить погоду.")

    elif cmd == ".time":
        city = arg or "Москва"
        try:
            t = await http_text(
                f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%T+(%Z)")
            await edit(f"🕒 {html.escape(t.strip())}")
        except Exception:
            await edit("🕒 Не удалось получить время.")

    elif cmd == ".password":
        try:
            n = max(6, min(64, int(arg))) if arg else 16
        except ValueError:
            n = 16
        pwd = "".join(secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*-_")
                      for _ in range(n))
        await edit(f"🔑 <code>{html.escape(pwd)}</code>")

    elif cmd == ".crypto":
        a = arg.split()
        if len(a) < 2:
            await edit("💱 Формат: .crypto 1 btc usd"); return
        try:
            first_num = a[0].replace(".", "", 1).isdigit()
            amount    = float(a[0]) if first_num else 1.0
            coin      = a[1] if first_num else a[0]
            vs        = (a[2] if len(a) > 2 else "usd").lower()
            ids = {"btc":"bitcoin","eth":"ethereum","ton":"the-open-network",
                   "usdt":"tether","sol":"solana","doge":"dogecoin",
                   "bnb":"binancecoin","xrp":"ripple","not":"notcoin"}
            coin_id = ids.get(coin.lower(), coin.lower())
            d       = await http_json(
                f"https://api.coingecko.com/api/v3/simple/price"
                f"?ids={coin_id}&vs_currencies={vs}")
            price = d[coin_id][vs]
            await edit(f"💱 <b>{amount} {coin.upper()}</b> = "
                       f"<b>{round(price*amount, 4)} {vs.upper()}</b>")
        except Exception:
            await edit("💱 Не нашёл такую пару.")

    # --- ОФОРМЛЕНИЕ ---
    elif cmd in (".kawaii",".bold",".italic",".underline",".monospace",".clone"):
        key = cmd[1:]
        on  = await toggle_set(cid, chat_id, key)
        names = {"kawaii":"Кавай","bold":"Жирный","italic":"Курсив",
                 "underline":"Подчёркнутый","monospace":"Моноширинный","clone":"Клон"}
        await edit(f"{'✅' if on else '❌'} {names[key]} {'включён' if on else 'выключен'}")

    elif cmd == ".language":
        if arg.lower() in ("off", "выкл", ""):
            await set_set(cid, chat_id, "language", "")
            await edit("🌐 Автоперевод выключен")
        else:
            await set_set(cid, chat_id, "language", arg.lower()[:5])
            await edit(f"🌐 Автоперевод: <b>{html.escape(arg.lower())}</b>")

    # --- ИГРЫ ---
    elif cmd == ".dice":
        try:
            await bot.send_dice(chat_id, emoji=DiceEmoji.DICE, business_connection_id=cid)
        except Exception:
            await message.answer_dice(emoji=DiceEmoji.DICE)

    elif cmd == ".casino":
        try:
            await bot.send_dice(chat_id, emoji=DiceEmoji.SLOT_MACHINE, business_connection_id=cid)
        except Exception:
            await message.answer_dice(emoji=DiceEmoji.SLOT_MACHINE)

    elif cmd == ".tod":
        if random.random() < 0.5:
            await edit(f"🎲 <b>ПРАВДА</b>\n\n{random.choice(TOD_TRUTH)}")
        else:
            await edit(f"🎲 <b>ДЕЙСТВИЕ</b>\n\n{random.choice(TOD_DARE)}")

    elif cmd == ".xo":
        raw_board = await get_set(cid, chat_id, "xo", "")
        board     = json.loads(raw_board) if raw_board and raw_board != "null" else None
        if not arg or board is None:
            board = [" "] * 9
            await set_set(cid, chat_id, "xo", json.dumps(board))
            await edit(render_xo(board) + "\n\nТвой ход: <code>.xo 1-9</code>")
            return
        try:
            pos = int(arg) - 1
            assert 0 <= pos <= 8 and board[pos] == " "
        except Exception:
            await edit("❌ Клетка занята. <code>.xo 1-9</code>"); return
        board[pos] = "❌"
        w = xo_winner(board)
        if not w and " " in board:
            free = [i for i, v in enumerate(board) if v == " "]
            board[random.choice(free)] = "⭕️"
            w = xo_winner(board)
        await set_set(cid, chat_id, "xo", json.dumps(board))
        res = ""
        if w:
            res = f"\n\n🏆 Победа: {w}"; await set_set(cid, chat_id, "xo", "")
        elif " " not in board:
            res = "\n\n🤝 Ничья";        await set_set(cid, chat_id, "xo", "")
        await edit(render_xo(board) + res)

    elif cmd == ".mins":
        raw_state = await get_set(cid, chat_id, "mins", "")
        if not arg or not raw_state:
            mines = random.sample(range(9), 2)
            await set_set(cid, chat_id, "mins", json.dumps({"m": mines, "o": []}))
            await edit("💣 <b>Сапёр 3×3</b>, 2 мины.\nОткрывай: <code>.mins 1-9</code>\n\n"
                       + render_mins({"m": [], "o": []}))
            return
        st = json.loads(raw_state)
        try:
            pos = int(arg) - 1
            assert 0 <= pos <= 8
        except Exception:
            await edit("❌ Номер 1-9"); return
        if pos in st["m"]:
            await set_set(cid, chat_id, "mins", "")
            await edit("💥 <b>БУМ!</b>\n\n" + render_mins({"m": st["m"], "o": list(range(9))}))
            return
        if pos not in st["o"]:
            st["o"].append(pos)
        await set_set(cid, chat_id, "mins", json.dumps(st))
        if len(st["o"]) == 7:
            await set_set(cid, chat_id, "mins", "")
            await edit("🎉 <b>Победа!</b> Все безопасные клетки открыты.")
        else:
            await edit(render_mins(st) + f"\n\nОткрыто {len(st['o'])}/7")

    # --- ГОЛОС ---
    elif cmd == ".tts":
        if not HAS_GTTS:
            await edit("⚠️ gTTS не установлен."); return
        txt = arg or (reply.text if reply and reply.text else "")
        if not txt:
            await edit("Формат: .tts текст"); return
        lang = "ru"
        if txt.lower().startswith("en "):
            lang, txt = "en", txt[3:]
        await edit("🎙 Записываю...")
        mp3, ogg = tmp("tts.mp3"), tmp("tts.ogg")
        try:
            await asyncio.to_thread(lambda: gTTS(text=txt, lang=lang).save(mp3))
            if await run_ff(["-i", mp3, "-c:a", "libopus", "-b:a", "48k", ogg]):
                await bot.send_voice(chat_id, FSInputFile(ogg), business_connection_id=cid)
            else:
                await bot.send_audio(chat_id, FSInputFile(mp3), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (mp3, ogg):
                if os.path.exists(f): os.remove(f)

    elif cmd == ".voicefx":
        src = reply
        if not src or not (src.voice or src.audio or src.video):
            await edit("Реплай на голосовое. FX: бас, хелий, робот, эхо, быстро, медленно")
            return
        fx = (arg or "бас").lower()
        filters = {
            "бас":      "asetrate=44100*0.8,aresample=44100,atempo=1.25,bass=g=15",
            "хелий":    "asetrate=44100*1.5,aresample=44100,atempo=0.667",
            "робот":    "afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512",
            "эхо":      "aecho=0.8:0.9:500:0.3",
            "быстро":   "atempo=1.5",
            "медленно": "atempo=0.7",
        }
        if fx not in filters:
            await edit("FX: бас, хелий, робот, эхо, быстро, медленно"); return
        await edit("🎛 Обрабатываю...")
        fid         = (src.voice or src.audio or src.video).file_id
        src_p, out_p = tmp("fx_in.bin"), tmp("fx_out.ogg")
        try:
            await bot.download(fid, destination=src_p)
            if await run_ff(["-i", src_p, "-af", filters[fx], "-c:a", "libopus", out_p]):
                await bot.send_voice(chat_id, FSInputFile(out_p), business_connection_id=cid)
                await bot.delete_business_messages(business_connection_id=cid,
                                                   message_ids=[message.message_id])
            else:
                await edit("⚠️ ffmpeg не найден.")
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f): os.remove(f)

    # --- МЕДИА ---
    elif cmd == ".watermark":
        if not HAS_PIL:
            await edit("⚠️ Pillow не установлен."); return
        if not reply or not reply.photo:
            await edit("Реплай на фото: .watermark текст"); return
        wm = arg or "Vox"
        await edit("🖼 Наношу...")
        src_p, out_p = tmp("wm.jpg"), tmp("wm_out.jpg")
        try:
            await bot.download(reply.photo[-1].file_id, destination=src_p)
            def draw():
                im   = Image.open(src_p).convert("RGB")
                d    = ImageDraw.Draw(im)
                size = max(20, im.width // 15)
                try:
                    font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
                except Exception:
                    font = ImageFont.load_default()
                bb = d.textbbox((0, 0), wm, font=font)
                x  = im.width  - (bb[2]-bb[0]) - 20
                y  = im.height - (bb[3]-bb[1]) - 20
                d.text((x+2, y+2), wm, font=font, fill=(0,0,0))
                d.text((x,   y),   wm, font=font, fill=(255,255,255))
                im.save(out_p, quality=92)
            await asyncio.to_thread(draw)
            await bot.send_photo(chat_id, FSInputFile(out_p), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f): os.remove(f)

    elif cmd == ".story":
        if not HAS_PIL:
            await edit("⚠️ Pillow не установлен."); return
        if not reply or not reply.photo:
            await edit("Реплай на фото."); return
        await edit("✂️ Режу на 3×3...")
        src_p = tmp("st.jpg")
        files = []
        try:
            await bot.download(reply.photo[-1].file_id, destination=src_p)
            def cut():
                im   = Image.open(src_p).convert("RGB")
                w, h = im.width // 3, im.height // 3
                for r in range(3):
                    for c in range(3):
                        part = im.crop((c*w, r*h, (c+1)*w, (r+1)*h))
                        p    = tmp(f"st_{r}{c}.jpg")
                        part.save(p, quality=92)
                        files.append(p)
            await asyncio.to_thread(cut)
            for p in files:
                await bot.send_photo(chat_id, FSInputFile(p), business_connection_id=cid)
                await asyncio.sleep(0.3)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in files + [src_p]:
                if os.path.exists(f): os.remove(f)

    elif cmd in (".circle", ".round"):
        src = reply
        if not src or not (src.video or src.animation or src.document):
            await edit("Реплай на видео или GIF."); return
        await edit("⭕️ Делаю кружок...")
        fid          = (src.video or src.animation or src.document).file_id
        src_p, out_p = tmp("c_in.mp4"), tmp("c_out.mp4")
        try:
            await bot.download(fid, destination=src_p)
            vf = "crop='min(iw,ih)':'min(iw,ih)',scale=512:512,fps=30"
            if cmd == ".circle" and arg:
                if arg.lower().startswith("ч"):   vf += ",hue=s=0"
                elif arg.lower().startswith("я"): vf += ",eq=brightness=0.15:saturation=1.6"
            ok = await run_ff(["-i", src_p, "-t", "60", "-vf", vf,
                               "-c:v", "libx264", "-preset", "fast",
                               "-c:a", "aac", "-b:a", "96k", out_p])
            if ok:
                await bot.send_video_note(chat_id, FSInputFile(out_p),
                                          business_connection_id=cid)
                await bot.delete_business_messages(business_connection_id=cid,
                                                   message_ids=[message.message_id])
            else:
                await edit("⚠️ ffmpeg не найден.")
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f): os.remove(f)

    elif cmd == ".qr":
        data = arg or (reply.text if reply and reply.text else "")
        if not data:
            await edit("Формат: .qr текст"); return
        url = ("https://api.qrserver.com/v1/create-qr-code/?size=600x600&margin=10&data="
               + urllib.parse.quote(data, safe=""))
        try:
            await bot.send_photo(chat_id, URLInputFile(url), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")

    elif cmd in (".tt", ".inst", ".yt"):
        if not HAS_YTDLP:
            await edit("⚠️ yt-dlp не установлен."); return
        link = arg or (reply.text if reply and reply.text else "")
        if not link.startswith("http"):
            await edit(f"Формат: {cmd} ссылка"); return
        await edit("⬇️ Скачиваю...")
        out_p = tmp("dl.mp4")
        try:
            def dl():
                opts = {"outtmpl": out_p, "format": "mp4/best[filesize<50M]/best",
                        "quiet": True, "noplaylist": True, "max_filesize": 50*1024*1024}
                with yt_dlp.YoutubeDL(opts) as y:
                    y.download([link])
            await asyncio.to_thread(dl)
            await bot.send_video(chat_id, FSInputFile(out_p), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            if os.path.exists(out_p): os.remove(out_p)

    elif cmd == ".music":
        if not HAS_YTDLP:
            await edit("⚠️ yt-dlp не установлен."); return
        if not arg:
            await edit("Формат: .music название"); return
        await edit(f"🎵 Ищу «{html.escape(arg)}»...")
        out_tpl = tmp("mus.%(ext)s")
        final   = None
        try:
            def dl():
                nonlocal final
                opts = {"outtmpl": out_tpl, "format": "bestaudio/best", "quiet": True,
                        "noplaylist": True, "default_search": "ytsearch1",
                        "postprocessors": [{"key": "FFmpegExtractAudio",
                                            "preferredcodec": "mp3"}]}
                with yt_dlp.YoutubeDL(opts) as y:
                    info = y.extract_info(arg, download=True)
                    if "entries" in info: info = info["entries"][0]
                    final = y.prepare_filename(info).rsplit(".", 1)[0] + ".mp3"
            await asyncio.to_thread(dl)
            await bot.send_audio(chat_id, FSInputFile(final), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            if final and os.path.exists(final): os.remove(final)

    # --- ПРОФИЛЬ ---
    elif cmd == ".copytg":
        if not reply:
            await edit("Реплай на сообщение."); return
        u = reply.from_user
        await edit("👤 Копирую профиль...")
        try:
            ch = await bot.get_chat(u.id)
            await bot.set_business_account_name(
                business_connection_id=cid,
                first_name=u.first_name or "User",
                last_name=u.last_name or "")
            if getattr(ch, "bio", None):
                await bot.set_business_account_bio(business_connection_id=cid, bio=ch.bio)
            await edit("✅ Профиль скопирован.")
        except Exception as e:
            await edit(f"⚠️ Нет прав на управление профилем.\n{e}")

    # --- AI ---
    elif cmd == ".ai":
        q = arg or ((reply.text or reply.caption) if reply else "") or ""
        if not q:
            await edit("Формат: .ai вопрос"); return
        await edit("🤖 Думаю...")
        ans = await ai_text(q, system="Отвечай полезно и кратко, на языке вопроса.")
        await edit(html.escape(ans)[:4000])

    elif cmd == ".autoai":
        on = await toggle_set(cid, chat_id, "autoai")
        await edit("🤖 Авто-AI включён" if on else "🤖 Авто-AI выключен")

    # --- МОДЕРАЦИЯ ---
    elif cmd == ".mute":
        if not reply:
            await edit("Реплай на сообщение."); return
        await execute(
            """INSERT INTO mutes (connection_id, chat_id, user_id) VALUES ($1,$2,$3)
               ON CONFLICT (connection_id, chat_id, user_id) DO NOTHING""",
            cid, chat_id, reply.from_user.id)
        await edit(f"🔇 {html.escape(reply.from_user.first_name or '')} замучен.")

    elif cmd == ".unmute":
        if not reply:
            await edit("Реплай на сообщение."); return
        await execute(
            "DELETE FROM mutes WHERE connection_id=$1 AND chat_id=$2 AND user_id=$3",
            cid, chat_id, reply.from_user.id)
        await edit(f"🔊 {html.escape(reply.from_user.first_name or '')} размучен.")

    elif cmd == ".pin":
        if not reply:
            await edit("Реплай на сообщение."); return
        try:
            await bot.pin_chat_message(chat_id, reply.message_id,
                                       business_connection_id=cid, disable_notification=True)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")

    elif cmd == ".unpin":
        try:
            if reply:
                await bot.unpin_chat_message(chat_id, message_id=reply.message_id,
                                             business_connection_id=cid)
            else:
                await bot.unpin_chat_message(chat_id, business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")

    elif cmd == ".spam":
        a = arg.split(maxsplit=2)
        try:
            count = max(1, min(100, int(a[0])))
            if len(a) >= 3 and re.fullmatch(r"\d+(\.\d+)?", a[1]):
                delay, txt = max(0.3, float(a[1])), a[2]
            else:
                delay, txt = 0.7, arg.split(maxsplit=1)[1]
        except Exception:
            await edit("Формат: .spam 10 текст"); return
        key = (cid, chat_id, "spam")
        old = bg_tasks.pop(key, None)
        if old: old.cancel()
        try:
            await bot.delete_business_messages(business_connection_id=cid,
                                               message_ids=[message.message_id])
        except Exception:
            pass

        async def spam_loop():
            for _ in range(count):
                try:
                    await bot.send_message(chat_id, html.escape(txt),
                                           business_connection_id=cid)
                except Exception:
                    return
                await asyncio.sleep(delay)
            bg_tasks.pop(key, None)

        bg_tasks[key] = asyncio.create_task(spam_loop())

    elif cmd == ".stop":
        t = bg_tasks.pop((cid, chat_id, "spam"), None)
        if t:
            t.cancel()
            await edit("⛔️ Спам остановлен")
        else:
            await edit("Нет активного спама.")

    elif cmd == ".del":
        try:
            n = max(1, min(100, int(arg))) if arg else 1
        except ValueError:
            n = 1
        rows = await fetchall(
            """SELECT message_id FROM messages
               WHERE connection_id=$1 AND chat_id=$2
                 AND from_owner=1 AND message_id<>$3
               ORDER BY message_id DESC LIMIT $4""",
            cid, chat_id, message.message_id, n)
        ids = [r["message_id"] for r in rows] + [message.message_id]
        try:
            await bot.delete_business_messages(business_connection_id=cid, message_ids=ids)
            await execute(
                "DELETE FROM messages WHERE chat_id=$1 AND message_id = ANY($2::bigint[])",
                chat_id, ids)
        except Exception as e:
            await edit(f"⚠️ {e}")

    else:
        await edit(f"❓ Неизвестная команда <code>{html.escape(cmd)}</code>. → <code>.help</code>")


# ==================== РЕНДЕР ИГР ====================
def render_xo(b):
    cells = [v if v != " " else f"{i+1}️⃣" for i, v in enumerate(b)]
    return (f"🎮 <b>Крестики-нолики</b>\n\n"
            f"{cells[0]}{cells[1]}{cells[2]}\n"
            f"{cells[3]}{cells[4]}{cells[5]}\n"
            f"{cells[6]}{cells[7]}{cells[8]}")


def xo_winner(b):
    for x, y, z in [(0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6)]:
        if b[x] != " " and b[x] == b[y] == b[z]:
            return b[x]
    return None


def render_mins(st):
    out = ""
    for i in range(9):
        if i in st["o"]:
            out += "💣" if i in st["m"] else "🟩"
        else:
            out += f"{i+1}️⃣"
        if i % 3 == 2:
            out += "\n"
    return out


# ==================== BUSINESS: ИЗМЕНЕНИЯ ====================
@dp.edited_business_message()
async def on_edited(event: types.Message):
    cid = event.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)
    if event.from_user and event.from_user.id == owner_id:
        return
    if not await sub_ok(owner_id):
        return

    row = await fetchrow("SELECT text FROM messages WHERE message_id=$1 AND chat_id=$2",
                         event.message_id, event.chat.id)
    if not row:
        return

    old_text = row["text"]
    new_text = event.text or event.caption or "(медиа без текста)"
    if old_text == new_text:
        return

    safe_old = html.escape(old_text) if old_text else "(текст отсутствовал)"
    safe_new = html.escape(new_text)
    sender   = (f"@{event.from_user.username} ({html.escape(event.from_user.first_name or '')})"
                if event.from_user.username
                else html.escape(event.from_user.first_name or ''))
    try:
        await bot.send_message(
            owner_chat_id,
            f"✏️ <b>Сообщение изменено</b>\n\n👤 {sender}\n\n"
            f"<b>Было:</b>\n<blockquote>{safe_old[:1800]}</blockquote>\n"
            f"<b>Стало:</b>\n<blockquote>{safe_new[:1800]}</blockquote>")
    except Exception as e:
        log.warning("edit notify: %s", e)

    await execute("UPDATE messages SET text=$1 WHERE message_id=$2 AND chat_id=$3",
                  new_text, event.message_id, event.chat.id)


# ==================== BUSINESS: УДАЛЕНИЯ ====================
@dp.deleted_business_messages()
async def on_deleted(event: BusinessMessagesDeleted):
    cid = event.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)
    if not await sub_ok(owner_id):
        return

    for msg_id in event.message_ids:
        row = await fetchrow(
            """SELECT text, media_type, media_file_id, user_id, username, from_owner
               FROM messages WHERE message_id=$1 AND chat_id=$2""",
            msg_id, event.chat.id)
        if not row or row["from_owner"]:
            continue

        sender    = (f"@{row['username']}" if row["username"]
                     else f"ID: <code>{row['user_id']}</code>")
        header    = f"🗑 <b>Сообщение удалено!</b>\n👤 {sender}\n"
        safe_text = html.escape(row["text"]) if row["text"] else ""
        m_type, m_file = row["media_type"], row["media_file_id"]

        try:
            if not m_type:
                if safe_text:
                    await bot.send_message(
                        owner_chat_id,
                        header + f"\n<blockquote>{safe_text[:3500]}</blockquote>")
            else:
                cap = header + (f"\n<blockquote>{safe_text[:800]}</blockquote>"
                                if safe_text else "")
                if   m_type == "photo":    await bot.send_photo(owner_chat_id, m_file, caption=cap)
                elif m_type == "video":    await bot.send_video(owner_chat_id, m_file, caption=cap)
                elif m_type == "document": await bot.send_document(owner_chat_id, m_file, caption=cap)
                elif m_type == "voice":    await bot.send_voice(owner_chat_id, m_file, caption=cap)
                elif m_type == "audio":    await bot.send_audio(owner_chat_id, m_file, caption=cap)
                elif m_type == "video_note":
                    await bot.send_message(owner_chat_id, header + "Кружок:")
                    await bot.send_video_note(owner_chat_id, m_file)
                elif m_type == "sticker":
                    await bot.send_message(owner_chat_id, header + "Стикер:")
                    await bot.send_sticker(owner_chat_id, m_file)
        except Exception as e:
            log.warning("delete notify: %s", e)

        await execute("DELETE FROM messages WHERE message_id=$1 AND chat_id=$2",
                      msg_id, event.chat.id)


# ==================== ФОНОВЫЕ ЗАДАЧИ ====================
async def daily_sub_decrement():
    while True:
        try:
            today = time.strftime("%Y-%m-%d", time.gmtime())
            last  = await get_set("_sys", 0, "last_decrement", "")
            if last != today:
                if last:
                    await execute(
                        "UPDATE users SET sub_days = sub_days - 1 WHERE sub_days > 0")
                    rows = await fetchall("SELECT user_id FROM users WHERE sub_days = 1")
                    for r in rows:
                        try:
                            await bot.send_message(
                                r["user_id"],
                                "⏳ Подписка Vox заканчивается завтра. Продлить: /buy")
                        except Exception:
                            pass
                        await asyncio.sleep(0.05)
                await set_set("_sys", 0, "last_decrement", today)
        except Exception as e:
            log.warning("decrement: %s", e)
        await asyncio.sleep(3600)


async def cleanup_old_messages():
    while True:
        try:
            await execute("DELETE FROM messages WHERE date < $1",
                          int(time.time()) - 30 * 86400)
        except Exception as e:
            log.warning("cleanup: %s", e)
        await asyncio.sleep(6 * 3600)


# ==================== ВЕБ-СЕРВЕР ДЛЯ UPTIMEROBOT ====================
async def health(request):
    return web.Response(text="Vox is alive 🟢")


async def start_web():
    app = web.Application()
    app.router.add_get("/",       health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    log.info("Web server on port %s", PORT)


# ==================== ЗАПУСК ====================
async def main():
    if not BOT_TOKEN:
        raise RuntimeError("Нет BOT_TOKEN")
    if not DATABASE_URL:
        raise RuntimeError("Нет DATABASE_URL")

    await db_init()
    await set_commands()

    asyncio.create_task(daily_sub_decrement())
    asyncio.create_task(cleanup_old_messages())

    await start_web()
    await bot.delete_webhook(drop_pending_updates=True)
    log.info("Vox запущен на Render. Анти-удаление, Stars, AI активны.")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())

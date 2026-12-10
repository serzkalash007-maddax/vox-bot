# ============================================================
#   VOX BOT — Render + Supabase + UptimeRobot
#   aiogram 3, PostgreSQL asyncpg, DeepSeek AI
#   Trial 24h + быстрый доступ + профиль + админ-статистика
#   + игры на двоих по очереди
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
    from aiogram.types import CopyTextButton
except Exception:
    CopyTextButton = None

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
BOT_USERNAME     = os.getenv("BOT_USERNAME", "VoxHelper_bot").replace("@", "").strip()
ADMIN_USERNAME   = os.getenv("ADMIN_USERNAME", "@fluckwh_666")
REQUIRE_SUB      = True

TRIAL_DAYS = 1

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

if not BOT_TOKEN:
    raise RuntimeError("Нет BOT_TOKEN в Render Environment")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vox")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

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
    date      BIGINT,
    refunded  INTEGER DEFAULT 0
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
        raise RuntimeError("Нет DATABASE_URL в Render Environment")

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    pool = await asyncpg.create_pool(
        DATABASE_URL,
        min_size=1,
        max_size=5,
        command_timeout=30,
        statement_cache_size=0,
        ssl=ssl_ctx,
    )

    async with pool.acquire() as c:
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            await c.execute(stmt)

        migrations = [
            "ALTER TABLE payments ADD COLUMN IF NOT EXISTS refunded INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS banned INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS joined BIGINT DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS first_name TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT",
        ]
        for m in migrations:
            try:
                await c.execute(m)
            except Exception as e:
                log.warning("migration skipped: %s", e)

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
                user.username,
                user.first_name,
                uid,
            )
        return False

    await execute(
        """INSERT INTO users (user_id, username, first_name, sub_days, referrer_id, joined, banned)
           VALUES ($1,$2,$3,$4,$5,$6,0)
           ON CONFLICT (user_id) DO NOTHING""",
        uid,
        user.username if user else None,
        user.first_name if user else None,
        TRIAL_DAYS,
        referrer_id,
        int(time.time()),
    )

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
        bc.id,
        bc.user.id,
        bc.user_chat_id,
        1 if getattr(bc, "is_enabled", True) else 0,
    )


async def owner_of(connection_id: str):
    row = await fetchrow(
        "SELECT owner_id, owner_chat_id FROM connections WHERE connection_id = $1",
        connection_id,
    )
    if row:
        return row["owner_id"], row["owner_chat_id"]
    return ADMIN_ID, ADMIN_ID


async def sub_ok(owner_id: int) -> bool:
    if not REQUIRE_SUB or owner_id == ADMIN_ID:
        return True
    row = await get_user(owner_id)
    return bool(row and row["sub_days"] > 0 and row["banned"] == 0)


async def get_set(cid, chat_id, key, default=""):
    row = await fetchrow(
        "SELECT value FROM settings WHERE connection_id=$1 AND chat_id=$2 AND key=$3",
        cid,
        chat_id,
        key,
    )
    return row["value"] if row else default


async def set_set(cid, chat_id, key, value):
    await execute(
        """INSERT INTO settings (connection_id, chat_id, key, value) VALUES ($1,$2,$3,$4)
           ON CONFLICT (connection_id, chat_id, key) DO UPDATE SET value=EXCLUDED.value""",
        cid,
        chat_id,
        key,
        str(value),
    )


async def del_set(cid, chat_id, key):
    await execute(
        "DELETE FROM settings WHERE connection_id=$1 AND chat_id=$2 AND key=$3",
        cid,
        chat_id,
        key,
    )


async def toggle_set(cid, chat_id, key) -> bool:
    new = "0" if await get_set(cid, chat_id, key, "0") == "1" else "1"
    await set_set(cid, chat_id, key, new)
    return new == "1"


async def is_muted(cid, chat_id, uid) -> bool:
    return await fetchrow(
        "SELECT 1 FROM mutes WHERE connection_id=$1 AND chat_id=$2 AND user_id=$3",
        cid,
        chat_id,
        uid,
    ) is not None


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
    if not DEEPSEEK_API_KEY:
        return "⚠️ AI не настроен. Добавь DEEPSEEK_API_KEY в Render Environment."

    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    body = {
        "model": DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 800,
    }

    try:
        data = await http_json(url, "POST", json=body, headers=headers)
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        log.warning("DeepSeek error: %s", e)
        return "⚠️ AI сейчас недоступен."


async def translate_text(text: str, lang: str) -> str:
    return await ai_text(
        text,
        system=(
            f"Переведи текст пользователя на язык с кодом '{lang}'. "
            f"Верни ТОЛЬКО перевод, без кавычек и пояснений."
        ),
    )


async def run_ff(args) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.communicate()
        return proc.returncode == 0
    except FileNotFoundError:
        return False


def tmp(name):
    return os.path.join(TMP_DIR, f"{int(time.time()*1000)}_{random.randint(100,999)}_{name}")


# ==================== КЛАВИАТУРЫ ====================
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить Vox"),
        BotCommand(command="menu",  description="Главное меню"),
        BotCommand(command="profile", description="Мой профиль"),
        BotCommand(command="help",  description="Команды"),
        BotCommand(command="ref",   description="Реферальная ссылка"),
        BotCommand(command="buy",   description="Купить подписку"),
        BotCommand(command="admin", description="Админ-панель"),
    ])


def copy_username_button():
    if CopyTextButton:
        return InlineKeyboardButton(
            text=f"📋 Скопировать @{BOT_USERNAME}",
            copy_text=CopyTextButton(text=f"@{BOT_USERNAME}")
        )
    return InlineKeyboardButton(
        text=f"📋 @{BOT_USERNAME}",
        callback_data="copy_fallback"
    )


def kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚡ Подключить Vox к профилю", callback_data="m_connect")],
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="m_profile"),
         InlineKeyboardButton(text="💎 Подписка", callback_data="m_sub")],
        [InlineKeyboardButton(text="📜 Команды", callback_data="m_cmds"),
         InlineKeyboardButton(text="📖 Что умеет Vox", callback_data="m_info")],
        [InlineKeyboardButton(text="🎮 Игры", callback_data="m_games"),
         InlineKeyboardButton(text="🤖 AI", callback_data="m_ai")],
        [InlineKeyboardButton(text="🤝 Рефералка", callback_data="m_ref"),
         InlineKeyboardButton(text="🆘 Поддержка", callback_data="m_support")],
    ])


def kb_back(to="m_root"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="‹ Назад", callback_data=to)]
    ])


def kb_profile():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💎 Купить / продлить", callback_data="buy_open")],
        [InlineKeyboardButton(text="🤝 Моя реферальная ссылка", callback_data="m_ref")],
        [InlineKeyboardButton(text="✅ Проверить подключение", callback_data="conn_check")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])


def kb_connect():
    return InlineKeyboardMarkup(inline_keyboard=[
        [copy_username_button()],
        [InlineKeyboardButton(text="⚡ Быстрый доступ (открыть настройки)", url="tg://settings")],
        [InlineKeyboardButton(text="✅ Проверить подключение", callback_data="conn_check")],
        [InlineKeyboardButton(text="💎 Купить подписку", callback_data="buy_open")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])


def kb_cmds():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="ℹ️ Инфо", callback_data="c_info"),
         InlineKeyboardButton(text="🎨 Стиль", callback_data="c_style")],
        [InlineKeyboardButton(text="🎮 Игры", callback_data="c_games"),
         InlineKeyboardButton(text="🎙 Голос", callback_data="c_voice")],
        [InlineKeyboardButton(text="🖼 Медиа", callback_data="c_media"),
         InlineKeyboardButton(text="👤 Профиль", callback_data="c_profile")],
        [InlineKeyboardButton(text="🤖 AI", callback_data="c_ai"),
         InlineKeyboardButton(text="🛡 Модерация", callback_data="c_mod")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])


def kb_plans():
    rows = []
    for k, (title, days, price) in PLANS.items():
        rows.append([InlineKeyboardButton(text=f"{title} — {price} ⭐", callback_data=f"buy_{k}")])
    rows.append([InlineKeyboardButton(text="‹ Назад", callback_data="m_sub")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


CMD_PAGES = {
"info": """<b>ℹ️ Информация</b>

<code>.help</code> — список команд
<code>.ping</code> — проверка связи
<code>.online</code> — вечный онлайн
<code>.info</code> — инфо о пользователе
<code>.who</code> — WHOIS пользователя
<code>.calc 2+2</code> — калькулятор
<code>.weather Москва</code> — погода
<code>.time Москва</code> — время
<code>.password 16</code> — пароль
<code>.crypto 1 btc usd</code> — крипта""",

"style": """<b>🎨 Оформление</b>

<code>.kawaii</code> — кавай-режим
<code>.bold</code> — жирный текст
<code>.italic</code> — курсив
<code>.underline</code> — подчёркивание
<code>.monospace</code> — моноширинный
<code>.clone</code> — повтор сообщений
<code>.language en</code> — автоперевод
<code>.language off</code> — выключить""",

"games": """<b>🎮 Игры (на двоих, по очереди)</b>

<code>.xo</code> — крестики-нолики: ты ❌, собеседник ⭕️
<code>.mins</code> — сапёр по очереди, кто попал на мину — проиграл
<code>.dice</code> — кубик
<code>.casino</code> — слот-машина
<code>.tod</code> — правда или действие""",

"voice": """<b>🎙 Голос</b>

<code>.tts текст</code> — текст в голосовое
<code>.voicefx бас</code> — эффект на голосовое

На Render Free ffmpeg может быть недоступен. Тогда эти команды покажут ошибку.""",

"media": """<b>🖼 Медиа</b>

<code>.watermark текст</code> — водяной знак
<code>.story</code> — сетка 3×3
<code>.circle</code> — кружок
<code>.round</code> — быстрый кружок
<code>.qr текст</code> — QR-код
<code>.tt ссылка</code> — скачать TikTok
<code>.inst ссылка</code> — скачать Instagram
<code>.yt ссылка</code> — скачать YouTube
<code>.music запрос</code> — музыка""",

"profile": """<b>👤 Профиль</b>

<code>.copytg</code> — скопировать профиль по реплаю
<code>.who</code> — WHOIS пользователя""",

"ai": """<b>🤖 AI</b>

<code>.ai вопрос</code> — спросить DeepSeek
<code>.autoai</code> — автоответы AI в этом чате""",

"mod": """<b>🛡 Модерация</b>

<code>.mute</code> / <code>.unmute</code> — мут по реплаю
<code>.pin</code> / <code>.unpin</code> — закреп
<code>.spam 10 текст</code> — спам
<code>.stop</code> — остановить спам
<code>.del 5</code> — удалить свои сообщения""",
}


# ==================== ТЕКСТЫ ПРОФИЛЯ / АДМИНКИ ====================
async def user_profile_text(uid: int, user: types.User = None):
    row = await get_user(uid)
    if not row and user:
        await add_user(user)
        row = await get_user(uid)

    days = row["sub_days"] if row else 0
    joined = row["joined"] if row else int(time.time())
    ref_count = (await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id=$1", uid))["c"]
    conn = await fetchrow("SELECT enabled FROM connections WHERE owner_id=$1 ORDER BY enabled DESC LIMIT 1", uid)

    connected = "✅ подключён" if conn and conn["enabled"] == 1 else "❌ не подключён"
    sub_status = "✅ активна" if days > 0 or uid == ADMIN_ID else "❌ закончилась"

    if uid == ADMIN_ID:
        days_text = "админ-доступ"
    elif days >= 36500:
        days_text = "навсегда"
    else:
        days_text = f"{days} дн."

    trial_note = ""
    if days == 1 and uid != ADMIN_ID:
        trial_note = "\n🎁 Сейчас у тебя пробный доступ на 24 часа."

    return (
        f"👤 <b>Профиль Vox</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"👨‍💻 Username: @{user.username if user and user.username else (row['username'] or '—')}\n"
        f"💎 Подписка: <b>{sub_status}</b>\n"
        f"⏳ Осталось: <b>{days_text}</b>{trial_note}\n"
        f"🔌 Business: <b>{connected}</b>\n"
        f"🤝 Приглашено: <b>{ref_count}</b>\n"
        f"📅 В боте с: <code>{time.strftime('%d.%m.%Y', time.gmtime(joined))}</code>\n\n"
        f"После окончания пробного периода команды в Business-чате доступны только по подписке."
    )


async def admin_stats_text():
    now = int(time.time())
    day_start = (now // 86400) * 86400

    total = (await fetchrow("SELECT COUNT(*) c FROM users"))["c"]
    today_users = (await fetchrow("SELECT COUNT(*) c FROM users WHERE joined >= $1", day_start))["c"]
    active = (await fetchrow("SELECT COUNT(*) c FROM users WHERE sub_days > 0"))["c"]
    trial = (await fetchrow("SELECT COUNT(*) c FROM users WHERE sub_days = 1"))["c"]
    conns = (await fetchrow("SELECT COUNT(*) c FROM connections WHERE enabled = 1"))["c"]
    msgs = (await fetchrow("SELECT COUNT(*) c FROM messages"))["c"]

    pay_today = (await fetchrow(
        "SELECT COUNT(*) c FROM payments WHERE date >= $1 AND COALESCE(refunded,0)=0", day_start))["c"]
    buyers_today = (await fetchrow(
        "SELECT COUNT(DISTINCT user_id) c FROM payments WHERE date >= $1 AND COALESCE(refunded,0)=0", day_start))["c"]
    stars_today = (await fetchrow(
        "SELECT COALESCE(SUM(stars),0) s FROM payments WHERE date >= $1 AND COALESCE(refunded,0)=0", day_start))["s"]
    stars_total = (await fetchrow(
        "SELECT COALESCE(SUM(stars),0) s FROM payments WHERE COALESCE(refunded,0)=0"))["s"]
    tickets_open = (await fetchrow("SELECT COUNT(*) c FROM tickets WHERE status='open'"))["c"]

    return (
        f"🛠 <b>Админ-панель Vox</b>\n\n"
        f"👥 Пользователей всего: <b>{total}</b>\n"
        f"🆕 Новых сегодня: <b>{today_users}</b>\n"
        f"💎 С активной подпиской: <b>{active}</b>\n"
        f"🎁 На пробном дне: <b>{trial}</b>\n"
        f"🔌 Активных Business-подключений: <b>{conns}</b>\n"
        f"💾 Сообщений в базе: <b>{msgs}</b>\n\n"
        f"💰 <b>Продажи сегодня</b>\n"
        f"🧾 Покупок: <b>{pay_today}</b>\n"
        f"👤 Покупателей: <b>{buyers_today}</b>\n"
        f"⭐ Звёзд сегодня: <b>{stars_today}</b>\n"
        f"⭐ Звёзд всего по базе: <b>{stars_total}</b>\n\n"
        f"🎫 Открытых тикетов: <b>{tickets_open}</b>\n\n"
        f"<i>Telegram не отдаёт live-баланс Stars боту. Здесь сумма успешных оплат по базе минус возвраты.</i>\n\n"
        f"<code>/give ID дни</code>\n"
        f"<code>/take ID дни</code>\n"
        f"<code>/refund ID charge_id</code>\n"
        f"<code>/answer ID текст</code>\n"
        f"<code>/broadcast текст</code>"
    )


def kb_admin():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="admin_refresh")],
    ])


# ==================== START / MENU ====================
@dp.message(CommandStart())
async def cmd_start(message: Message):
    existed = await get_user(message.from_user.id)

    args = (message.text or "").split()
    ref = None
    if len(args) > 1 and args[1].isdigit():
        ref = int(args[1])
        if ref == message.from_user.id:
            ref = None

    bonus = await add_user(message.from_user, referrer_id=ref)

    if not existed:
        hello_bonus = (
            f"🎁 Я выдал тебе <b>{TRIAL_DAYS} день пробного доступа</b>.\n"
            f"Проверь команды в Business-чате, потом сможешь продлить.\n\n"
        )
    else:
        hello_bonus = ""

    if bonus and ref:
        await message.answer("🎉 Ты пришёл по приглашению! Вам обоим +1 день подписки.")
        try:
            await bot.send_message(ref, "🎉 По твоей ссылке зашёл новый пользователь! +1 день.")
        except Exception:
            pass

    await message.answer(
        f"👋 <b>Добро пожаловать в Vox</b>\n\n"
        f"Vox — помощник для Telegram Business:\n"
        f"🗑 ловит удалённые сообщения\n"
        f"✏️ показывает изменения сообщений\n"
        f"🤖 отвечает через AI\n"
        f"🎮 команды, игры, стиль и медиа прямо в личных чатах\n\n"
        f"{hello_bonus}"
        f"Начни с кнопки <b>«Подключить Vox к профилю»</b>.",
        reply_markup=kb_main()
    )


@dp.message(Command("menu"))
async def cmd_menu(message: Message):
    await add_user(message.from_user)
    await message.answer("🏠 <b>Главное меню Vox</b>", reply_markup=kb_main())


@dp.message(Command("profile"))
async def cmd_profile(message: Message):
    await add_user(message.from_user)
    await message.answer(await user_profile_text(message.from_user.id, message.from_user), reply_markup=kb_profile())


@dp.message(Command("help"))
async def cmd_help_pm(message: Message):
    await message.answer("📜 <b>Команды Vox</b>\nВыбери раздел:", reply_markup=kb_cmds())


@dp.message(Command("ref"))
async def cmd_ref(message: Message):
    await add_user(message.from_user)
    link = f"https://t.me/{BOT_USERNAME}?start={message.from_user.id}"
    await message.answer(
        f"🤝 <b>Твоя реферальная ссылка</b>\n\n"
        f"<code>{link}</code>\n\n"
        f"За каждого друга: <b>+1 день тебе и другу</b>."
    )


@dp.message(Command("dice"))
async def cmd_dice_pm(message: Message):
    await message.answer_dice(emoji=DiceEmoji.DICE)


@dp.callback_query(F.data == "copy_fallback")
async def cb_copy_fallback(cb: CallbackQuery):
    await cb.answer(f"Скопируй вручную: @{BOT_USERNAME}", show_alert=True)


@dp.callback_query(F.data.startswith("c_"))
async def cb_cmds(cb: CallbackQuery):
    await cb.message.edit_text(CMD_PAGES.get(cb.data[2:], "Пусто"), reply_markup=kb_back("m_cmds"))
    await cb.answer()


@dp.callback_query(F.data.startswith("m_"))
async def cb_menu(cb: CallbackQuery):
    act = cb.data[2:]
    uid = cb.from_user.id
    await add_user(cb.from_user)

    if act == "root":
        await cb.message.edit_text("🏠 <b>Главное меню Vox</b>", reply_markup=kb_main())

    elif act == "connect":
        await cb.message.edit_text(
            f"⚡ <b>Как подключить Vox</b>\n\n"
            f"1️⃣ Нажми <b>«Скопировать @{BOT_USERNAME}»</b> ниже\n"
            f"2️⃣ Нажми <b>«Быстрый доступ»</b> — откроются Настройки Telegram\n"
            f"3️⃣ Там: <b>Изменить профиль → Автоматизация чатов</b>\n"
            f"4️⃣ Вставь юзернейм бота и включи <b>все права</b>: читать, отвечать, удалять, управлять профилем\n\n"
            f"Как только подключишь, я сам напишу сюда ✅\n\n"
            f"⚠️ Нужен Telegram Premium. Без него раздела «Автоматизация чатов» нет.\n"
            f"<i>Кнопка «Быстрый доступ» открывает Настройки. Дальше на экран автоматизации Telegram не пускает ссылкой — это один тап вручную.</i>",
            reply_markup=kb_connect()
        )

    elif act == "profile":
        await cb.message.edit_text(await user_profile_text(uid, cb.from_user), reply_markup=kb_profile())

    elif act == "info":
        await cb.message.edit_text(
            f"📖 <b>Что умеет Vox</b>\n\n"
            f"🗑 <b>Анти-удаление</b> — присылает удалённые сообщения собеседника.\n"
            f"✏️ <b>Анти-изменение</b> — показывает «было/стало».\n"
            f"🤖 <b>AI</b> — <code>.ai</code> и автоответы <code>.autoai</code>.\n"
            f"🎨 <b>Стиль</b> — жирный, курсив, перевод, кавай.\n"
            f"🎮 <b>Игры на двоих</b> — крестики-нолики и сапёр по очереди с собеседником.\n"
            f"💎 <b>Подписка</b> — оплата Telegram Stars.\n\n"
            f"Новый пользователь получает <b>24 часа пробного доступа</b>.",
            reply_markup=kb_back()
        )

    elif act == "cmds":
        await cb.message.edit_text("📜 <b>Команды Vox</b>\nВыбери раздел:", reply_markup=kb_cmds())

    elif act == "games":
        await cb.message.edit_text(CMD_PAGES["games"], reply_markup=kb_back())

    elif act == "ai":
        await cb.message.edit_text(CMD_PAGES["ai"], reply_markup=kb_back())

    elif act == "faq":
        await cb.message.edit_text(
            "<b>FAQ</b>\n\n"
            "• <i>Vox может украсть данные?</i>\n— Нет. Сообщения хранятся только для анти-удаления.\n\n"
            "• <i>Почему бот не отвечает в чатах?</i>\n— Нужен Premium и подключение в Telegram Business.\n\n"
            "• <i>Где покупать подписку?</i>\n— В меню «Подписка» или /buy.\n\n"
            "• <i>Что после пробных 24 часов?</i>\n— Business-команды и анти-удаление требуют подписку.",
            reply_markup=kb_back()
        )

    elif act == "sub":
        row = await get_user(uid)
        days = row["sub_days"] if row else 0
        if uid == ADMIN_ID:
            status = "💎 <b>Админ-доступ активен</b>"
        elif days > 0:
            status = f"💎 Подписка активна. Осталось: <b>{days} дн.</b>"
        else:
            status = "💎 Подписка <b>неактивна</b>"
        await cb.message.edit_text(
            f"{status}\n\n"
            f"🎁 Новым пользователям — <b>24 часа пробного доступа</b>.\n"
            f"После окончания нужна подписка.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛒 Купить за ⭐", callback_data="buy_open")],
                [InlineKeyboardButton(text="🤝 Пригласить друга (+1 день)", callback_data="m_ref")],
                [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
            ])
        )

    elif act == "ref":
        link = f"https://t.me/{BOT_USERNAME}?start={uid}"
        row = await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id = $1", uid)
        await cb.message.edit_text(
            f"🤝 <b>Реферальная программа</b>\n\n"
            f"Твоя ссылка:\n<code>{link}</code>\n\n"
            f"Приглашено: <b>{row['c']}</b>\n"
            f"Награда: <b>+1 день тебе и другу</b>.",
            reply_markup=kb_back()
        )

    elif act == "support":
        await cb.message.edit_text(
            "🆘 <b>Поддержка Vox</b>\n\n"
            "Опиши проблему, и я создам тикет. Ответ придёт сюда.\n\n"
            f"Срочно: {ADMIN_USERNAME}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎫 Новый тикет", callback_data="t_new")],
                [InlineKeyboardButton(text="📁 Мои тикеты", callback_data="t_my")],
                [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
            ])
        )

    await cb.answer()


@dp.callback_query(F.data == "conn_check")
async def cb_conn_check(cb: CallbackQuery):
    row = await fetchrow(
        "SELECT enabled FROM connections WHERE owner_id = $1 ORDER BY enabled DESC LIMIT 1",
        cb.from_user.id
    )
    if row and row["enabled"] == 1:
        user = await get_user(cb.from_user.id)
        days = user["sub_days"] if user else 0
        if days > 0 or cb.from_user.id == ADMIN_ID:
            txt = "✅ Vox подключён и готов. Напиши .ping в любом личном чате."
        else:
            txt = "✅ Vox подключён, но подписка закончилась. Открой «Подписка» и продли."
    else:
        txt = (f"❌ Vox пока не подключён.\n\nНастройки → Изменить профиль → "
               f"Автоматизация чатов → вставь @{BOT_USERNAME}.")
    await cb.answer(txt, show_alert=True)


# ==================== ОПЛАТА STARS ====================
@dp.message(Command("buy"))
async def cmd_buy(message: Message):
    await add_user(message.from_user)
    await message.answer("🛒 <b>Выбери тариф Vox</b>\nОплата через Telegram Stars ⭐", reply_markup=kb_plans())


@dp.callback_query(F.data == "buy_open")
async def cb_buy_open(cb: CallbackQuery):
    await cb.message.edit_text("🛒 <b>Выбери тариф Vox</b>\nОплата через Telegram Stars ⭐", reply_markup=kb_plans())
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
        start_parameter="vox-sub"
    )


@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(q.id, ok=True)


@dp.message(F.successful_payment)
async def on_paid(message: Message):
    sp = message.successful_payment
    key = sp.invoice_payload.split("plan:", 1)[-1]
    if key not in PLANS:
        return
    title, days, price = PLANS[key]
    await add_user(message.from_user)
    await execute("UPDATE users SET sub_days = sub_days + $1 WHERE user_id = $2", days, message.from_user.id)
    await execute(
        """INSERT INTO payments (charge_id, user_id, plan, stars, date, refunded)
           VALUES ($1,$2,$3,$4,$5,0) ON CONFLICT (charge_id) DO NOTHING""",
        sp.telegram_payment_charge_id, message.from_user.id, key, price, int(time.time())
    )
    row = await get_user(message.from_user.id)
    await message.answer(
        f"✅ <b>Оплата прошла!</b>\n\n"
        f"Тариф: <b>{title}</b>\nНачислено: <b>+{days} дн.</b>\n"
        f"Всего дней: <b>{row['sub_days']}</b>\n\n"
        f"Подключи Vox: Настройки → Изменить профиль → Автоматизация чатов.",
        reply_markup=kb_connect()
    )
    try:
        await bot.send_message(
            ADMIN_ID,
            f"💰 <b>Новая оплата</b>\n\n⭐ {price} Stars\nТариф: {title}\n"
            f"User: <code>{message.from_user.id}</code> @{message.from_user.username}\n"
            f"charge_id: <code>{sp.telegram_payment_charge_id}</code>"
        )
    except Exception:
        pass


# ==================== ТИКЕТЫ ====================
awaiting_ticket: set = set()


@dp.callback_query(F.data == "t_new")
async def cb_ticket_new(cb: CallbackQuery):
    awaiting_ticket.add(cb.from_user.id)
    await cb.message.edit_text(
        "✍️ Напиши описание проблемы следующим сообщением.\n\nОтмена — /menu",
        reply_markup=kb_back("m_support")
    )
    await cb.answer()


@dp.callback_query(F.data == "t_my")
async def cb_ticket_my(cb: CallbackQuery):
    rows = await fetchall(
        "SELECT * FROM tickets WHERE user_id = $1 ORDER BY ticket_id DESC LIMIT 10",
        cb.from_user.id
    )
    if not rows:
        txt = "📁 У тебя пока нет тикетов."
    else:
        txt = "📁 <b>Мои тикеты</b>\n\n" + "\n".join(
            f"#{r['ticket_id']} — {'🟢 открыт' if r['status']=='open' else '⚪️ закрыт'}\n"
            f"<i>{html.escape((r['text'] or '')[:70])}</i>" for r in rows
        )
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
        message.from_user.id, "general", text, int(time.time())
    )
    tid = row["ticket_id"]
    await message.answer(f"✅ Тикет <b>#{tid}</b> создан. Ответ придёт сюда.", reply_markup=kb_back("m_support"))
    try:
        u = message.from_user
        await bot.send_message(
            ADMIN_ID,
            f"🎫 <b>Новый тикет #{tid}</b>\n\n"
            f"От: {html.escape(u.full_name or '')} @{u.username or '—'}\nID: <code>{u.id}</code>\n\n"
            f"{html.escape(text)}\n\nОтветить: <code>/answer {tid} текст</code>"
        )
        if not message.text:
            await message.copy_to(ADMIN_ID)
    except Exception:
        pass


# ==================== АДМИНКА ====================
@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(await admin_stats_text(), reply_markup=kb_admin())


@dp.callback_query(F.data == "admin_refresh")
async def cb_admin_refresh(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("Нет доступа", show_alert=True)
        return
    await cb.message.edit_text(await admin_stats_text(), reply_markup=kb_admin())
    await cb.answer("Обновлено")


@dp.message(Command("give"))
async def cmd_give(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        _, uid, days = message.text.split()
        await add_user(uid=int(uid))
        await execute("UPDATE users SET sub_days = sub_days + $1 WHERE user_id = $2", int(days), int(uid))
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
        await execute("UPDATE users SET sub_days = GREATEST(0, sub_days - $1) WHERE user_id = $2", int(days), int(uid))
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
        await execute("UPDATE payments SET refunded=1 WHERE charge_id=$1", charge)
        await message.answer("✅ Звёзды возвращены, оплата помечена как refund.")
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
        await bot.send_message(row["user_id"], f"💬 <b>Ответ поддержки по тикету #{tid}:</b>\n\n{html.escape(text)}")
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
                "Слежу за удалением и изменением сообщений.\n"
                "Проверка: напиши <code>.ping</code> в любом личном чате.\n\n"
                "Команды: <code>.help</code>"
            )
        else:
            await bot.send_message(bc.user_chat_id, "⚠️ Vox отключён от бизнес-аккаунта.")
    except Exception as e:
        log.warning("connection notify: %s", e)


# ==================== BUSINESS: СООБЩЕНИЯ ====================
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
    text = message.text or message.caption

    m_type = m_file = None
    if message.photo:
        m_type, m_file = "photo", message.photo[-1].file_id
    elif message.video:
        m_type, m_file = "video", message.video.file_id
    elif message.video_note:
        m_type, m_file = "video_note", message.video_note.file_id
    elif message.document:
        m_type, m_file = "document", message.document.file_id
    elif message.voice:
        m_type, m_file = "voice", message.voice.file_id
    elif message.audio:
        m_type, m_file = "audio", message.audio.file_id
    elif message.sticker:
        m_type, m_file = "sticker", message.sticker.file_id

    await execute(
        """INSERT INTO messages
             (message_id, chat_id, connection_id, user_id, username,
              text, media_type, media_file_id, from_owner, date)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
           ON CONFLICT (message_id, chat_id) DO UPDATE SET
             text=EXCLUDED.text, media_type=EXCLUDED.media_type, media_file_id=EXCLUDED.media_file_id""",
        message.message_id, message.chat.id, cid, message.from_user.id, message.from_user.username,
        text, m_type, m_file, 1 if is_owner else 0, int(message.date.timestamp())
    )

    if not is_owner:
        if await is_muted(cid, message.chat.id, message.from_user.id):
            try:
                await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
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
                await bot.send_chat_action(message.chat.id, ChatAction.TYPING, business_connection_id=cid)
            except Exception:
                pass
            ans = await ai_text(text, system="Ты — владелец этого аккаунта. Отвечай коротко, по-человечески, в 1-2 предложения, на языке собеседника.")
            try:
                await message.reply(html.escape(ans)[:3000])
            except Exception:
                pass
        return

    if text and text.startswith("."):
        if not await sub_ok(owner_id):
            try:
                await message.reply("💎 Пробный период закончился. Нужна подписка.\nОткрой бота → /buy")
            except Exception:
                pass
            return
        await handle_business_command(message, cid, owner_id, owner_chat_id)
        return

    if message.text:
        await apply_style(message, cid)


async def apply_style(message: types.Message, cid: str):
    chat_id = message.chat.id
    out = message.text
    changed = False
    lang = await get_set(cid, chat_id, "language", "")
    if lang:
        out = await translate_text(out, lang)
        changed = True
    esc = html.escape(out)
    if await get_set(cid, chat_id, "kawaii", "0") == "1":
        esc = f"{esc} {random.choice(KAOMOJI)}"; changed = True
    if await get_set(cid, chat_id, "monospace", "0") == "1":
        esc = f"<code>{esc}</code>"; changed = True
    if await get_set(cid, chat_id, "bold", "0") == "1":
        esc = f"<b>{esc}</b>"; changed = True
    if await get_set(cid, chat_id, "italic", "0") == "1":
        esc = f"<i>{esc}</i>"; changed = True
    if await get_set(cid, chat_id, "underline", "0") == "1":
        esc = f"<u>{esc}</u>"; changed = True
    if changed:
        try:
            await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id, message_id=message.message_id, text=esc)
        except Exception:
            pass


# ==================== ИГРЫ НА ДВОИХ ====================
def xo_winner(board):
    lines = [(0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6)]
    for a, b, c in lines:
        if board[a] != " " and board[a] == board[b] == board[c]:
            return board[a]
    return None


def xo_text(board, status):
    cells = [v if v != " " else "▫️" for v in board]
    return (
        f"🎮 <b>Крестики-нолики</b>\n"
        f"Ты ❌ · собеседник ⭕️\n\n"
        f"{cells[0]} {cells[1]} {cells[2]}\n"
        f"{cells[3]} {cells[4]} {cells[5]}\n"
        f"{cells[6]} {cells[7]} {cells[8]}\n\n"
        f"<b>{status}</b>"
    )


def xo_keyboard(game_id, board, finished=False):
    rows = []
    for r in range(3):
        row = []
        for c in range(3):
            i = r * 3 + c
            label = board[i] if board[i] != " " else "▫️"
            cb = "noop" if finished or board[i] != " " else f"xo:{game_id}:{i}"
            row.append(InlineKeyboardButton(text=label, callback_data=cb))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🔄 Новая игра", callback_data=f"xo_new:{game_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def mines_text(opened, mines, status):
    out = "💣 <b>Сапёр на двоих</b>\nХодите по очереди. Кто попал на мину — проиграл.\n\n"
    for i in range(9):
        if i in opened:
            out += "💥 " if i in mines else "🟩 "
        else:
            out += "▫️ "
        if i % 3 == 2:
            out += "\n"
    out += f"\n<b>{status}</b>"
    return out


def mines_keyboard(game_id, opened, mines, finished=False):
    rows = []
    for r in range(3):
        row = []
        for c in range(3):
            i = r * 3 + c
            if i in opened:
                label = "💥" if i in mines else "🟩"
                cb = "noop"
            else:
                label = "▫️"
                cb = "noop" if finished else f"ms:{game_id}:{i}"
            row.append(InlineKeyboardButton(text=label, callback_data=cb))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🔄 Новая игра", callback_data=f"ms_new:{game_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def save_game(kind, game_id, data):
    await set_set("_games", 0, f"{kind}:{game_id}", json.dumps(data))


async def load_game(kind, game_id):
    raw = await get_set("_games", 0, f"{kind}:{game_id}", "")
    return json.loads(raw) if raw else None


def whose_turn_text(data, me_label):
    # X — владелец, O — собеседник
    if data["turn"] == "X":
        return "Ход владельца ❌"
    return "Ход собеседника ⭕️"


@dp.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery):
    await cb.answer()


@dp.callback_query(F.data.startswith("xo:"))
async def cb_xo_move(cb: CallbackQuery):
    _, game_id, pos_s = cb.data.split(":")
    data = await load_game("xo", game_id)
    if not data:
        await cb.answer("Игра устарела, начните новую", show_alert=True)
        return

    turn = data["turn"]
    owner_id = data["owner_id"]
    uid = cb.from_user.id

    # X ходит владелец, O ходит любой НЕ владелец
    if turn == "X" and uid != owner_id:
        await cb.answer("Сейчас ход владельца ❌", show_alert=True)
        return
    if turn == "O" and uid == owner_id:
        await cb.answer("Сейчас ход собеседника ⭕️", show_alert=True)
        return

    board = data["board"]
    pos = int(pos_s)
    if board[pos] != " ":
        await cb.answer("Клетка занята")
        return

    board[pos] = "❌" if turn == "X" else "⭕️"
    winner = xo_winner(board)
    finished = False

    if winner:
        status = ("🏆 Победил владелец ❌" if winner == "❌" else "🏆 Победил собеседник ⭕️")
        finished = True
    elif " " not in board:
        status = "🤝 Ничья"
        finished = True
    else:
        data["turn"] = "O" if turn == "X" else "X"
        status = whose_turn_text(data, None)

    data["board"] = board
    await save_game("xo", game_id, data)

    try:
        await bot.edit_message_text(
            business_connection_id=data["cid"], chat_id=data["chat_id"],
            message_id=data["message_id"], text=xo_text(board, status),
            reply_markup=xo_keyboard(game_id, board, finished)
        )
    except Exception:
        pass
    await cb.answer()


@dp.callback_query(F.data.startswith("xo_new:"))
async def cb_xo_new(cb: CallbackQuery):
    _, old_id = cb.data.split(":")
    old = await load_game("xo", old_id)
    if not old:
        await cb.answer("Игра устарела", show_alert=True)
        return
    game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
    board = [" "] * 9
    data = {"cid": old["cid"], "chat_id": old["chat_id"], "message_id": old["message_id"],
            "owner_id": old["owner_id"], "board": board, "turn": "X"}
    await save_game("xo", game_id, data)
    try:
        await bot.edit_message_text(
            business_connection_id=data["cid"], chat_id=data["chat_id"],
            message_id=data["message_id"], text=xo_text(board, "Ход владельца ❌"),
            reply_markup=xo_keyboard(game_id, board)
        )
    except Exception:
        pass
    await cb.answer("Новая игра")


@dp.callback_query(F.data.startswith("ms:"))
async def cb_mines_move(cb: CallbackQuery):
    _, game_id, pos_s = cb.data.split(":")
    data = await load_game("ms", game_id)
    if not data:
        await cb.answer("Игра устарела, начните новую", show_alert=True)
        return

    turn = data["turn"]
    owner_id = data["owner_id"]
    uid = cb.from_user.id

    if turn == "X" and uid != owner_id:
        await cb.answer("Сейчас ход владельца", show_alert=True)
        return
    if turn == "O" and uid == owner_id:
        await cb.answer("Сейчас ход собеседника", show_alert=True)
        return

    pos = int(pos_s)
    mines = data["mines"]
    opened = data["opened"]
    if pos in opened:
        await cb.answer("Уже открыто")
        return

    opened.append(pos)
    finished = False
    if pos in mines:
        opened = list(range(9))
        loser = "владелец" if turn == "X" else "собеседник"
        winner = "собеседник ⭕️" if turn == "X" else "владелец ❌"
        status = f"💥 {loser} попал на мину! Победил {winner}"
        finished = True
    elif len([x for x in opened if x not in mines]) >= 7:
        opened = list(range(9))
        status = "🎉 Все безопасные клетки открыты! Ничья, обе мины уцелели."
        finished = True
    else:
        data["turn"] = "O" if turn == "X" else "X"
        nxt = "владельца" if data["turn"] == "X" else "собеседника"
        status = f"Ход {nxt}"

    data["opened"] = opened
    await save_game("ms", game_id, data)
    try:
        await bot.edit_message_text(
            business_connection_id=data["cid"], chat_id=data["chat_id"],
            message_id=data["message_id"], text=mines_text(opened, mines, status),
            reply_markup=mines_keyboard(game_id, opened, mines, finished)
        )
    except Exception:
        pass
    await cb.answer()


@dp.callback_query(F.data.startswith("ms_new:"))
async def cb_mines_new(cb: CallbackQuery):
    _, old_id = cb.data.split(":")
    old = await load_game("ms", old_id)
    if not old:
        await cb.answer("Игра устарела", show_alert=True)
        return
    game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
    mines = random.sample(range(9), 2)
    data = {"cid": old["cid"], "chat_id": old["chat_id"], "message_id": old["message_id"],
            "owner_id": old["owner_id"], "mines": mines, "opened": [], "turn": "X"}
    await save_game("ms", game_id, data)
    try:
        await bot.edit_message_text(
            business_connection_id=data["cid"], chat_id=data["chat_id"],
            message_id=data["message_id"], text=mines_text([], mines, "Ход владельца"),
            reply_markup=mines_keyboard(game_id, [], mines)
        )
    except Exception:
        pass
    await cb.answer("Новая игра")


# ==================== BUSINESS: КОМАНДЫ ====================
HELP_BUSINESS = (
    "📜 <b>Команды Vox</b>\n\n"
    "<b>Инфо:</b> .help .ping .online .info .who .calc .weather .time .password .crypto\n"
    "<b>Веселье:</b> .fuck .love .gay .secret .type .podkat .troll\n"
    "<b>Стиль:</b> .kawaii .bold .italic .underline .monospace .clone .language\n"
    "<b>Игры (на двоих):</b> .xo .mins .dice .casino .tod\n"
    "<b>Голос:</b> .tts .voicefx\n"
    "<b>Медиа:</b> .watermark .story .circle .round .qr .tt .inst .yt .music\n"
    "<b>AI:</b> .ai .autoai\n"
    "<b>Модерация:</b> .mute .unmute .pin .unpin .spam .stop .del"
)


async def handle_business_command(message: types.Message, cid, owner_id, owner_chat_id):
    raw = message.text
    parts = raw.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    chat_id = message.chat.id
    reply = message.reply_to_message

    async def edit(txt, reply_markup=None):
        try:
            await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id,
                                        message_id=message.message_id, text=txt, reply_markup=reply_markup)
        except Exception:
            pass

    if cmd == ".help":
        await edit(HELP_BUSINESS)

    elif cmd == ".ping":
        t0 = time.monotonic()
        await edit("🏓 pong")
        await edit(f"🏓 pong — {int((time.monotonic()-t0)*1000)} мс")

    elif cmd == ".online":
        on = await toggle_set(cid, chat_id, "online")
        key = (cid, chat_id, "online")
        old = bg_tasks.pop(key, None)
        if old:
            old.cancel()
        if on:
            async def keep_online():
                while True:
                    try:
                        await bot.send_chat_action(chat_id, ChatAction.TYPING, business_connection_id=cid)
                    except Exception:
                        return
                    await asyncio.sleep(4)
            bg_tasks[key] = asyncio.create_task(keep_online())
            await edit("🟢 Вечный онлайн включён")
        else:
            await edit("⚪️ Вечный онлайн выключен")

    elif cmd == ".fuck":
        for f in ["⬛","⬛⬛","⬛⬛⬛","⬛⬛⬛⬛","⬛⬛⬛⬛⬛","⬛⬛⬛⬛","⬛⬛⬛","⬛⬛","⬛"]:
            await edit(f); await asyncio.sleep(0.25)
        await edit("<b>ПОШЁЛ НАХУЙ</b>")

    elif cmd == ".love":
        for f in ["❤️","❤️🧡","❤️🧡💛","❤️🧡💛💚","❤️🧡💛💚💙","❤️🧡💛💚💙💜","💜💙💚💛🧡❤️","💖","💘","💝"]:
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
            f"@{u.username or '—'}\nID: <code>{u.id}</code>\n"
            f"Премиум: {'да' if u.is_premium else 'нет'}\nЯзык: {u.language_code or '—'}"
        )

    elif cmd == ".who":
        u = reply.from_user if reply else message.from_user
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
            f"│ Бот: {'да' if u.is_bot else 'нет'}\n│ Аватар: {ava}\n╰─────────────────"
        )

    elif cmd == ".calc":
        expr = arg.replace("^", "**").replace(",", ".").replace("×", "*").replace("÷", "/")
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
            t = await http_text(f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%c+%t,+ощущается+%f,+ветер+%w,+влажность+%h&lang=ru")
            await edit(f"🌤 {html.escape(t.strip())}")
        except Exception:
            await edit("🌤 Не удалось получить погоду.")

    elif cmd == ".time":
        city = arg or "Москва"
        try:
            t = await http_text(f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%T+(%Z)")
            await edit(f"🕒 {html.escape(t.strip())}")
        except Exception:
            await edit("🕒 Не удалось получить время.")

    elif cmd == ".password":
        try:
            n = max(6, min(64, int(arg))) if arg else 16
        except ValueError:
            n = 16
        pwd = "".join(secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*-_") for _ in range(n))
        await edit(f"🔑 <code>{html.escape(pwd)}</code>")

    elif cmd == ".crypto":
        a = arg.split()
        if len(a) < 2:
            await edit("💱 Формат: .crypto 1 btc usd"); return
        try:
            first_num = a[0].replace(".", "", 1).isdigit()
            amount = float(a[0]) if first_num else 1.0
            coin = a[1] if first_num else a[0]
            vs = (a[2] if len(a) > 2 else "usd").lower()
            ids = {"btc":"bitcoin","eth":"ethereum","ton":"the-open-network","usdt":"tether",
                   "sol":"solana","doge":"dogecoin","bnb":"binancecoin","xrp":"ripple","not":"notcoin"}
            coin_id = ids.get(coin.lower(), coin.lower())
            d = await http_json(f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies={vs}")
            price = d[coin_id][vs]
            await edit(f"💱 <b>{amount} {coin.upper()}</b> = <b>{round(price*amount, 4)} {vs.upper()}</b>")
        except Exception:
            await edit("💱 Не нашёл такую пару.")

    elif cmd in (".kawaii", ".bold", ".italic", ".underline", ".monospace", ".clone"):
        key = cmd[1:]
        on = await toggle_set(cid, chat_id, key)
        names = {"kawaii":"Кавай","bold":"Жирный","italic":"Курсив","underline":"Подчёркнутый","monospace":"Моноширинный","clone":"Клон"}
        await edit(f"{'✅' if on else '❌'} {names[key]} {'включён' if on else 'выключен'}")

    elif cmd == ".language":
        if arg.lower() in ("off", "выкл", ""):
            await set_set(cid, chat_id, "language", "")
            await edit("🌐 Автоперевод выключен")
        else:
            await set_set(cid, chat_id, "language", arg.lower()[:5])
            await edit(f"🌐 Автоперевод: <b>{html.escape(arg.lower())}</b>")

    elif cmd == ".xo":
        game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
        board = [" "] * 9
        data = {"cid": cid, "chat_id": chat_id, "message_id": message.message_id,
                "owner_id": owner_id, "board": board, "turn": "X"}
        await save_game("xo", game_id, data)
        await edit(xo_text(board, "Ход владельца ❌"), reply_markup=xo_keyboard(game_id, board))

    elif cmd == ".mins":
        game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
        mines = random.sample(range(9), 2)
        data = {"cid": cid, "chat_id": chat_id, "message_id": message.message_id,
                "owner_id": owner_id, "mines": mines, "opened": [], "turn": "X"}
        await save_game("ms", game_id, data)
        await edit(mines_text([], mines, "Ход владельца"), reply_markup=mines_keyboard(game_id, [], mines))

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
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (mp3, ogg):
                if os.path.exists(f):
                    os.remove(f)

    elif cmd == ".voicefx":
        src = reply
        if not src or not (src.voice or src.audio or src.video):
            await edit("Реплай на голосовое. FX: бас, хелий, робот, эхо, быстро, медленно"); return
        fx = (arg or "бас").lower()
        filters = {
            "бас":"asetrate=44100*0.8,aresample=44100,atempo=1.25,bass=g=15",
            "хелий":"asetrate=44100*1.5,aresample=44100,atempo=0.667",
            "робот":"afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512",
            "эхо":"aecho=0.8:0.9:500:0.3", "быстро":"atempo=1.5", "медленно":"atempo=0.7",
        }
        if fx not in filters:
            await edit("FX: бас, хелий, робот, эхо, быстро, медленно"); return
        await edit("🎛 Обрабатываю...")
        fid = (src.voice or src.audio or src.video).file_id
        src_p, out_p = tmp("fx_in.bin"), tmp("fx_out.ogg")
        try:
            await bot.download(fid, destination=src_p)
            if await run_ff(["-i", src_p, "-af", filters[fx], "-c:a", "libopus", out_p]):
                await bot.send_voice(chat_id, FSInputFile(out_p), business_connection_id=cid)
                await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
            else:
                await edit("⚠️ ffmpeg не найден.")
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f):
                    os.remove(f)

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
                im = Image.open(src_p).convert("RGB")
                d = ImageDraw.Draw(im)
                size = max(20, im.width // 15)
                try:
                    font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
                except Exception:
                    font = ImageFont.load_default()
                bb = d.textbbox((0, 0), wm, font=font)
                x = im.width - (bb[2]-bb[0]) - 20
                y = im.height - (bb[3]-bb[1]) - 20
                d.text((x+2, y+2), wm, font=font, fill=(0,0,0))
                d.text((x, y), wm, font=font, fill=(255,255,255))
                im.save(out_p, quality=92)
            await asyncio.to_thread(draw)
            await bot.send_photo(chat_id, FSInputFile(out_p), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f):
                    os.remove(f)

        elif cmd == ".story":
        if not HAS_PIL:
            await edit("⚠️ Pillow не установлен.")
            return
        if not reply or not reply.photo:
            await edit("Реплай на фото.")
            return
        await edit("✂️ Режу на 3×3...")
        src_p = tmp("st.jpg")
        files = []
        try:
            await bot.download(reply.photo[-1].file_id, destination=src_p)

            def cut():
                im = Image.open(src_p).convert("RGB")
                w, h = im.width // 3, im.height // 3
                for r in range(3):
                    for c in range(3):
                        part = im.crop((c*w, r*h, (c+1)*w, (r+1)*h))
                        p = tmp(f"st_{r}{c}.jpg")
                        part.save(p, quality=92)
                        files.append(p)

            await asyncio.to_thread(cut)

            for p in files:
                await bot.send_photo(chat_id, FSInputFile(p), business_connection_id=cid)
                await asyncio.sleep(0.3)

            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in files + [src_p]:
                if os.path.exists(f):
                    os.remove(f)

    elif cmd in (".circle", ".round"):
        src = reply
        if not src or not (src.video or src.animation or src.document):
            await edit("Реплай на видео или GIF.")
            return

        await edit("⭕️ Делаю кружок...")

        fid = (src.video or src.animation or src.document).file_id
        src_p, out_p = tmp("circle_in.mp4"), tmp("circle_out.mp4")

        try:
            await bot.download(fid, destination=src_p)

            vf = "crop='min(iw,ih)':'min(iw,ih)',scale=512:512,fps=30"

            if cmd == ".circle" and arg:
                if arg.lower().startswith("ч"):
                    vf += ",hue=s=0"
                elif arg.lower().startswith("я"):
                    vf += ",eq=brightness=0.15:saturation=1.6"

            ok = await run_ff([
                "-i", src_p,
                "-t", "60",
                "-vf", vf,
                "-c:v", "libx264",
                "-preset", "fast",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "96k",
                out_p
            ])

            if ok:
                await bot.send_video_note(
                    chat_id,
                    FSInputFile(out_p),
                    business_connection_id=cid
                )
                await bot.delete_business_messages(
                    business_connection_id=cid,
                    message_ids=[message.message_id]
                )
            else:
                await edit("⚠️ ffmpeg не найден или не смог обработать видео.")
        except Exception as e:
            await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f):
                    os.remove(f)

    elif cmd == ".qr":
        data = arg or (reply.text if reply and reply.text else "")
        if not data:
            await edit("Формат: .qr текст")
            return

        url = (
            "https://api.qrserver.com/v1/create-qr-code/"
            "?size=600x600&margin=10&data="
            + urllib.parse.quote(data, safe="")
        )

        try:
            await bot.send_photo(
                chat_id,
                URLInputFile(url),
                business_connection_id=cid
            )
            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=[message.message_id]
            )
        except Exception as e:
            await edit(f"⚠️ {e}")

    elif cmd in (".tt", ".inst", ".yt"):
        if not HAS_YTDLP:
            await edit("⚠️ yt-dlp не установлен.")
            return

        link = arg or (reply.text if reply and reply.text else "")
        if not link.startswith(("http://", "https://")):
            await edit(f"Формат: {cmd} ссылка")
            return

        await edit("⬇️ Скачиваю...")
        out_p = tmp("download.mp4")

        try:
            def download_video():
                opts = {
                    "outtmpl": out_p,
                    "format": "best[ext=mp4][filesize<49M]/best[filesize<49M]/best",
                    "quiet": True,
                    "noplaylist": True,
                    "max_filesize": 49 * 1024 * 1024,
                    "merge_output_format": "mp4",
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([link])

            await asyncio.to_thread(download_video)

            if not os.path.exists(out_p):
                raise RuntimeError("Файл не был скачан.")

            await bot.send_video(
                chat_id,
                FSInputFile(out_p),
                business_connection_id=cid,
                supports_streaming=True
            )
            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=[message.message_id]
            )
        except Exception as e:
            log.warning("download error: %s", e)
            await edit("⚠️ Не удалось скачать видео. Сайт мог заблокировать сервер или файл слишком большой.")
        finally:
            if os.path.exists(out_p):
                os.remove(out_p)

    elif cmd == ".music":
        if not HAS_YTDLP:
            await edit("⚠️ yt-dlp не установлен.")
            return

        if not arg:
            await edit("Формат: .music название песни")
            return

        await edit(f"🎵 Ищу «{html.escape(arg)}»...")

        out_tpl = tmp("music.%(ext)s")
        final = None

        try:
            def download_music():
                nonlocal final

                opts = {
                    "outtmpl": out_tpl,
                    "format": "bestaudio/best",
                    "quiet": True,
                    "noplaylist": True,
                    "default_search": "ytsearch1",
                    "postprocessors": [
                        {
                            "key": "FFmpegExtractAudio",
                            "preferredcodec": "mp3",
                            "preferredquality": "192",
                        }
                    ],
                }

                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(arg, download=True)
                    if "entries" in info:
                        info = info["entries"][0]
                    final = ydl.prepare_filename(info).rsplit(".", 1)[0] + ".mp3"

            await asyncio.to_thread(download_music)

            if not final or not os.path.exists(final):
                raise RuntimeError("Аудиофайл не создан.")

            await bot.send_audio(
                chat_id,
                FSInputFile(final),
                business_connection_id=cid
            )
            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=[message.message_id]
            )
        except Exception as e:
            log.warning("music error: %s", e)
            await edit("⚠️ Не удалось найти или скачать музыку. На Render может отсутствовать ffmpeg.")
        finally:
            if final and os.path.exists(final):
                os.remove(final)

    elif cmd == ".copytg":
        if not reply or not reply.from_user:
            await edit("Реплай на сообщение пользователя.")
            return

        u = reply.from_user
        await edit("👤 Копирую профиль...")

        try:
            ch = await bot.get_chat(u.id)

            await bot.set_business_account_name(
                business_connection_id=cid,
                first_name=u.first_name or "User",
                last_name=u.last_name or ""
            )

            if getattr(ch, "bio", None):
                await bot.set_business_account_bio(
                    business_connection_id=cid,
                    bio=ch.bio
                )

            await edit("✅ Имя и описание профиля скопированы.")
        except Exception as e:
            await edit(
                "⚠️ Не удалось изменить профиль.\n"
                "Проверь, что Vox выданы права на управление профилем.\n\n"
                f"<code>{html.escape(str(e))[:500]}</code>"
            )

    elif cmd == ".ai":
        q = arg or ((reply.text or reply.caption) if reply else "") or ""
        if not q:
            await edit("Формат: .ai вопрос")
            return

        await edit("🤖 Думаю...")

        ans = await ai_text(
            q,
            system="Отвечай полезно и кратко, на языке вопроса."
        )
        await edit(html.escape(ans)[:4000])

    elif cmd == ".autoai":
        on = await toggle_set(cid, chat_id, "autoai")
        await edit(
            "🤖 Авто-AI включён. Теперь Vox будет отвечать собеседнику."
            if on else
            "🤖 Авто-AI выключен."
        )

    elif cmd == ".mute":
        if not reply or not reply.from_user:
            await edit("Реплай на сообщение пользователя.")
            return

        await execute(
            """INSERT INTO mutes (connection_id, chat_id, user_id)
               VALUES ($1,$2,$3)
               ON CONFLICT (connection_id, chat_id, user_id) DO NOTHING""",
            cid,
            chat_id,
            reply.from_user.id
        )

        await edit(
            f"🔇 {html.escape(reply.from_user.first_name or 'Пользователь')} замучен."
        )

    elif cmd == ".unmute":
        if not reply or not reply.from_user:
            await edit("Реплай на сообщение пользователя.")
            return

        await execute(
            """DELETE FROM mutes
               WHERE connection_id=$1 AND chat_id=$2 AND user_id=$3""",
            cid,
            chat_id,
            reply.from_user.id
        )

        await edit(
            f"🔊 {html.escape(reply.from_user.first_name or 'Пользователь')} размучен."
        )

    elif cmd == ".pin":
        if not reply:
            await edit("Реплай на сообщение, которое нужно закрепить.")
            return

        try:
            await bot.pin_chat_message(
                chat_id,
                reply.message_id,
                business_connection_id=cid,
                disable_notification=True
            )
            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=[message.message_id]
            )
        except Exception as e:
            await edit(f"⚠️ Не удалось закрепить сообщение: {html.escape(str(e))[:500]}")

    elif cmd == ".unpin":
        try:
            if reply:
                await bot.unpin_chat_message(
                    chat_id,
                    message_id=reply.message_id,
                    business_connection_id=cid
                )
            else:
                await bot.unpin_chat_message(
                    chat_id,
                    business_connection_id=cid
                )

            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=[message.message_id]
            )
        except Exception as e:
            await edit(f"⚠️ Не удалось открепить сообщение: {html.escape(str(e))[:500]}")

    elif cmd == ".spam":
        args = arg.split(maxsplit=2)

        try:
            count = max(1, min(50, int(args[0])))

            if len(args) >= 3 and re.fullmatch(r"\d+(\.\d+)?", args[1]):
                delay = max(0.5, float(args[1]))
                spam_text = args[2]
            else:
                delay = 0.8
                spam_text = arg.split(maxsplit=1)[1]
        except Exception:
            await edit(
                "Формат:\n"
                "<code>.spam 10 текст</code>\n"
                "или\n"
                "<code>.spam 10 1.5 текст</code>"
            )
            return

        key = (cid, chat_id, "spam")
        old = bg_tasks.pop(key, None)
        if old:
            old.cancel()

        try:
            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=[message.message_id]
            )
        except Exception:
            pass

        async def spam_loop():
            try:
                for _ in range(count):
                    await bot.send_message(
                        chat_id,
                        html.escape(spam_text),
                        business_connection_id=cid
                    )
                    await asyncio.sleep(delay)
            except asyncio.CancelledError:
                pass
            except Exception as e:
                log.warning("spam error: %s", e)
            finally:
                bg_tasks.pop(key, None)

        bg_tasks[key] = asyncio.create_task(spam_loop())

    elif cmd == ".stop":
        task = bg_tasks.pop((cid, chat_id, "spam"), None)

        if task:
            task.cancel()
            await edit("⛔️ Рассылка остановлена.")
        else:
            await edit("Активной рассылки нет.")

    elif cmd == ".del":
        try:
            count = max(1, min(100, int(arg))) if arg else 1
        except ValueError:
            count = 1

        rows = await fetchall(
            """SELECT message_id
               FROM messages
               WHERE connection_id=$1
                 AND chat_id=$2
                 AND from_owner=1
                 AND message_id<>$3
               ORDER BY message_id DESC
               LIMIT $4""",
            cid,
            chat_id,
            message.message_id,
            count
        )

        message_ids = [r["message_id"] for r in rows]
        message_ids.append(message.message_id)

        try:
            await bot.delete_business_messages(
                business_connection_id=cid,
                message_ids=message_ids
            )

            await execute(
                """DELETE FROM messages
                   WHERE chat_id=$1
                     AND message_id = ANY($2::bigint[])""",
                chat_id,
                message_ids
            )
        except Exception as e:
            await edit(f"⚠️ Не удалось удалить сообщения: {html.escape(str(e))[:500]}")

    else:
        await edit(
            f"❓ Неизвестная команда <code>{html.escape(cmd)}</code>.\n"
            f"Список команд: <code>.help</code>"
        )


# ==================== АНТИ-ИЗМЕНЕНИЕ ====================
@dp.edited_business_message()
async def on_edited(event: types.Message):
    cid = event.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)

    if event.from_user and event.from_user.id == owner_id:
        return

    if not await sub_ok(owner_id):
        return

    row = await fetchrow(
        """SELECT text
           FROM messages
           WHERE message_id=$1 AND chat_id=$2""",
        event.message_id,
        event.chat.id
    )

    if not row:
        return

    old_text = row["text"]
    new_text = event.text or event.caption or "(медиа без текста)"

    if old_text == new_text:
        return

    safe_old = html.escape(old_text) if old_text else "(текст отсутствовал)"
    safe_new = html.escape(new_text)

    if event.from_user:
        if event.from_user.username:
            sender = (
                f"@{html.escape(event.from_user.username)} "
                f"({html.escape(event.from_user.first_name or '')})"
            )
        else:
            sender = (
                f"{html.escape(event.from_user.full_name or 'Пользователь')} "
                f"(<code>{event.from_user.id}</code>)"
            )
    else:
        sender = "Неизвестный пользователь"

    try:
        await bot.send_message(
            owner_chat_id,
            f"✏️ <b>Сообщение изменено</b>\n\n"
            f"👤 {sender}\n\n"
            f"<b>Было:</b>\n"
            f"<blockquote>{safe_old[:1700]}</blockquote>\n"
            f"<b>Стало:</b>\n"
            f"<blockquote>{safe_new[:1700]}</blockquote>"
        )
    except Exception as e:
        log.warning("edit notify: %s", e)

    await execute(
        """UPDATE messages
           SET text=$1
           WHERE message_id=$2 AND chat_id=$3""",
        new_text,
        event.message_id,
        event.chat.id
    )


# ==================== АНТИ-УДАЛЕНИЕ ====================
@dp.deleted_business_messages()
async def on_deleted(event: BusinessMessagesDeleted):
    cid = event.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)

    if not await sub_ok(owner_id):
        return

    for msg_id in event.message_ids:
        row = await fetchrow(
            """SELECT text, media_type, media_file_id,
                      user_id, username, from_owner
               FROM messages
               WHERE message_id=$1 AND chat_id=$2""",
            msg_id,
            event.chat.id
        )

        if not row or row["from_owner"]:
            continue

        if row["username"]:
            sender = f"@{html.escape(row['username'])}"
        else:
            sender = f"ID: <code>{row['user_id']}</code>"

        header = (
            f"🗑 <b>Сообщение удалено</b>\n"
            f"👤 {sender}\n"
        )

        safe_text = html.escape(row["text"]) if row["text"] else ""
        media_type = row["media_type"]
        media_file_id = row["media_file_id"]

        try:
            if not media_type:
                if safe_text:
                    await bot.send_message(
                        owner_chat_id,
                        header + f"\n<blockquote>{safe_text[:3500]}</blockquote>"
                    )
                else:
                    await bot.send_message(
                        owner_chat_id,
                        header + "\n<i>Сообщение было без текста.</i>"
                    )

            else:
                caption = header
                if safe_text:
                    caption += f"\n<blockquote>{safe_text[:750]}</blockquote>"

                if media_type == "photo":
                    await bot.send_photo(
                        owner_chat_id,
                        media_file_id,
                        caption=caption
                    )

                elif media_type == "video":
                    await bot.send_video(
                        owner_chat_id,
                        media_file_id,
                        caption=caption
                    )

                elif media_type == "document":
                    await bot.send_document(
                        owner_chat_id,
                        media_file_id,
                        caption=caption
                    )

                elif media_type == "voice":
                    await bot.send_voice(
                        owner_chat_id,
                        media_file_id,
                        caption=caption
                    )

                elif media_type == "audio":
                    await bot.send_audio(
                        owner_chat_id,
                        media_file_id,
                        caption=caption
                    )

                elif media_type == "video_note":
                    await bot.send_message(
                        owner_chat_id,
                        header + "\n⭕️ Удалённый видеокружок:"
                    )
                    await bot.send_video_note(
                        owner_chat_id,
                        media_file_id
                    )

                elif media_type == "sticker":
                    await bot.send_message(
                        owner_chat_id,
                        header + "\n🖼 Удалённый стикер:"
                    )
                    await bot.send_sticker(
                        owner_chat_id,
                        media_file_id
                    )

                else:
                    await bot.send_message(
                        owner_chat_id,
                        header + "\n<i>Удалён неизвестный тип медиа.</i>"
                    )

        except Exception as e:
            log.warning("delete notify: %s", e)

        await execute(
            """DELETE FROM messages
               WHERE message_id=$1 AND chat_id=$2""",
            msg_id,
            event.chat.id
        )


# ==================== ФОНОВЫЕ ЗАДАЧИ ====================
async def daily_sub_decrement():
    while True:
        try:
            today = time.strftime("%Y-%m-%d", time.gmtime())
            last = await get_set("_sys", 0, "last_decrement", "")

            if last != today:
                if last:
                    expiring_rows = await fetchall(
                        "SELECT user_id FROM users WHERE sub_days = 1"
                    )

                    await execute(
                        """UPDATE users
                           SET sub_days = sub_days - 1
                           WHERE sub_days > 0"""
                    )

                    for row in expiring_rows:
                        try:
                            await bot.send_message(
                                row["user_id"],
                                "⏳ <b>Подписка Vox закончилась</b>\n\n"
                                "Чтобы продолжить пользоваться Business-командами "
                                "и анти-удалением, продли доступ: /buy"
                            )
                        except Exception:
                            pass

                        await asyncio.sleep(0.05)

                await set_set("_sys", 0, "last_decrement", today)

        except Exception as e:
            log.warning("subscription decrement: %s", e)

        await asyncio.sleep(3600)


async def cleanup_old_messages():
    while True:
        try:
            await execute(
                """DELETE FROM messages
                   WHERE date < $1""",
                int(time.time()) - 30 * 86400
            )
        except Exception as e:
            log.warning("messages cleanup: %s", e)

        await asyncio.sleep(6 * 3600)


async def cleanup_old_games():
    while True:
        try:
            rows = await fetchall(
                """SELECT key, value
                   FROM settings
                   WHERE connection_id='_games'"""
            )

            now = int(time.time())

            for row in rows:
                try:
                    data = json.loads(row["value"])
                    created = int(data.get("created", now))

                    if created < now - 86400:
                        await execute(
                            """DELETE FROM settings
                               WHERE connection_id='_games'
                                 AND chat_id=0
                                 AND key=$1""",
                            row["key"]
                        )
                except Exception:
                    continue

        except Exception as e:
            log.warning("games cleanup: %s", e)

        await asyncio.sleep(6 * 3600)


# ==================== WEB ДЛЯ RENDER / UPTIMEROBOT ====================
async def health(request):
    database_status = "unknown"

    try:
        row = await fetchrow("SELECT 1 AS ok")
        database_status = "ok" if row and row["ok"] == 1 else "error"
    except Exception:
        database_status = "error"

    return web.json_response({
        "status": "ok",
        "service": "Vox Bot",
        "database": database_status,
        "time": int(time.time()),
    })


async def start_web():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(
        runner,
        "0.0.0.0",
        PORT
    )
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
    asyncio.create_task(cleanup_old_games())

    await start_web()

    await bot.delete_webhook(drop_pending_updates=True)

    log.info(
        "Vox запущен на Render. Быстрое подключение, Trial, "
        "профиль, админка и игры на двоих активны."
    )

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types()
        )
    finally:
        if pool:
            await pool.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

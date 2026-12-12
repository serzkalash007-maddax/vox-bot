# ============================================================
# VOX BOT — Render + Supabase + UptimeRobot
# aiogram 3, PostgreSQL asyncpg, DeepSeek AI
# Всё включено: анти-удаление, AI, игры, утилиты, бонусы, анонимки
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
import uuid
import base64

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
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
ADMIN_ID = int(os.getenv("ADMIN_ID", "1218585792"))
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip().strip('"').strip("'")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip().strip('"').strip("'")
PORT = int(os.getenv("PORT", "10000"))
BOT_USERNAME = os.getenv("BOT_USERNAME", "VoxHelper_bot").replace("@", "").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "@fluckwh_666").strip()
BANNER_URL = os.getenv("BANNER_URL", "").strip().strip('"').strip("'")

REQUIRE_SUB = True
TRIAL_DAYS = 1
DEEPSEEK_MODEL = "deepseek-chat"
TMP_DIR = "/tmp/vox"
os.makedirs(TMP_DIR, exist_ok=True)

PLANS = {
    "1d":   ("1 день",    1,      10),
    "1w":   ("1 неделя",  7,      45),
    "1m":   ("1 месяц",   30,     119),
    "3m":   ("3 месяца",  90,     299),
    "6m":   ("6 месяцев", 180,    549),
    "life": ("Навсегда",  36500,  999),
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vox")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
pool: asyncpg.Pool = None

# ==================== БАЗА ДАННЫХ ====================
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id BIGINT PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    sub_days INTEGER DEFAULT 0,
    referrer_id BIGINT,
    joined BIGINT DEFAULT 0,
    banned INTEGER DEFAULT 0,
    stars_balance INTEGER DEFAULT 0,
    last_bonus BIGINT DEFAULT 0
);
CREATE TABLE IF NOT EXISTS connections (
    connection_id TEXT PRIMARY KEY,
    owner_id BIGINT,
    owner_chat_id BIGINT,
    enabled INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS messages (
    message_id BIGINT,
    chat_id BIGINT,
    connection_id TEXT,
    user_id BIGINT,
    username TEXT,
    text TEXT,
    media_type TEXT,
    media_file_id TEXT,
    from_owner INTEGER DEFAULT 0,
    date BIGINT,
    PRIMARY KEY (message_id, chat_id)
);
CREATE TABLE IF NOT EXISTS settings (
    connection_id TEXT,
    chat_id BIGINT,
    key TEXT,
    value TEXT,
    PRIMARY KEY (connection_id, chat_id, key)
);
CREATE TABLE IF NOT EXISTS mutes (
    connection_id TEXT,
    chat_id BIGINT,
    user_id BIGINT,
    PRIMARY KEY (connection_id, chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS payments (
    charge_id TEXT PRIMARY KEY,
    user_id BIGINT,
    plan TEXT,
    stars INTEGER,
    date BIGINT,
    refunded INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id BIGSERIAL PRIMARY KEY,
    user_id BIGINT,
    topic TEXT,
    text TEXT,
    status TEXT DEFAULT 'open',
    date BIGINT
);
CREATE TABLE IF NOT EXISTS anon_questions (
    id BIGSERIAL PRIMARY KEY,
    owner_id BIGINT,
    chat_id BIGINT,
    question TEXT,
    answer TEXT,
    asked_at BIGINT,
    answered_at BIGINT,
    status TEXT DEFAULT 'pending'
);
"""

async def db_init():
    global pool
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    pool = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=20, command_timeout=30, statement_cache_size=0, ssl=ssl_ctx
    )

    async with pool.acquire() as c:
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            await c.execute(stmt)
        
        # Миграции для старых баз
        migrations = [
            "ALTER TABLE payments ADD COLUMN IF NOT EXISTS refunded INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS stars_balance INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_bonus BIGINT DEFAULT 0",
        ]
        for m in migrations:
            try: await c.execute(m)
            except Exception: pass

async def fetchrow(sql, *args):
    async with pool.acquire() as c: return await c.fetchrow(sql, *args)
async def fetchall(sql, *args):
    async with pool.acquire() as c: return await c.fetch(sql, *args)
async def execute(sql, *args):
    async with pool.acquire() as c: return await c.execute(sql, *args)

async def get_user(uid):
    return await fetchrow("SELECT * FROM users WHERE user_id=$1", uid)

async def add_user(user: types.User = None, uid: int = None, referrer_id=None) -> bool:
    uid = uid or (user.id if user else None)
    if uid is None: return False
    row = await get_user(uid)
    if row:
        if user: await execute("UPDATE users SET username=$1, first_name=$2 WHERE user_id=$3", user.username, user.first_name, uid)
        return False
    await execute(
        """INSERT INTO users (user_id, username, first_name, sub_days, referrer_id, joined, banned, stars_balance, last_bonus)
           VALUES ($1,$2,$3,$4,$5,$6,0,0,0) ON CONFLICT (user_id) DO NOTHING""",
        uid, user.username if user else None, user.first_name if user else None, TRIAL_DAYS, referrer_id, int(time.time()),
    )
    if referrer_id and await get_user(referrer_id):
        await execute("UPDATE users SET sub_days=sub_days+1 WHERE user_id=$1", referrer_id)
        await execute("UPDATE users SET sub_days=sub_days+1 WHERE user_id=$1", uid)
        return True
    return False

async def save_connection(bc: BusinessConnection):
    await execute(
        """INSERT INTO connections (connection_id, owner_id, owner_chat_id, enabled) VALUES ($1,$2,$3,$4)
           ON CONFLICT (connection_id) DO UPDATE SET owner_id=EXCLUDED.owner_id, owner_chat_id=EXCLUDED.owner_chat_id, enabled=EXCLUDED.enabled""",
        bc.id, bc.user.id, bc.user_chat_id, 1 if getattr(bc, "is_enabled", True) else 0,
    )

async def owner_of(connection_id: str):
    row = await fetchrow("SELECT owner_id, owner_chat_id FROM connections WHERE connection_id=$1", connection_id)
    if row: return row["owner_id"], row["owner_chat_id"]
    return ADMIN_ID, ADMIN_ID

async def sub_ok(owner_id: int) -> bool:
    if not REQUIRE_SUB or owner_id == ADMIN_ID: return True
    row = await get_user(owner_id)
    return bool(row and row["sub_days"] > 0 and row["banned"] == 0)

async def get_set(cid, chat_id, key, default=""):
    row = await fetchrow("SELECT value FROM settings WHERE connection_id=$1 AND chat_id=$2 AND key=$3", cid, chat_id, key)
    return row["value"] if row else default

async def set_set(cid, chat_id, key, value):
    await execute(
        """INSERT INTO settings (connection_id, chat_id, key, value) VALUES ($1,$2,$3,$4)
           ON CONFLICT (connection_id, chat_id, key) DO UPDATE SET value=EXCLUDED.value""",
        cid, chat_id, key, str(value),
    )

async def toggle_set(cid, chat_id, key) -> bool:
    new = "0" if await get_set(cid, chat_id, key, "0") == "1" else "1"
    await set_set(cid, chat_id, key, new)
    return new == "1"

async def is_muted(cid, chat_id, uid) -> bool:
    return await fetchrow("SELECT 1 FROM mutes WHERE connection_id=$1 AND chat_id=$2 AND user_id=$3", cid, chat_id, uid) is not None

async def claim_daily_bonus(uid):
    user = await get_user(uid)
    if not user: return None, 0
    now = int(time.time())
    if now - (user["last_bonus"] or 0) < 86400: return False, 0
    await execute("UPDATE users SET stars_balance = stars_balance + 4, last_bonus = $1 WHERE user_id = $2", now, uid)
    return True, 4

# ==================== HTTP / AI ====================
async def http_json(url, method="GET", **kw):
    async with aiohttp.ClientSession() as s:
        async with s.request(method, url, timeout=aiohttp.ClientTimeout(total=90), **kw) as r:
            return await r.json(content_type=None)

async def http_text(url):
    async with aiohttp.ClientSession() as s:
        async with s.get(url, timeout=aiohttp.ClientTimeout(total=30)) as r:
            return await r.text()

async def ai_text(prompt: str, system: str = None) -> str:
    if not DEEPSEEK_API_KEY: return "⚠️ AI не настроен."
    headers = {"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"}
    messages = []
    if system: messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    body = {"model": DEEPSEEK_MODEL, "messages": messages, "temperature": 0.7, "max_tokens": 800}
    try:
        data = await http_json("https://api.deepseek.com/chat/completions", "POST", json=body, headers=headers)
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        log.warning("DeepSeek error: %s", e)
        return "⚠️ AI сейчас недоступен."

async def translate_text(text: str, lang: str) -> str:
    return await ai_text(text, system=f"Переведи текст на язык с кодом '{lang}'. Верни ТОЛЬКО перевод.")

async def run_ff(args) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec("ffmpeg", "-y", *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await proc.communicate()
        return proc.returncode == 0
    except FileNotFoundError: return False

def tmp(name):
    return os.path.join(TMP_DIR, f"{int(time.time()*1000)}_{random.randint(100,999)}_{name}")

# ==================== UI ====================
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="🚀 Запустить Vox"),
        BotCommand(command="menu", description="🏠 Главное меню"),
        BotCommand(command="profile", description="👤 Мой профиль"),
        BotCommand(command="help", description="📜 Команды"),
        BotCommand(command="ref", description="🤝 Реферальная ссылка"),
        BotCommand(command="buy", description="💎 Купить подписку"),
        BotCommand(command="admin", description="🛠 Админ-панель"),
    ])

def copy_username_button():
    if CopyTextButton:
        return InlineKeyboardButton(text=f"📋 Скопировать @{BOT_USERNAME}", copy_text=CopyTextButton(text=f"@{BOT_USERNAME}"))
    return InlineKeyboardButton(text=f"📋 @{BOT_USERNAME}", callback_data="copy_fallback")

def kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚡ Подключить Vox к профилю", callback_data="m_connect")],
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="m_profile"), InlineKeyboardButton(text="💎 Подписка", callback_data="m_sub")],
        [InlineKeyboardButton(text="🎁 Ежедневный бонус", callback_data="m_bonus")],
        [InlineKeyboardButton(text="📜 Команды", callback_data="m_cmds"), InlineKeyboardButton(text="📖 Что умеет Vox", callback_data="m_info")],
        [InlineKeyboardButton(text="🎮 Игры", callback_data="m_games"), InlineKeyboardButton(text="🤖 AI", callback_data="m_ai")],
        [InlineKeyboardButton(text="🤝 Рефералка", callback_data="m_ref"), InlineKeyboardButton(text="🆘 Поддержка", callback_data="m_support")],
    ])

def kb_back(to="m_root"):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="‹ Назад", callback_data=to)]])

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
        [InlineKeyboardButton(text="⚡ Быстрый доступ: открыть настройки", url="tg://settings")],
        [InlineKeyboardButton(text="✅ Проверить подключение", callback_data="conn_check")],
        [InlineKeyboardButton(text="💎 Купить подписку", callback_data="buy_open")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])

def kb_cmds():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="ℹ️ Инфо", callback_data="c_info"), InlineKeyboardButton(text="🎨 Стиль", callback_data="c_style")],
        [InlineKeyboardButton(text="🎮 Игры", callback_data="c_games"), InlineKeyboardButton(text="🎙 Голос", callback_data="c_voice")],
        [InlineKeyboardButton(text="🖼 Медиа", callback_data="c_media"), InlineKeyboardButton(text="👤 Профиль", callback_data="c_profile")],
        [InlineKeyboardButton(text="🤖 AI", callback_data="c_ai"), InlineKeyboardButton(text="🛡 Модерация", callback_data="c_mod")],
        [InlineKeyboardButton(text="🛠 Утилиты", callback_data="c_utils")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])

def kb_plans():
    rows = []
    for key, (title, days, price) in PLANS.items():
        rows.append([InlineKeyboardButton(text=f"{title} — {price} ⭐", callback_data=f"buy_{key}")])
    rows.append([InlineKeyboardButton(text="‹ Назад", callback_data="m_sub")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

CMD_PAGES = {
    "info": "<b>ℹ️ Инфо</b>\n<code>.help</code> .ping .online .stats .info .who .calc .weather .time .password .crypto .top",
    "style": "<b>🎨 Оформление</b>\n<code>.kawaii</code> .bold .italic .underline .monospace .clone .language",
    "games": "<b>🎮 Игры</b>\n<code>.xo</code> .mins .dice .casino .tod .slots .roulette .quiz .rps .flip",
    "voice": "<b>🎙 Голос</b>\n<code>.tts текст</code> .voicefx",
    "media": "<b>🖼 Медиа</b>\n<code>.watermark</code> .story .circle .round .qr .tt .inst .yt .music .img",
    "profile": "<b>👤 Профиль</b>\n<code>.copytg</code> .who",
    "ai": "<b>🤖 AI</b>\n<code>.ai вопрос</code> .autoai",
    "mod": "<b>🛡 Модерация</b>\n<code>.mute</code> .unmute .pin .unpin .spam .stop .del",
    "utils": "<b>🛠 Утилиты</b>\n<code>.tr en Привет</code> .random .convert .genpass .uuid .b64 .unb64 .short .color .reverse .count .now .quote .ask",
}

# ==================== ПРОФИЛЬ ====================
def progress_bar(days, total=30):
    if days >= 36500: return "♾️ навсегда"
    filled = max(0, min(10, round((days / total) * 10))) if total else 0
    return "▰" * filled + "▱" * (10 - filled)

async def user_profile_text(uid: int, user: types.User = None):
    row = await get_user(uid)
    if not row and user: await add_user(user); row = await get_user(uid)
    days = row["sub_days"] if row else 0
    joined = row["joined"] if row else int(time.time())
    ref_count = (await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id=$1", uid))["c"]
    balance = row["stars_balance"] if row else 0
    last_bonus = row["last_bonus"] if row else 0
    conn = await fetchrow("SELECT enabled FROM connections WHERE owner_id=$1 ORDER BY enabled DESC LIMIT 1", uid)
    connected = "✅ подключён" if conn and conn["enabled"] == 1 else "❌ не подключён"
    sub_status = "✅ активна" if days > 0 or uid == ADMIN_ID else "❌ закончилась"
    if uid == ADMIN_ID: days_text, bar = "админ-доступ", "👑 безлимит"
    elif days >= 36500: days_text, bar = "навсегда", "♾️ навсегда"
    else: days_text, bar = f"{days} дн.", progress_bar(days, 30)
    trial_note = "\n🎁 Сейчас у тебя пробный доступ на 24 часа." if (days == 1 and uid != ADMIN_ID) else ""
    uname = user.username if user and user.username else (row["username"] if row and row["username"] else "—")
    can_claim = "✅ Доступен" if (int(time.time()) - (last_bonus or 0)) >= 86400 else "⏳ Ждать 24ч"
    return (
        f"👤 <b>Профиль Vox</b>\n\n🆔 ID: <code>{uid}</code>\n👨‍💻 Username: @{html.escape(uname)}\n"
        f"💎 Подписка: <b>{sub_status}</b>\n⏳ Осталось: <b>{days_text}</b>\n📊 {bar}{trial_note}\n"
        f"🔌 Business: <b>{connected}</b>\n🤝 Приглашено: <b>{ref_count}</b>\n"
        f"⭐ Реферальный баланс: <b>{balance} ⭐</b>\n🎁 Бонус: <b>{can_claim}</b>\n"
        f"📅 В боте с: <code>{time.strftime('%d.%m.%Y', time.gmtime(joined))}</code>\n\nПосле пробного периода команды работают только по подписке."
    )

async def admin_stats_text():
    now = int(time.time()); day_start = (now // 86400) * 86400
    total = (await fetchrow("SELECT COUNT(*) c FROM users"))["c"]
    today_users = (await fetchrow("SELECT COUNT(*) c FROM users WHERE joined >= $1", day_start))["c"]
    active = (await fetchrow("SELECT COUNT(*) c FROM users WHERE sub_days > 0"))["c"]
    trial = (await fetchrow("SELECT COUNT(*) c FROM users WHERE sub_days = 1"))["c"]
    conns = (await fetchrow("SELECT COUNT(*) c FROM connections WHERE enabled = 1"))["c"]
    msgs = (await fetchrow("SELECT COUNT(*) c FROM messages"))["c"]
    pay_today = (await fetchrow("SELECT COUNT(*) c FROM payments WHERE date >= $1 AND COALESCE(refunded,0)=0", day_start))["c"]
    stars_today = (await fetchrow("SELECT COALESCE(SUM(stars),0) s FROM payments WHERE date >= $1 AND COALESCE(refunded,0)=0", day_start))["s"]
    stars_total = (await fetchrow("SELECT COALESCE(SUM(stars),0) s FROM payments WHERE COALESCE(refunded,0)=0"))["s"]
    tickets_open = (await fetchrow("SELECT COUNT(*) c FROM tickets WHERE status='open'"))["c"]
    return (
        f"🛠 <b>Админ-панель Vox</b>\n\n👥 Пользователей: <b>{total}</b>\n🆕 Новых сегодня: <b>{today_users}</b>\n"
        f"💎 С подпиской: <b>{active}</b>\n🎁 На триале: <b>{trial}</b>\n🔌 Business: <b>{conns}</b>\n"
        f"💾 Сообщений: <b>{msgs}</b>\n\n💰 <b>Сегодня</b>\n🧾 Покупок: <b>{pay_today}</b>\n"
        f"⭐ Звёзд сегодня: <b>{stars_today}</b>\n⭐ Звёзд всего: <b>{stars_total}</b>\n\n"
        f"🎫 Тикетов: <b>{tickets_open}</b>\n\n<code>/give ID дни</code>\n<code>/broadcast текст</code>"
    )

def kb_admin(): return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_refresh")]])

# ==================== START / MENU ====================
@dp.message(CommandStart())
async def cmd_start(message: Message):
    existed = await get_user(message.from_user.id)
    args = (message.text or "").split()
    ref = None
    if len(args) > 1 and args[1].isdigit():
        ref = int(args[1])
        if ref == message.from_user.id: ref = None
    bonus = await add_user(message.from_user, referrer_id=ref)
    hello_bonus = f"🎁 Я выдал тебе <b>{TRIAL_DAYS} день пробного доступа</b>.\n\n" if not existed else ""
    if bonus and ref:
        await message.answer("🎉 Ты пришёл по приглашению! Вам обоим +1 день подписки.")
        try: await bot.send_message(ref, "🎉 По твоей ссылке зашёл новый пользователь! +1 день.")
        except Exception: pass
    caption = (
        f"👋 <b>Добро пожаловать в Vox</b>\n\nVox — помощник для Telegram Business:\n"
        f"🗑 ловит удалённые сообщения\n✏️ показывает изменения\n🤖 отвечает через AI\n"
        f"🎮 игры, стиль и медиа в чатах\n\n{hello_bonus}Начни с кнопки <b>«Подключить Vox к профилю»</b>."
    )
    if BANNER_URL:
        try: await message.answer_photo(BANNER_URL, caption=caption, reply_markup=kb_main()); return
        except Exception: pass
    await message.answer(caption, reply_markup=kb_main())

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
    await message.answer(f"🤝 <b>Твоя реферальная ссылка</b>\n\n<code>{link}</code>\n\nЗа друга: <b>+1 день</b>. За его покупку: <b>+10% звёзд</b>.")

@dp.callback_query(F.data == "copy_fallback")
async def cb_copy_fallback(cb: CallbackQuery):
    await cb.answer(f"Скопируй вручную: @{BOT_USERNAME}", show_alert=True)

@dp.callback_query(F.data.startswith("c_"))
async def cb_cmds(cb: CallbackQuery):
    await cb.message.edit_text(CMD_PAGES.get(cb.data[2:], "Пусто"), reply_markup=kb_back("m_cmds"))
    await cb.answer()

@dp.callback_query(F.data.startswith("m_"))
async def cb_menu(cb: CallbackQuery):
    act = cb.data[2:]; uid = cb.from_user.id
    await add_user(cb.from_user)
    if act == "root": await cb.message.edit_text("🏠 <b>Главное меню Vox</b>", reply_markup=kb_main())
    elif act == "bonus":
        success, amount = await claim_daily_bonus(uid)
        if success:
            await cb.message.edit_text(f"🎁 <b>Бонус получен!</b>\n\nНачислено <b>{amount} ⭐</b>.", reply_markup=kb_back("m_root"))
            await cb.answer(f"+{amount} ⭐")
        else: await cb.answer("❌ Бонус уже получен сегодня!", show_alert=True)
    elif act == "connect":
        await cb.message.edit_text(
            f"⚡ <b>Как подключить Vox</b>\n\n1️⃣ Скопируй @{BOT_USERNAME}\n2️⃣ Настройки → Изменить профиль → Автоматизация чатов\n3️⃣ Вставь юзернейм и включи все права.\n\n⚠️ Нужен Telegram Premium.",
            reply_markup=kb_connect()
        )
    elif act == "profile": await cb.message.edit_text(await user_profile_text(uid, cb.from_user), reply_markup=kb_profile())
    elif act == "info": await cb.message.edit_text(f"📖 <b>Vox умеет:</b>\nАнти-удаление, AI, игры, утилиты, картинки и анонимки.\n\n🎁 Новым — 24 часа бесплатно.", reply_markup=kb_back())
    elif act == "cmds": await cb.message.edit_text("📜 <b>Команды Vox</b>:", reply_markup=kb_cmds())
    elif act == "games": await cb.message.edit_text(CMD_PAGES["games"], reply_markup=kb_back())
    elif act == "ai": await cb.message.edit_text(CMD_PAGES["ai"], reply_markup=kb_back())
    elif act == "sub":
        row = await get_user(uid); days = row["sub_days"] if row else 0
        status = f"💎 Осталось: <b>{days} дн.</b>" if days > 0 else "💎 Подписка неактивна"
        await cb.message.edit_text(f"{status}\n\n🎁 Новым — 24 часа.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🛒 Купить за ⭐", callback_data="buy_open")],
            [InlineKeyboardButton(text="🤝 Пригласить друга", callback_data="m_ref")],
            [InlineKeyboardButton(text="‹ Назад", callback_data="m_root")],
        ]))
    elif act == "ref":
        link = f"https://t.me/{BOT_USERNAME}?start={uid}"
        row = await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id=$1", uid)
        await cb.message.edit_text(f"🤝 <b>Рефералка</b>\n\n<code>{link}</code>\nПриглашено: <b>{row['c']}</b>", reply_markup=kb_back())
    elif act == "support":
        await cb.message.edit_text(f"🆘 <b>Поддержка</b>\nПиши: {ADMIN_USERNAME}", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎫 Новый тикет", callback_data="t_new")],
            [InlineKeyboardButton(text="‹ Назад", callback_data="m_root")],
        ]))
    await cb.answer()

@dp.callback_query(F.data == "conn_check")
async def cb_conn_check(cb: CallbackQuery):
    row = await fetchrow("SELECT enabled FROM connections WHERE owner_id=$1 ORDER BY enabled DESC LIMIT 1", cb.from_user.id)
    if row and row["enabled"] == 1: await cb.answer("✅ Vox подключён и готов!", show_alert=True)
    else: await cb.answer(f"❌ Не подключён.\nНастройки → Автоматизация чатов → @{BOT_USERNAME}", show_alert=True)

# ==================== ОПЛАТА ====================
@dp.message(Command("buy"))
async def cmd_buy(message: Message):
    await add_user(message.from_user)
    await message.answer("🛒 <b>Выбери тариф Vox</b>", reply_markup=kb_plans())

@dp.callback_query(F.data == "buy_open")
async def cb_buy_open(cb: CallbackQuery):
    await cb.message.edit_text("🛒 <b>Выбери тариф Vox</b>", reply_markup=kb_plans())
    await cb.answer()

@dp.callback_query(F.data.startswith("buy_"))
async def cb_buy_plan(cb: CallbackQuery):
    key = cb.data[4:]
    if key not in PLANS: return await cb.answer()
    title, days, price = PLANS[key]
    user = await get_user(cb.from_user.id); balance = user["stars_balance"] if user else 0
    if balance >= price:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"✅ Списать {price} ⭐", callback_data=f"pay_balance_{key}")],
            [InlineKeyboardButton(text="💳 Оплатить картой", callback_data=f"pay_stars_{key}")],
        ])
        await cb.message.edit_text(f"🛒 <b>{title}</b>\nЦена: <b>{price} ⭐</b>\nБаланс: <b>{balance} ⭐</b>\n\nВыбери способ:", reply_markup=kb)
    else:
        await cb.answer()
        await bot.send_invoice(chat_id=cb.from_user.id, title=f"Подписка Vox — {title}", description=f"Доступ на {days} дн.", payload=f"plan:{key}", currency="XTR", prices=[LabeledPrice(label=title, amount=price)])

@dp.callback_query(F.data.startswith("pay_balance_"))
async def cb_pay_balance(cb: CallbackQuery):
    key = cb.data[12:]
    if key not in PLANS: return await cb.answer()
    title, days, price = PLANS[key]
    user = await get_user(cb.from_user.id); balance = user["stars_balance"] if user else 0
    if balance < price: return await cb.answer("❌ Недостаточно звёзд!", show_alert=True)
    await execute("UPDATE users SET stars_balance = stars_balance - $1, sub_days = sub_days + $2 WHERE user_id = $3", price, days, cb.from_user.id)
    await cb.message.edit_text(f"✅ <b>Оплачено с баланса!</b>\nНачислено: <b>+{days} дн.</b>", reply_markup=kb_connect())
    await cb.answer()

@dp.callback_query(F.data.startswith("pay_stars_"))
async def cb_pay_stars(cb: CallbackQuery):
    key = cb.data[10:]
    if key not in PLANS: return await cb.answer()
    title, days, price = PLANS[key]
    await cb.answer()
    await bot.send_invoice(chat_id=cb.from_user.id, title=f"Подписка Vox — {title}", description=f"Доступ на {days} дн.", payload=f"plan:{key}", currency="XTR", prices=[LabeledPrice(label=title, amount=price)])

@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery): await bot.answer_pre_checkout_query(q.id, ok=True)

@dp.message(F.successful_payment)
async def on_paid(message: Message):
    sp = message.successful_payment
    key = sp.invoice_payload.split("plan:", 1)[-1]
    if key not in PLANS: return
    title, days, price = PLANS[key]
    await add_user(message.from_user)
    await execute("UPDATE users SET sub_days=sub_days+$1 WHERE user_id=$2", days, message.from_user.id)
    buyer = await get_user(message.from_user.id)
    if buyer and buyer["referrer_id"]:
        ref_id = buyer["referrer_id"]; bonus_stars = max(1, int(price * 0.1))
        await execute("UPDATE users SET stars_balance = stars_balance + $1 WHERE user_id = $2", bonus_stars, ref_id)
    await message.answer(f"✅ <b>Оплата прошла!</b>\nТариф: <b>{title}</b> (+{days} дн.)", reply_markup=kb_connect())

# ==================== ТИКЕТЫ ====================
awaiting_ticket = set()

@dp.callback_query(F.data == "t_new")
async def cb_ticket_new(cb: CallbackQuery):
    awaiting_ticket.add(cb.from_user.id)
    await cb.message.edit_text("✍️ Напиши описание проблемы.", reply_markup=kb_back("m_support"))
    await cb.answer()

@dp.message(lambda m: m.from_user and m.from_user.id in awaiting_ticket)
async def on_ticket_text(message: Message):
    if message.text and message.text.startswith("/"):
        awaiting_ticket.discard(message.from_user.id); return
    awaiting_ticket.discard(message.from_user.id)
    text = message.text or "(медиа)"
    row = await fetchrow("INSERT INTO tickets (user_id, topic, text, date) VALUES ($1,$2,$3,$4) RETURNING ticket_id", message.from_user.id, "general", text, int(time.time()))
    await message.answer(f"✅ Тикет <b>#{row['ticket_id']}</b> создан.", reply_markup=kb_back("m_support"))
    try: await bot.send_message(ADMIN_ID, f"🎫 <b>Новый тикет #{row['ticket_id']}</b>\nОт: <code>{message.from_user.id}</code>\n\n{html.escape(text)}")
    except Exception: pass

# ==================== АДМИН ====================
@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id != ADMIN_ID: return
    await message.answer(await admin_stats_text(), reply_markup=kb_admin())

@dp.callback_query(F.data == "admin_refresh")
async def cb_admin_refresh(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет доступа", show_alert=True)
    await cb.message.edit_text(await admin_stats_text(), reply_markup=kb_admin())

@dp.message(Command("give"))
async def cmd_give(message: Message):
    if message.from_user.id != ADMIN_ID: return
    try:
        _, uid, days = message.text.split()
        await add_user(uid=int(uid)); await execute("UPDATE users SET sub_days=sub_days+$1 WHERE user_id=$2", int(days), int(uid))
        await message.answer(f"✅ Выдано {days} дн. пользователю {uid}")
    except Exception as e: await message.answer(f"Формат: /give ID дни\n{e}")

@dp.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    if message.from_user.id != ADMIN_ID: return
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2: return await message.answer("Формат: /broadcast текст")
    rows = await fetchall("SELECT user_id FROM users")
    ok = fail = 0
    for r in rows:
        try: await bot.send_message(r["user_id"], parts[1]); ok += 1
        except Exception: fail += 1
        await asyncio.sleep(0.05)
    await message.answer(f"📣 Отправлено: {ok}, ошибок: {fail}")

# ==================== BUSINESS ====================
@dp.business_connection()
async def on_business_connection(bc: BusinessConnection):
    await save_connection(bc); await add_user(bc.user)
    try:
        if getattr(bc, "is_enabled", True): await bot.send_message(bc.user_chat_id, "✅ <b>Vox подключён!</b>\nНапиши <code>.help</code> в любом чате.")
    except Exception: pass

bg_tasks = {}
KAOMOJI = ["(｡•́‿•̀｡)", "(≧◡≦)", "ʕ•ᴥ•ʔ", "(＾• ω •＾)", "(´｡• ᵕ •｡`)", "♡(ᐢ ᴥ ᐢ)"]
TROLL_REPLIES = ["ага, конечно 🙂", "это ты сейчас серьёзно?", "сильное заявление", "ну ты и выдал"]
TOD_TRUTH = ["Какой самый странный поиск был в твоём браузере?", "Кому ты писал(а) последним в 3 часа ночи?"]
TOD_DARE = ["Отправь последнее фото из галереи.", "Напиши бывшему(ей) 'привет'."]

@dp.business_message()
async def on_business_message(message: types.Message):
    cid = message.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)
    if not message.from_user: return
    is_owner = message.from_user.id == owner_id
    text = message.text or message.caption
    m_type = m_file = None
    if message.photo: m_type, m_file = "photo", message.photo[-1].file_id
    elif message.video: m_type, m_file = "video", message.video.file_id
    elif message.video_note: m_type, m_file = "video_note", message.video_note.file_id
    elif message.document: m_type, m_file = "document", message.document.file_id
    elif message.voice: m_type, m_file = "voice", message.voice.file_id
    
    await execute(
        """INSERT INTO messages (message_id, chat_id, connection_id, user_id, username, text, media_type, media_file_id, from_owner, date)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) ON CONFLICT (message_id, chat_id) DO UPDATE SET text=EXCLUDED.text""",
        message.message_id, message.chat.id, cid, message.from_user.id, message.from_user.username, text, m_type, m_file, 1 if is_owner else 0, int(message.date.timestamp()),
    )

    if not is_owner:
        if await is_muted(cid, message.chat.id, message.from_user.id):
            try: await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
            except Exception: pass
            return
        if await get_set(cid, message.chat.id, "clone", "0") == "1" and text:
            try: await message.answer(html.escape(text))
            except Exception: pass
        return

    if text and text.startswith("."):
        if not await sub_ok(owner_id):
            try: await message.reply("💎 Пробный период закончился. Продли: /buy")
            except Exception: pass
            return
        await handle_business_command(message, cid, owner_id, owner_chat_id)
        return

async def get_chat_stats(cid, chat_id):
    row = await fetchrow("SELECT COUNT(*) c FROM messages WHERE connection_id=$1 AND chat_id=$2", cid, chat_id)
    total_msgs = row["c"] if row else 0
    owner_row = await fetchrow("SELECT COUNT(*) c FROM messages WHERE connection_id=$1 AND chat_id=$2 AND from_owner=1", cid, chat_id)
    owner_msgs = owner_row["c"] if owner_row else 0
    return {"total": total_msgs, "owner": owner_msgs, "partner": total_msgs - owner_msgs}

def xo_winner(board):
    for a, b, c in [(0,1,2), (3,4,5), (6,7,8), (0,3,6), (1,4,7), (2,5,8), (0,4,8), (2,4,6)]:
        if board[a] != " " and board[a] == board[b] == board[c]: return board[a]
    return None

def xo_text(board, status):
    cells = [v if v != " " else "▫️" for v in board]
    return f"🎮 <b>XO</b>\n{cells[0]} {cells[1]} {cells[2]}\n{cells[3]} {cells[4]} {cells[5]}\n{cells[6]} {cells[7]} {cells[8]}\n\n<b>{status}</b>"

def xo_keyboard(game_id, board, finished=False):
    rows = []
    for r in range(3):
        row = []
        for c in range(3):
            i = r * 3 + c; label = board[i] if board[i] != " " else "▫️"
            cb = "noop" if finished or board[i] != " " else f"xo:{game_id}:{i}"
            row.append(InlineKeyboardButton(text=label, callback_data=cb))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🔄 Новая игра", callback_data=f"xo_new:{game_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def save_game(kind, game_id, data):
    data.setdefault("created", int(time.time())); await set_set("_games", 0, f"{kind}:{game_id}", json.dumps(data))
async def load_game(kind, game_id):
    raw = await get_set("_games", 0, f"{kind}:{game_id}", ""); return json.loads(raw) if raw else None

@dp.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery): await cb.answer()

@dp.callback_query(F.data.startswith("xo:"))
async def cb_xo_move(cb: CallbackQuery):
    _, game_id, pos_s = cb.data.split(":")
    data = await load_game("xo", game_id)
    if not data: return await cb.answer("Игра устарела", show_alert=True)
    turn, owner_id, uid = data["turn"], data["owner_id"], cb.from_user.id
    if turn == "X" and uid != owner_id: return await cb.answer("Ход владельца", show_alert=True)
    if turn == "O" and uid == owner_id: return await cb.answer("Ход собеседника", show_alert=True)
    board = data["board"]; pos = int(pos_s)
    if board[pos] != " ": return await cb.answer("Клетка занята")
    board[pos] = "❌" if turn == "X" else "⭕️"
    winner = xo_winner(board); finished = False
    if winner: status = "🏆 Победа!"; finished = True
    elif " " not in board: status = "🤝 Ничья"; finished = True
    else: data["turn"] = "O" if turn == "X" else "X"; status = "Ход " + ("владельца" if data["turn"] == "X" else "собеседника")
    data["board"] = board; await save_game("xo", game_id, data)
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=xo_text(board, status), reply_markup=xo_keyboard(game_id, board, finished))
    except Exception: pass
    await cb.answer()

@dp.callback_query(F.data.startswith("xo_new:"))
async def cb_xo_new(cb: CallbackQuery):
    _, old_id = cb.data.split(":")
    old = await load_game("xo", old_id)
    if not old: return await cb.answer("Игра устарела", show_alert=True)
    game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]; board = [" "] * 9
    data = {"cid": old["cid"], "chat_id": old["chat_id"], "message_id": old["message_id"], "owner_id": old["owner_id"], "board": board, "turn": "X"}
    await save_game("xo", game_id, data)
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=xo_text(board, "Ход владельца"), reply_markup=xo_keyboard(game_id, board))
    except Exception: pass
    await cb.answer("Новая игра")

# ==================== BUSINESS COMMANDS ====================
HELP_BUSINESS = (
    "📜 <b>Команды Vox</b>\n\n"
    "<b>Инфо:</b> .help .ping .stats .info .who .calc .weather .time .password .crypto .top .ask\n"
    "<b>Игры:</b> .xo .dice .casino .tod .slots .roulette .quiz .rps .flip\n"
    "<b>Медиа:</b> .img .tt .inst .yt .music .qr .img\n"
    "<b>AI:</b> .ai .autoai\n"
    "<b>Модерация:</b> .mute .unmute .spam .stop .del\n"
    "<b>Утилиты:</b> .tr .random .convert .genpass .uuid .b64 .short .color .count .quote"
)

async def handle_business_command(message: types.Message, cid, owner_id, owner_chat_id):
    raw = message.text; parts = raw.split(maxsplit=1); cmd = parts[0].lower(); arg = parts[1].strip() if len(parts) > 1 else ""
    chat_id = message.chat.id
    async def edit(txt, reply_markup=None):
        try: await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id, message_id=message.message_id, text=txt, reply_markup=reply_markup)
        except Exception: pass

    if cmd == ".help": await edit(HELP_BUSINESS)
    elif cmd == ".ping": await edit("🏓 pong")
    elif cmd == ".stats":
        stats = await get_chat_stats(cid, chat_id)
        await edit(f"📊 <b>Статистика:</b>\nВсего: <b>{stats['total']}</b>\nТы: <b>{stats['owner']}</b>\nСобеседник: <b>{stats['partner']}</b>")
    elif cmd == ".top":
        rows = await fetchall("SELECT chat_id, COUNT(*) as cnt FROM messages WHERE connection_id=$1 AND from_owner=0 GROUP BY chat_id ORDER BY cnt DESC LIMIT 5", cid)
        if not rows: return await edit("📊 Нет данных.")
        text = "📊 <b>Топ чатов:</b>\n\n"
        for i, r in enumerate(rows, 1):
            text += f"{i}. Чат <code>{r['chat_id']}</code> — <b>{r['cnt']}</b> сообщ.\n"
        await edit(text)
    elif cmd == ".ask":
        if not arg: return await edit("Формат: .ask Вопрос")
        row = await fetchrow("INSERT INTO anon_questions (owner_id, chat_id, question, asked_at) VALUES ($1,$2,$3,$4) RETURNING id", owner_id, chat_id, arg, int(time.time()))
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✍️ Ответить", callback_data=f"ans_{row['id']}")]])
        try:
            await bot.send_message(owner_chat_id, f"🎭 <b>Анонимный вопрос:</b>\n\n<i>{html.escape(arg)}</i>", reply_markup=kb)
            await edit("✅ Вопрос отправлен анонимно!")
        except Exception as e: await edit(f"⚠️ Ошибка: {e}")
    elif cmd == ".img":
        if not arg: return await edit("Формат: .img кот в космосе")
        await edit("🎨 Генерирую...")
        url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(arg)}?width=1024&height=1024&nologo=true"
        try:
            await bot.send_photo(chat_id, URLInputFile(url), caption=f"🎨 {html.escape(arg)}", business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ Ошибка: {e}")
    elif cmd == ".ai":
        q = arg or ""
        if not q: return await edit("Формат: .ai вопрос")
        await edit("🤖 Думаю...")
        ans = await ai_text(q, system="Отвечай кратко.")
        await edit(html.escape(ans)[:4000])
    elif cmd == ".slots":
        try:
            msg = await bot.send_dice(chat_id, emoji=DiceEmoji.SLOT_MACHINE, business_connection_id=cid); await asyncio.sleep(2.5)
            if msg.dice.value == 64: await message.reply("🎰 <b>ДЖЕКПОТ!</b>")
            else: await message.reply(f"🎰 Выпало {msg.dice.value}. Не повезло.")
        except Exception as e: await edit(f"⚠️ {e}")
    elif cmd == ".roulette":
        try:
            msg = await bot.send_dice(chat_id, emoji=DiceEmoji.DICE, business_connection_id=cid); await asyncio.sleep(2.5)
            if msg.dice.value == 6: await message.reply("💥 <b>БАМ!</b> Ты проиграл.")
            else: await message.reply(f"🍀 Ты выжил! Выпало {msg.dice.value}.")
        except Exception as e: await edit(f"⚠️ {e}")
    elif cmd == ".xo":
        game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]; board = [" "] * 9
        data = {"cid": cid, "chat_id": chat_id, "message_id": message.message_id, "owner_id": owner_id, "board": board, "turn": "X"}
        await save_game("xo", game_id, data); await edit(xo_text(board, "Ход владельца"), reply_markup=xo_keyboard(game_id, board))
    elif cmd == ".dice":
        try: await bot.send_dice(chat_id, emoji=DiceEmoji.DICE, business_connection_id=cid)
        except Exception: pass
    elif cmd == ".tt":
        link = arg or ""
        if not link.startswith("http"): return await edit("Формат: .tt ссылка")
        await edit("⬇️ Скачиваю...")
        out_p = tmp("dl.mp4")
        try:
            def dl():
                with yt_dlp.YoutubeDL({"outtmpl": out_p, "format": "mp4/best[filesize<50M]/best", "quiet": True}) as y: y.download([link])
            await asyncio.to_thread(dl)
            await bot.send_video(chat_id, FSInputFile(out_p), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            if os.path.exists(out_p): os.remove(out_p)
    elif cmd == ".quote":
        quotes = ["Ты сильнее, чем думаешь.", "Каждый день — новый шанс.", "Не сдавайся.", "Твоя жизнь — твои правила."]
        await edit(f"💬 <i>{random.choice(quotes)}</i>")
    elif cmd == ".flip": await edit(f"<b>{random.choice(['🪙 Орёл', '🪙 Решка'])}</b>")
    else: await edit(f"❓ Команда <code>{html.escape(cmd)}</code> не найдена. <code>.help</code>")

# ==================== АНОНИМНЫЙ ОТВЕТ ====================
@dp.callback_query(F.data.startswith("ans_"))
async def cb_anon_answer(cb: CallbackQuery):
    q_id = int(cb.data.split("_")[1])
    await cb.message.reply(f"✍️ Напиши ответ <b>реплаем</b> на это сообщение, и я перешлю его анониму.", reply_markup=types.ForceReply(selective=True))
    await cb.answer()

@dp.message(F.reply_to_message, F.text)
async def handle_anon_reply(message: Message):
    # Проверяем, является ли сообщение ответом на вопрос анонима
    if not message.reply_to_message.text or "Анонимный вопрос" not in message.reply_to_message.text: return
    
    # Находим ID вопроса в базе (по последнему неотвеченному)
    row = await fetchrow("SELECT id FROM anon_questions WHERE status='pending' ORDER BY id DESC LIMIT 1")
    if not row: return
    
    q_id = row["id"]
    await execute("UPDATE anon_questions SET answer=$1, answered_at=$2, status='answered' WHERE id=$3", message.text, int(time.time()), q_id)
    await message.reply("✅ Ответ отправлен анониму!")

# ==================== АНТИ-ИЗМЕНЕНИЕ / УДАЛЕНИЕ ====================
@dp.edited_business_message()
async def on_edited(event: types.Message):
    cid = event.business_connection_id; owner_id, owner_chat_id = await owner_of(cid)
    if event.from_user and event.from_user.id == owner_id: return
    if not await sub_ok(owner_id): return
    row = await fetchrow("SELECT text FROM messages WHERE message_id=$1 AND chat_id=$2", event.message_id, event.chat.id)
    if not row: return
    old_text = row["text"]; new_text = event.text or "(медиа)"
    if old_text == new_text: return
    try: await bot.send_message(owner_chat_id, f"✏️ <b>Изменено:</b>\nБыло: <blockquote>{html.escape(old_text or '')[:1000]}</blockquote>\nСтало: <blockquote>{html.escape(new_text)[:1000]}</blockquote>")
    except Exception: pass
    await execute("UPDATE messages SET text=$1 WHERE message_id=$2 AND chat_id=$3", new_text, event.message_id, event.chat.id)

@dp.deleted_business_messages()
async def on_deleted(event: BusinessMessagesDeleted):
    cid = event.business_connection_id; owner_id, owner_chat_id = await owner_of(cid)
    if not await sub_ok(owner_id): return
    for msg_id in event.message_ids:
        row = await fetchrow("SELECT text, media_type, media_file_id, user_id, username FROM messages WHERE message_id=$1 AND chat_id=$2 AND from_owner=0", msg_id, event.chat.id)
        if not row: continue
        header = f"🗑 <b>Удалено от</b> @{row['username'] or row['user_id']}:\n"
        try:
            if row["text"]: await bot.send_message(owner_chat_id, header + f"<blockquote>{html.escape(row['text'])[:3000]}</blockquote>")
            elif row["media_type"] == "photo": await bot.send_photo(owner_chat_id, row["media_file_id"], caption=header)
            elif row["media_type"] == "video": await bot.send_video(owner_chat_id, row["media_file_id"], caption=header)
        except Exception: pass
        await execute("DELETE FROM messages WHERE message_id=$1 AND chat_id=$2", msg_id, event.chat.id)

# ==================== ФОН ====================
async def daily_sub_decrement():
    while True:
        try:
            today = time.strftime("%Y-%m-%d", time.gmtime()); last = await get_set("_sys", 0, "last_decrement", "")
            if last != today:
                if last: await execute("UPDATE users SET sub_days=sub_days-1 WHERE sub_days > 0")
                await set_set("_sys", 0, "last_decrement", today)
        except Exception: pass
        await asyncio.sleep(3600)

async def cleanup_old_messages():
    while True:
        try: await execute("DELETE FROM messages WHERE date < $1", int(time.time()) - 30 * 86400)
        except Exception: pass
        await asyncio.sleep(6 * 3600)

async def health(request): return web.json_response({"status": "ok"})
async def start_web():
    app = web.Application(); app.router.add_get("/", health); app.router.add_get("/health", health)
    runner = web.AppRunner(app); await runner.setup(); site = web.TCPSite(runner, "0.0.0.0", PORT); await site.start()

async def main():
    await db_init(); await set_commands()
    asyncio.create_task(daily_sub_decrement()); asyncio.create_task(cleanup_old_messages())
    await start_web(); await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())

if __name__ == "__main__":
    asyncio.run(main())

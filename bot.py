# ============================================================
# VOX BOT — Render + Supabase + UptimeRobot
# aiogram 3, PostgreSQL asyncpg, DeepSeek AI
# Trial 24h, быстрый доступ, профиль, админка, игры на двоих
# + Vox Mini App (miniapp.py / miniapp.html)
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
import miniapp
import content
import extras
import pack
from pages import CMD_PAGES, HELP_BUSINESS, INFO_TEXT
import ast
import operator

import aiohttp
import asyncpg
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, Message, CallbackQuery,
    BotCommand, BusinessConnection, BusinessMessagesDeleted,
    LabeledPrice, PreCheckoutQuery, FSInputFile, URLInputFile, WebAppInfo, MenuButtonWebApp, MenuButtonCommands,
)
from aiogram.enums import DiceEmoji, ParseMode, ChatAction
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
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
ADMIN_ID = 1218585792  # Единственный владелец и администратор
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip().strip('"').strip("'")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip().strip('"').strip("'")
PORT = int(os.getenv("PORT", "10000"))
BOT_USERNAME = os.getenv("BOT_USERNAME", "VoxHelper_bot").replace("@", "").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "@fluckwh_666").strip()
BANNER_URL = os.getenv("BANNER_URL", "").strip().strip('"').strip("'")
APP_URL = os.getenv("APP_URL", "").strip().strip('"').strip("'").rstrip("/")

REQUIRE_SUB = True
TRIAL_DAYS = 3
TRIAL_SECONDS = TRIAL_DAYS * 86400
DEEPSEEK_MODEL = "deepseek-chat"
TMP_DIR = "/tmp/vox"
STARTED_AT = time.time()
os.makedirs(TMP_DIR, exist_ok=True)

PLANS = {
    "1d":   ("1 день",    1,      10),
    "1w":   ("1 неделя",  7,      45),
    "1m":   ("1 месяц",   30,     119),
    "3m":   ("3 месяца",  90,     299),
    "6m":   ("6 месяцев", 180,    549),
    "life": ("Навсегда",  36500,  999),
}

print(f"[CHECK] BOT_TOKEN длина={len(BOT_TOKEN)}, двоеточие={':' in BOT_TOKEN}")
print(f"[CHECK] DATABASE_URL есть={bool(DATABASE_URL)}, начало={DATABASE_URL[:15]!r}")
print(f"[CHECK] DEEPSEEK_API_KEY есть={bool(DEEPSEEK_API_KEY)}")
print(f"[CHECK] APP_URL={APP_URL!r}")

if not BOT_TOKEN:
    raise RuntimeError("Нет BOT_TOKEN в Environment")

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
    last_bonus BIGINT DEFAULT 0,
    trial_started_at BIGINT,
    trial_expires_at BIGINT,
    trial_expired_notified INTEGER DEFAULT 0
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
    PRIMARY KEY (connection_id, chat_id, message_id)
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
    if not DATABASE_URL:
        raise RuntimeError("Нет DATABASE_URL в Render Environment")

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    pool = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=20, command_timeout=30, statement_cache_size=0, ssl=ssl_ctx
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
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS stars_balance INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_bonus BIGINT DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS streak INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS trial_expired_notified INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS trial_started_at BIGINT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS trial_expires_at BIGINT",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS connection_id TEXT",
            "UPDATE messages SET connection_id='legacy' WHERE connection_id IS NULL",
            "ALTER TABLE messages ALTER COLUMN connection_id SET NOT NULL",
            "ALTER TABLE messages DROP CONSTRAINT IF EXISTS messages_pkey",
            "ALTER TABLE messages ADD CONSTRAINT messages_pkey PRIMARY KEY (connection_id, chat_id, message_id)",
            "CREATE TABLE IF NOT EXISTS product_events (id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, event_name TEXT NOT NULL, ts BIGINT NOT NULL)",
            "CREATE INDEX IF NOT EXISTS product_events_user_event ON product_events (event_name, user_id)",
            "CREATE TABLE IF NOT EXISTS promo_codes (code TEXT PRIMARY KEY, days INTEGER, max_uses INTEGER, used INTEGER DEFAULT 0, created BIGINT)",
            "CREATE TABLE IF NOT EXISTS promo_claims (code TEXT, user_id BIGINT, ts BIGINT, PRIMARY KEY (code, user_id))",
            "CREATE TABLE IF NOT EXISTS admin_actions (id BIGSERIAL PRIMARY KEY, admin_id BIGINT NOT NULL, action TEXT NOT NULL, target TEXT, details TEXT, ts BIGINT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS marketing_attribution (user_id BIGINT PRIMARY KEY, source TEXT NOT NULL, created_at BIGINT NOT NULL)",
            "CREATE INDEX IF NOT EXISTS marketing_attribution_source ON marketing_attribution (source)",
        ]
        for m in migrations:
            await c.execute(m)

    async with pool.acquire() as c:
        await miniapp.init_db(c)
        await extras.init_db(c)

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

async def log_product_event(uid: int, event_name: str):
    try:
        await execute("INSERT INTO product_events (user_id, event_name, ts) VALUES ($1,$2,$3)", uid, event_name, int(time.time()))
    except Exception as e:
        log.warning("product event %s: %s", event_name, e)

async def record_marketing_source(uid: int, source: str):
    """Сохраняет первый рекламный источник пользователя; повторные старты его не перезаписывают."""
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", source or ""):
        return
    try:
        await execute(
            "INSERT INTO marketing_attribution (user_id, source, created_at) VALUES ($1,$2,$3) ON CONFLICT (user_id) DO NOTHING",
            uid, source, int(time.time()),
        )
    except Exception as e:
        log.warning("marketing attribution: %s", e)

async def get_user(uid):
    return await fetchrow("SELECT * FROM users WHERE user_id=$1", uid)

async def add_user(user: types.User = None, uid: int = None, referrer_id=None) -> bool:
    uid = uid or (user.id if user else None)
    if uid is None: return False
    row = await get_user(uid)
    if row:
        if user:
            await execute("UPDATE users SET username=$1, first_name=$2 WHERE user_id=$3", user.username, user.first_name, uid)
        return False
    now = int(time.time())
    inserted = await fetchrow(
        """INSERT INTO users (user_id, username, first_name, sub_days, referrer_id, joined, banned, stars_balance, last_bonus, trial_started_at, trial_expires_at)
           VALUES ($1,$2,$3,0,$4,$5,0,0,0,$6,$7) ON CONFLICT (user_id) DO NOTHING RETURNING user_id""",
        uid, user.username if user else None, user.first_name if user else None, referrer_id, now, now, now + TRIAL_SECONDS,
    )
    if not inserted:
        if user:
            await execute("UPDATE users SET username=$1, first_name=$2 WHERE user_id=$3", user.username, user.first_name, uid)
        return False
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
    row = await fetchrow("SELECT owner_id, owner_chat_id FROM connections WHERE connection_id=$1 AND enabled=1", connection_id)
    if row: return row["owner_id"], row["owner_chat_id"]
    return None, None

async def sub_ok(owner_id: int) -> bool:
    if not REQUIRE_SUB or owner_id == ADMIN_ID: return True
    row = await get_user(owner_id)
    return bool(row and row["banned"] == 0 and (row["sub_days"] > 0 or (row["trial_expires_at"] and row["trial_expires_at"] > int(time.time()))))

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
    """Ежедневный бонус с серией: каждые 7 дней подряд +1 ⭐ (максимум 6 ⭐)."""
    user = await get_user(uid)
    if not user: return None, 0
    now = int(time.time()); last = user["last_bonus"] or 0
    if now - last < 86400: return False, 0
    streak = ((user["streak"] or 0) + 1) if now - last < 172800 else 1
    amount = 4 + min(streak // 7, 2)
    await execute("UPDATE users SET stars_balance = stars_balance + $1, last_bonus = $2, streak = $3 WHERE user_id = $4", amount, now, streak, uid)
    return True, amount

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

_FFMPEG = None

def ffmpeg_exe():
    global _FFMPEG
    if _FFMPEG is None:
        import shutil
        _FFMPEG = shutil.which("ffmpeg") or ""
        if not _FFMPEG:
            try:
                import imageio_ffmpeg
                _FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception as e:
                log.warning("imageio-ffmpeg: %s", e)
    return _FFMPEG

async def run_ff(args) -> bool:
    run_ff.err = ""
    exe = ffmpeg_exe()
    if not exe:
        run_ff.err = "ffmpeg не найден — добавь imageio-ffmpeg в requirements.txt"; return False
    try:
        proc = await asyncio.create_subprocess_exec(exe, "-y", "-hide_banner", "-loglevel", "error", *args,
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try: _, err = await asyncio.wait_for(proc.communicate(), timeout=120)
        except asyncio.TimeoutError:
            proc.kill(); run_ff.err = "таймаут обработки"; return False
        if proc.returncode != 0:
            lines = (err or b"").decode(errors="ignore").strip().splitlines()
            run_ff.err = lines[-1][:200] if lines else f"код {proc.returncode}"
        return proc.returncode == 0
    except Exception as e:
        run_ff.err = str(e)[:200]; return False
run_ff.err = ""

def tmp(name):
    return os.path.join(TMP_DIR, f"{int(time.time()*1000)}_{random.randint(100,999)}_{name}")

# ==================== UI ====================
async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="menu", description="🏠 Главное меню"),
        BotCommand(command="start", description="🚀 Запустить Vox"),
        BotCommand(command="about", description="📖 Что умеет Vox"),
        BotCommand(command="help", description="📜 Все команды по разделам"),
        BotCommand(command="app", description="📱 Открыть Vox App"),
        BotCommand(command="profile", description="👤 Мой профиль"),
        BotCommand(command="buy", description="💎 Купить подписку"),
        BotCommand(command="ref", description="🤝 Реферальная ссылка"),
        BotCommand(command="ask", description="🎭 Анонимные вопросы"),
        BotCommand(command="top", description="🏆 Топ приглашающих"),
        BotCommand(command="privacy", description="🔒 Приватность и данные"),
    ])
    # Команда админки публикуется только в личном меню владельца.
    try:
        await bot.set_my_commands(
            [BotCommand(command="admin", description="🛡 Панель владельца")],
            scope=types.BotCommandScopeChat(chat_id=ADMIN_ID)
        )
    except Exception as e:
        log.warning("admin command scope: %s", e)
    try: await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception as e: log.warning("menu button: %s", e)

def copy_username_button():
    if CopyTextButton:
        return InlineKeyboardButton(text=f"📋 Скопировать @{BOT_USERNAME}", copy_text=CopyTextButton(text=f"@{BOT_USERNAME}"))
    return InlineKeyboardButton(text=f"📋 @{BOT_USERNAME}", callback_data="copy_fallback")

def btn(text, data=None, style=None, **kw):
    """Кнопка. style: primary (синяя), success (зелёная), danger (красная)."""
    if data: kw["callback_data"] = data
    if style: kw["style"] = style
    return InlineKeyboardButton(text=text, **kw)

async def show(cb: CallbackQuery, text: str, reply_markup=None):
    """Открывает вкладку. Если отредактировать нельзя (та же вкладка, меню с баннером,
    старое сообщение), присылает её заново и убирает старую."""
    msg = cb.message
    photo = getattr(msg, "photo", None)
    fits = len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode("utf-16-le")) // 2 <= 1024
    try:
        if getattr(msg, "text", None) is not None:
            return await msg.edit_text(text, reply_markup=reply_markup)
        if photo and fits:
            return await msg.edit_caption(caption=text, reply_markup=reply_markup)
    except TelegramBadRequest as e:
        reasons = ("message is not modified", "there is no text", "message can't be edited", "message to edit not found")
        if not any(r in str(e).lower() for r in reasons): raise
    if photo and fits:
        await bot.send_photo(msg.chat.id, photo[-1].file_id, caption=text, reply_markup=reply_markup)
    else:
        await bot.send_message(msg.chat.id, text, reply_markup=reply_markup)
    try: await msg.delete()
    except Exception: pass

async def main_menu_text(user: types.User) -> str:
    row = await get_user(user.id)
    days = row["sub_days"] if row else 0
    if user.id == ADMIN_ID: sub = "👑 админ-доступ"
    elif days >= 36500: sub = "♾️ навсегда"
    elif days > 0: sub = f"✅ {days} дн."
    else: sub = "❌ не активна"
    trial_left = max(0, (row["trial_expires_at"] or 0) - int(time.time())) if row else 0
    if days <= 0 and trial_left: sub = f"🎁 пробный период · {_fmt_duration(trial_left)}"
    conn = await fetchrow("SELECT enabled FROM connections WHERE owner_id=$1 ORDER BY enabled DESC LIMIT 1", user.id)
    link = "🟢 подключён" if conn and conn["enabled"] == 1 else "🔴 не подключён"
    return (f"✨ <b>VOX · Главное меню</b>\n\n"
            f"Привет, <b>{html.escape(user.first_name or 'друг')}</b>!\n"
            f"<blockquote>💎 Подписка: <b>{sub}</b>\n🔌 Business: <b>{link}</b></blockquote>\n"
            f"Выбери раздел 👇")

def kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        *([[btn("📱 Открыть Vox App", style="primary", web_app=WebAppInfo(url=f"{APP_URL}/app"))]] if APP_URL else []),
        [btn("⚡ Подключить Vox к профилю", "m_connect", "success")],
        [btn("👤 Профиль", "m_profile"), btn("💎 Подписка", "m_sub")],
        [btn("🎁 Бонус дня", "m_bonus"), btn("🤝 Рефералка", "m_ref")],
        [btn("📜 Команды", "m_cmds"), btn("📖 О боте", "m_info")],
        [btn("🎮 Игры", "m_games"), btn("🤖 AI", "m_ai")],
        [btn("🎭 Анонимки", "m_anon"), btn("🔒 Приватность", "m_privacy")],
        [btn("🆘 Поддержка", "m_support")],
    ])

def kb_back(to="m_root"):
    row = [btn("‹ Назад", to)]
    if to != "m_root": row.append(btn("🏠 Меню", "m_root"))
    return InlineKeyboardMarkup(inline_keyboard=[row])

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
        [InlineKeyboardButton(text="⚡ Быстрый доступ: открыть настройки", url="tg://settings/my-profile")],
        [InlineKeyboardButton(text="✅ Проверить подключение", callback_data="conn_check")],
        [InlineKeyboardButton(text="💎 Купить подписку", callback_data="buy_open")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])

def kb_cmds():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤖 ИИ", callback_data="c_ai"), InlineKeyboardButton(text="✍️ Текст", callback_data="c_text")],
        [InlineKeyboardButton(text="🎮 Игры", callback_data="c_games"), InlineKeyboardButton(text="🎙 Голос", callback_data="c_voice")],
        [InlineKeyboardButton(text="🖼 Медиа", callback_data="c_media"), InlineKeyboardButton(text="🛠 Утилиты", callback_data="c_utils")],
        [InlineKeyboardButton(text="📊 Инфо", callback_data="c_info"), InlineKeyboardButton(text="😄 Веселье", callback_data="c_fun")],
        [InlineKeyboardButton(text="🗂 Личное", callback_data="c_personal"), InlineKeyboardButton(text="🛡 Модерация", callback_data="c_mod")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="c_profile")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])

def kb_plans():
    rows = []
    for key, (title, days, price) in PLANS.items():
        rows.append([InlineKeyboardButton(text=f"{title} — {price} ⭐", callback_data=f"buy_{key}")])
    rows.append([InlineKeyboardButton(text="‹ Назад", callback_data="m_sub")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

# ==================== ПРОФИЛЬ / АДМИНКА ====================
def _fmt_duration(seconds):
    seconds = max(0, int(seconds))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    parts = []
    if days: parts.append(f"{days} дн.")
    if hours: parts.append(f"{hours} ч.")
    if minutes and not days: parts.append(f"{minutes} мин.")
    return " ".join(parts) or "меньше минуты"

def progress_bar(days, total=30):
    if days >= 36500: return "♾️ навсегда"
    filled = max(0, min(10, round((days / total) * 10))) if total else 0
    return "▰" * filled + "▱" * (10 - filled)

async def user_profile_text(uid: int, user: types.User = None):
    row = await get_user(uid)
    if not row and user:
        await add_user(user)
        row = await get_user(uid)
    days = row["sub_days"] if row else 0
    joined = row["joined"] if row else int(time.time())
    ref_count = (await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id=$1", uid))["c"]
    balance = row["stars_balance"] if row else 0
    last_bonus = row["last_bonus"] if row else 0
    conn = await fetchrow("SELECT enabled FROM connections WHERE owner_id=$1 ORDER BY enabled DESC LIMIT 1", uid)
    connected = "✅ подключён" if conn and conn["enabled"] == 1 else "❌ не подключён"
    trial_left = max(0, (row["trial_expires_at"] or 0) - int(time.time())) if row else 0
    trial_active = trial_left > 0 and days <= 0
    sub_status = "👑 админ-доступ" if uid == ADMIN_ID else ("✅ активна" if days > 0 else ("🎁 пробный период" if trial_active else "❌ закончилась"))
    if uid == ADMIN_ID: days_text, bar = "админ-доступ", "👑 безлимит"
    elif days >= 36500: days_text, bar = "навсегда", "♾️ навсегда"
    elif days > 0: days_text, bar = f"{days} дн.", progress_bar(days, 30)
    elif trial_active: days_text, bar = _fmt_duration(trial_left), progress_bar(3, 3)
    else: days_text, bar = f"{days} дн.", progress_bar(days, 30)
    trial_note = "\n🎁 Пробный доступ длится ровно 72 часа с момента запуска." if trial_active else ""
    uname = user.username if user and user.username else (row["username"] if row and row["username"] else "—")
    can_claim = "✅ Доступен" if (int(time.time()) - (last_bonus or 0)) >= 86400 else "⏳ Ждать 24ч"
    return (
        f"👤 <b>Профиль Vox</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"👨‍💻 Username: @{html.escape(uname)}\n"
        f"💎 Подписка: <b>{sub_status}</b>\n"
        f"⏳ Осталось: <b>{days_text}</b>\n"
        f"📊 {bar}{trial_note}\n"
        f"🔌 Business: <b>{connected}</b>\n"
        f"🤝 Приглашено: <b>{ref_count}</b>\n"
        f"⭐ Реферальный баланс: <b>{balance} ⭐</b>\n"
        f"🎁 Бонус: <b>{can_claim}</b>\n"
        f"📅 В боте с: <code>{time.strftime('%d.%m.%Y', time.gmtime(joined))}</code>\n\n"
        f"После пробного периода команды работают только по подписке."
    )

async def count(sql, *args) -> int:
    return (await fetchrow(sql, *args))[0]

async def admin_stats_text():
    day = (int(time.time()) // 86400) * 86400
    paid = "FROM payments WHERE COALESCE(refunded,0)=0"
    total = await count("SELECT COUNT(*) FROM users")
    today = await count("SELECT COUNT(*) FROM users WHERE joined >= $1", day)
    active = await count("SELECT COUNT(*) FROM users WHERE sub_days > 0 OR trial_expires_at > $1", int(time.time()))
    banned = await count("SELECT COUNT(*) FROM users WHERE banned=1")
    conns = await count("SELECT COUNT(*) FROM connections WHERE enabled=1")
    msgs = await count("SELECT COUNT(*) FROM messages")
    pay_today = await count(f"SELECT COUNT(*) {paid} AND date >= $1", day)
    stars_today = await count(f"SELECT COALESCE(SUM(stars),0) {paid} AND date >= $1", day)
    stars_total = await count(f"SELECT COALESCE(SUM(stars),0) {paid}")
    tickets = await count("SELECT COUNT(*) FROM tickets WHERE status='open'")
    return (f"🛠 <b>Панель управления Vox</b>\n\n"
            f"👥 <b>Аудитория</b>\n<blockquote>Всего: <b>{total}</b> · сегодня: <b>+{today}</b>\n"
            f"С подпиской: <b>{active}</b> · в бане: <b>{banned}</b>\n"
            f"Подключений: <b>{conns}</b> · сообщений в кэше: <b>{msgs}</b></blockquote>\n"
            f"💰 <b>Платежи</b>\n<blockquote>Сегодня: <b>{pay_today}</b> на <b>{stars_today} ⭐</b>\n"
            f"За всё время: <b>{stars_total} ⭐</b></blockquote>\n"
            f"🎫 Открытых тикетов: <b>{tickets}</b>\n"
            f"<i>Обновлено в {time.strftime('%H:%M:%S', time.gmtime())} UTC</i>")

async def admin_extended_stats():
    now = int(time.time()); week = now - 7 * 86400; month = now - 30 * 86400
    paid = "FROM payments WHERE COALESCE(refunded,0)=0"
    total = await count("SELECT COUNT(*) FROM users")
    new_week = await count("SELECT COUNT(*) FROM users WHERE joined >= $1", week)
    new_month = await count("SELECT COUNT(*) FROM users WHERE joined >= $1", month)
    buyers = await count(f"SELECT COUNT(DISTINCT user_id) {paid}")
    stars_week = await count(f"SELECT COALESCE(SUM(stars),0) {paid} AND date >= $1", week)
    stars_month = await count(f"SELECT COALESCE(SUM(stars),0) {paid} AND date >= $1", month)
    msgs_day = await count("SELECT COUNT(*) FROM messages WHERE date >= $1", now - 86400)
    refs = await count("SELECT COUNT(*) FROM users WHERE referrer_id IS NOT NULL")
    anon = await count("SELECT COUNT(*) FROM anon_questions")
    conv = buyers * 100 / total if total else 0
    return (f"📈 <b>Подробная статистика</b>\n\n"
            f"<blockquote>Новых за 7 дней: <b>{new_week}</b>\nНовых за 30 дней: <b>{new_month}</b>\n"
            f"Пришли по рефералке: <b>{refs}</b></blockquote>\n"
            f"<blockquote>Покупателей: <b>{buyers}</b> · конверсия <b>{conv:.1f}%</b>\n"
            f"Выручка за 7 дней: <b>{stars_week} ⭐</b>\nВыручка за 30 дней: <b>{stars_month} ⭐</b></blockquote>\n"
            f"<blockquote>Сообщений за сутки: <b>{msgs_day}</b>\nАнонимных вопросов: <b>{anon}</b></blockquote>")

async def admin_tickets_text():
    rows = await fetchall("SELECT ticket_id, user_id, text FROM tickets WHERE status='open' ORDER BY ticket_id LIMIT 10")
    if not rows: return "🎫 <b>Тикеты</b>\n\nОткрытых обращений нет 🎉"
    items = "\n".join(f"<b>#{r['ticket_id']}</b> · <code>{r['user_id']}</code>\n<blockquote>{html.escape((r['text'] or '')[:200])}</blockquote>" for r in rows)
    return f"🎫 <b>Открытые тикеты</b>\n\n{items}\nОтветить: <code>/answer номер текст</code>"

async def admin_system_text():
    t = time.perf_counter(); await fetchrow("SELECT 1"); ping = (time.perf_counter() - t) * 1000
    up = int(time.time() - STARTED_AT)
    mark = lambda ok: "✅" if ok else "❌"
    return (f"⚙️ <b>Состояние системы</b>\n\n"
            f"<blockquote>Аптайм: <b>{up // 86400} д {up % 86400 // 3600} ч {up % 3600 // 60} мин</b>\n"
            f"Ответ базы: <b>{ping:.0f} мс</b></blockquote>\n"
            f"<blockquote>{mark(DEEPSEEK_API_KEY)} DeepSeek\n{mark(APP_URL)} Mini App\n{mark(BANNER_URL)} Баннер\n"
            f"{mark(HAS_PIL)} Картинки (PIL)\n{mark(HAS_YTDLP)} yt-dlp\n{mark(HAS_GTTS)} Озвучка (gTTS)</blockquote>\n"
            f"<i>Проверено в {time.strftime('%H:%M:%S', time.gmtime())} UTC</i>")

def kb_admin_back(data=None):
    rows = [[btn("🔄 Обновить", data)]] if data else []
    rows.append([btn("‹ В панель", "ad:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def admin_funnel_text():
    names = [("user_started", "Запустили бота"), ("account_connected", "Подключили аккаунт"), ("app_opened", "Открыли Vox App"), ("archive_opened", "Открыли архив"), ("archive_event_seen", "Увидели записи архива"), ("event_saved", "Сохранено событий"), ("trial_expired", "Триал закончился"), ("payment_clicked", "Нажали оплату"), ("payment_success", "Оплатили")]
    rows = await fetchall("SELECT event_name, COUNT(DISTINCT user_id) AS users FROM product_events GROUP BY event_name")
    counts = {r["event_name"]: r["users"] for r in rows}
    body = "\n".join(f"{label}: <b>{counts.get(key, 0)}</b>" for key, label in names)
    return "📊 <b>Воронка Vox</b>\n\n" + body + "\n\n<i>Считаются уникальные пользователи. Тексты переписок в аналитику не попадают.</i>"

def kb_admin():
    return InlineKeyboardMarkup(inline_keyboard=[
        [btn("👥 Пользователи", "ad:users:0"), btn("💳 Платежи", "ad:payments:0")],
        [btn("📈 Статистика", "ad:stats"), btn("📊 Воронка", "ad:funnel")],
        [btn("🎫 Тикеты", "ad:tickets")],
        [btn("🎟 Промокоды", "ad:promos"), btn("📋 Журнал", "ad:logs:0")],
        [btn("📣 Рассылка", "ad:broadcast", "primary")],
        [btn("💾 Бэкап", "ad:backup"), btn("⚙️ Система", "ad:system")],
        [btn("🔄 Обновить", "admin_refresh", "success")],
    ])

async def admin_log(admin_id: int, action: str, target: str = "—", details: str = ""):
    await execute("INSERT INTO admin_actions (admin_id, action, target, details, ts) VALUES ($1,$2,$3,$4,$5)",
                  admin_id, action, str(target), details[:1000], int(time.time()))

async def admin_home_text():
    return await admin_stats_text()

async def admin_users_page(page: int = 0):
    page=max(0,page); rows=await fetchall("SELECT user_id, username, first_name, sub_days, banned, trial_expires_at FROM users ORDER BY joined DESC NULLS LAST LIMIT 10 OFFSET $1", page*10)
    lines=[f"👥 <b>Пользователи · страница {page+1}</b>", ""]
    kb=[]
    for r in rows:
        name=(r['first_name'] or r['username'] or 'Без имени')
        status='🚫' if r['banned'] else ('💎' if r['sub_days']>0 else ('🎁' if r['trial_expires_at'] and r['trial_expires_at']>int(time.time()) else '▫️'))
        lines.append(f"{status} <b>{html.escape(str(name)[:28])}</b> · <code>{r['user_id']}</code> · {r['sub_days']} дн.")
        kb.append([InlineKeyboardButton(text=f"{status} {str(name)[:22]} · {r['user_id']}", callback_data=f"ad:user:{r['user_id']}")])
    if not rows: lines.append("Пользователей пока нет.")
    nav=[]
    if page>0: nav.append(InlineKeyboardButton(text="‹ Назад", callback_data=f"ad:users:{page-1}"))
    if len(rows)==10: nav.append(InlineKeyboardButton(text="Дальше ›", callback_data=f"ad:users:{page+1}"))
    if nav: kb.append(nav)
    kb += [[InlineKeyboardButton(text="🔎 Найти по ID", callback_data="ad:finduser" )],[InlineKeyboardButton(text="‹ В меню", callback_data="ad:home")]]
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb)

async def admin_user_card(uid: int):
    r=await fetchrow("SELECT * FROM users WHERE user_id=$1",uid)
    if not r: return "Пользователь не найден.", InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="‹ К пользователям",callback_data="ad:users:0")]])
    name=html.escape(r['first_name'] or '—'); uname='@'+html.escape(r['username']) if r['username'] else '—'
    text=(f"👤 <b>Пользователь</b>\n\nID: <code>{uid}</code>\nИмя: {name}\nUsername: {uname}\n"
          f"Подписка: <b>{r['sub_days']} дн.</b>\nПробный период: <b>{_fmt_duration(max(0,(r['trial_expires_at'] or 0)-int(time.time()))) if r['trial_expires_at'] and r['trial_expires_at']>int(time.time()) else 'не активен'}</b>\nБлокировка: {'🚫 Да' if r['banned'] else '✅ Нет'}\n"
          f"Баланс: {r['stars_balance']} ⭐")
    toggle="Разблокировать" if r['banned'] else "Заблокировать"
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Выдать дни",callback_data=f"ad:give:{uid}"),InlineKeyboardButton(text="➖ Снять дни",callback_data=f"ad:take:{uid}")],
        [InlineKeyboardButton(text=f"🚫 {toggle}",callback_data=f"ad:ban:{uid}")],
        [InlineKeyboardButton(text="‹ К пользователям",callback_data="ad:users:0"),InlineKeyboardButton(text="🏠 Панель",callback_data="ad:home")],
    ])
    return text,kb

async def admin_payments_page(page: int = 0):
    rows=await fetchall("SELECT charge_id,user_id,plan,stars,date,COALESCE(refunded,0) refunded, left(md5(charge_id),16) ref FROM payments ORDER BY date DESC LIMIT 10 OFFSET $1",max(0,page)*10)
    lines=[f"💳 <b>Платежи · страница {page+1}</b>",""]; kb=[]
    for r in rows:
        dt=time.strftime('%d.%m.%Y %H:%M',time.gmtime(r['date'] or 0)); state='↩️ Возврат' if r['refunded'] else '✅ Оплачен'
        lines.append(f"{state} · <b>{r['stars']} ⭐</b> · ID <code>{r['user_id']}</code>\n{html.escape(str(r['plan']))} · {dt}\n<code>{html.escape(r['charge_id'])}</code>")
        if not r['refunded']: kb.append([InlineKeyboardButton(text=f"↩️ Вернуть {r['stars']} ⭐ · {r['user_id']}",callback_data=f"ad:refund:{r['ref']}")])
    if not rows: lines.append("Платежей пока нет.")
    nav=[]
    if page>0: nav.append(InlineKeyboardButton(text="‹ Назад",callback_data=f"ad:payments:{page-1}"))
    if len(rows)==10: nav.append(InlineKeyboardButton(text="Дальше ›",callback_data=f"ad:payments:{page+1}"))
    if nav: kb.append(nav)
    kb.append([InlineKeyboardButton(text="‹ В меню",callback_data="ad:home")])
    return "\n\n".join(lines),InlineKeyboardMarkup(inline_keyboard=kb)

async def admin_promos_page():
    rows=await fetchall("SELECT code,days,max_uses,used,created FROM promo_codes ORDER BY created DESC LIMIT 30")
    lines=["🎟 <b>Промокоды</b>",""]; kb=[]
    for r in rows:
        lines.append(f"<code>{html.escape(r['code'])}</code> — {r['days']} дн. · {r['used']}/{r['max_uses']} использовано")
        kb.append([InlineKeyboardButton(text=f"🗑 Удалить {r['code']}",callback_data=f"ad:delpromo:{r['code']}")])
    if not rows: lines.append("Промокодов пока нет.")
    kb.insert(0,[InlineKeyboardButton(text="➕ Создать промокод",callback_data="ad:newpromo")])
    kb.append([InlineKeyboardButton(text="‹ В меню",callback_data="ad:home")])
    return "\n".join(lines),InlineKeyboardMarkup(inline_keyboard=kb)

async def admin_logs_page(page: int = 0):
    rows=await fetchall("SELECT action,target,details,ts FROM admin_actions ORDER BY id DESC LIMIT 12 OFFSET $1",max(0,page)*12)
    lines=[f"📋 <b>Журнал действий · страница {page+1}</b>",""]
    for r in rows:
        dt=time.strftime('%d.%m %H:%M',time.gmtime(r['ts'] or 0))
        lines.append(f"<b>{html.escape(r['action'])}</b> · {html.escape(str(r['target']))} · {dt}\n{html.escape(r['details'] or '')}")
    if not rows: lines.append("Записей пока нет. Новые действия из панели будут сохраняться здесь.")
    kb=[]; nav=[]
    if page>0: nav.append(InlineKeyboardButton(text="‹ Назад",callback_data=f"ad:logs:{page-1}"))
    if len(rows)==12: nav.append(InlineKeyboardButton(text="Дальше ›",callback_data=f"ad:logs:{page+1}"))
    if nav: kb.append(nav)
    kb.append([InlineKeyboardButton(text="‹ В меню",callback_data="ad:home")])
    return "\n\n".join(lines),InlineKeyboardMarkup(inline_keyboard=kb)

# ==================== ПРОМО-ССЫЛКИ (бесплатные дни для первых N) ====================
async def claim_promo(uid: int, code: str) -> str:
    """Активация ссылки FREE_xxx: один раз на человека, лимит по числу мест."""
    async with pool.acquire() as c:
        async with c.transaction():
            promo = await c.fetchrow("SELECT days, max_uses, used FROM promo_codes WHERE code=$1 FOR UPDATE", code)
            if not promo:
                return "❌ Эта ссылка не работает."
            if await c.fetchval("SELECT 1 FROM promo_claims WHERE code=$1 AND user_id=$2", code, uid):
                return "ℹ️ Ты уже активировал эту ссылку."
            if promo["used"] >= promo["max_uses"]:
                return "😔 Бесплатные места по этой ссылке уже закончились."
            await c.execute("INSERT INTO promo_claims (code, user_id, ts) VALUES ($1,$2,$3)", code, uid, int(time.time()))
            await c.execute("UPDATE promo_codes SET used=used+1 WHERE code=$1", code)
            await c.execute("UPDATE users SET sub_days=sub_days+$1 WHERE user_id=$2", promo["days"], uid)
            return f"🎁 Тебе начислено <b>{promo['days']} дн.</b> подписки. Приятного пользования!"

@dp.message(Command("promo"))
async def cmd_promo(message: Message):
    if message.from_user.id != ADMIN_ID: return
    try:
        parts = message.text.split()
        days, uses = int(parts[1]), int(parts[2])
        if days < 1 or uses < 1: raise ValueError
    except Exception:
        return await message.answer("Формат: /promo дни места\nПример: <code>/promo 7 10</code> — первые 10 человек получат по 7 дней")
    code = "FREE_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    await execute("INSERT INTO promo_codes (code, days, max_uses, used, created) VALUES ($1,$2,$3,0,$4)", code, days, uses, int(time.time()))
    await message.answer(f"✅ Ссылка создана: {days} дн. для первых {uses} человек\n\nhttps://t.me/{BOT_USERNAME}?start={code}")

@dp.message(Command("funnel"))
async def cmd_funnel(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    names = ["user_started", "account_connected", "app_opened", "archive_opened", "archive_event_seen", "event_saved", "trial_expired", "payment_clicked", "payment_success"]
    rows = await fetchall("SELECT event_name, COUNT(DISTINCT user_id) AS users FROM product_events GROUP BY event_name")
    counts = {r["event_name"]: r["users"] for r in rows}
    body = "\n".join(f"• {name}: <b>{counts.get(name, 0)}</b>" for name in names)
    await message.answer("📊 <b>Воронка Vox</b>\n\n" + body + "\n\nУчитываются уникальные пользователи. Содержимое переписок не собирается в аналитике.")

@dp.message(Command("marketing"))
async def cmd_marketing(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    rows = await fetchall(
        """SELECT a.source, COUNT(*) AS starts,
                  COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM connections c WHERE c.owner_id=a.user_id AND c.enabled=1)) AS connected,
                  COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM payments p WHERE p.user_id=a.user_id AND p.refunded=0)) AS buyers
           FROM marketing_attribution a GROUP BY a.source ORDER BY starts DESC"""
    )
    body = "\n".join(
        f"• <b>{html.escape(r['source'])}</b>: запуски {r['starts']} · подключили {r['connected']} · оплатили {r['buyers']}"
        for r in rows
    ) or "Пока нет переходов с рекламными метками."
    links = "\n".join(
        f"{name}: https://t.me/{BOT_USERNAME}?start=src_{slug}"
        for slug, name in [("tiktok", "TikTok"), ("tgchat", "Рекламные чаты"), ("channel", "Telegram-канал"), ("review", "Обзор"), ("shorts", "YouTube Shorts")]
    )
    await message.answer("📣 <b>Маркетинг Vox</b>\n\n" + body + "\n\n<b>Ссылки для рекламы:</b>\n" + links)


@dp.message(Command("promos"))
async def cmd_promos(message: Message):
    if message.from_user.id != ADMIN_ID: return
    rows = await fetchall("SELECT code, days, max_uses, used FROM promo_codes ORDER BY created DESC LIMIT 15")
    if not rows: return await message.answer("Промо-ссылок пока нет. Создать: <code>/promo 7 10</code>")
    await message.answer("🎟 <b>Промо-ссылки</b>\n\n" + "\n".join(
        f"<code>{r['code']}</code> — {r['days']} дн., занято {r['used']}/{r['max_uses']}" for r in rows))

@dp.message(Command("promodel"))
async def cmd_promodel(message: Message):
    if message.from_user.id != ADMIN_ID: return
    parts = message.text.split()
    if len(parts) < 2: return await message.answer("Формат: /promodel КОД")
    await execute("DELETE FROM promo_codes WHERE code=$1", parts[1])
    await message.answer("🗑 Ссылка отключена.")

# ==================== START / MENU ====================
@dp.message(CommandStart())
async def cmd_start(message: Message):
    existed = await get_user(message.from_user.id)
    args = (message.text or "").split()
    clear_wait(message.from_user.id)
    if len(args) > 1 and args[1].startswith("ask_"):
        return await start_anon_ask(message, args[1][4:])
    ref = None
    if len(args) > 1 and args[1].isdigit():
        ref = int(args[1])
        if ref == message.from_user.id: ref = None
    if len(args) > 1 and args[1].startswith("FREE_"):
        await add_user(message.from_user)
        await message.answer(await claim_promo(message.from_user.id, args[1]))
    if len(args) > 1 and args[1].startswith("src_"):
        await record_marketing_source(message.from_user.id, args[1][4:])
    bonus = await add_user(message.from_user, referrer_id=ref)
    await log_product_event(message.from_user.id, "user_started")
    trial_row = await get_user(message.from_user.id)
    trial_active = bool(trial_row and trial_row["trial_expires_at"] and trial_row["trial_expires_at"] > int(time.time()))
    hello_bonus = f"🎁 Твой пробный доступ активен ещё <b>{_fmt_duration(trial_row['trial_expires_at'] - int(time.time()))}</b> (всего 72 часа с первого запуска).\n\n" if trial_active else ""
    if bonus and ref:
        await message.answer("🎉 Ты пришёл по приглашению! Вам обоим +1 день подписки.")
        try: await bot.send_message(ref, "🎉 По твоей ссылке зашёл новый пользователь! +1 день.")
        except Exception: pass
    caption = (
        f"👋 <b>Добро пожаловать в Vox</b>\n\n"
        f"Vox — помощник для Telegram Business:\n"
        f"<blockquote>🗑 ловит удалённые сообщения\n"
        f"✏️ показывает изменения\n"
        f"🤖 отвечает через AI\n"
        f"🎮 игры, стиль и медиа в чатах</blockquote>\n"
        f"{hello_bonus}Начни с кнопки <b>«Подключить Vox к профилю»</b>.\n\n📱 Приложение с архивом — кнопка <b>«Меню»</b> слева от поля ввода."
    )
    if BANNER_URL:
        try:
            await message.answer_photo(BANNER_URL, caption=caption, reply_markup=kb_main())
            return
        except Exception as e: log.warning("banner send failed: %s", e)
    await message.answer(caption, reply_markup=kb_main())

@dp.message(Command("menu"))
async def cmd_menu(message: Message):
    clear_wait(message.from_user.id)
    await add_user(message.from_user)
    await message.answer(await main_menu_text(message.from_user), reply_markup=kb_main())

@dp.message(Command("app"))
async def cmd_app(message: Message):
    if not APP_URL: return await message.answer("📱 Приложение ещё не настроено.")
    await message.answer("📱 <b>Vox App</b> — архив удалённых и изменённых сообщений, поиск, статистика и профиль.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📱 Открыть Vox App", web_app=WebAppInfo(url=f"{APP_URL}/app"))]]))

@dp.message(Command("about"))
async def cmd_about(message: Message):
    await message.answer(INFO_TEXT, reply_markup=kb_back())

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
    await message.answer(f"🤝 <b>Твоя реферальная ссылка</b>\n\n<code>{link}</code>\n\nЗа друга: <b>+1 день тебе и другу</b>. За его покупку: <b>+10% звёзд на баланс</b>.")

@dp.callback_query(F.data == "copy_fallback")
async def cb_copy_fallback(cb: CallbackQuery):
    await cb.answer(f"Скопируй вручную: @{BOT_USERNAME}", show_alert=True)

@dp.callback_query(F.data.startswith("c_"))
async def cb_cmds(cb: CallbackQuery):
    await show(cb, CMD_PAGES.get(cb.data[2:], "Пусто"), reply_markup=kb_back("m_cmds"))
    await cb.answer()

@dp.callback_query(F.data.startswith("m_"))
async def cb_menu(cb: CallbackQuery):
    act = cb.data[2:]; uid = cb.from_user.id
    await add_user(cb.from_user)
    clear_wait(uid)  # ушли в меню: больше не ждём текст тикета или ответа
    if act == "root": await show(cb, await main_menu_text(cb.from_user), reply_markup=kb_main())
    elif act == "bonus":
        success, amount = await claim_daily_bonus(uid)
        if success:
            await show(cb, f"🎁 <b>Бонус получен!</b>\n\nНачислено <b>{amount} ⭐</b> на баланс.\n🔥 Серия: <b>{(await get_user(uid))['streak']} дн.</b> (приходи каждый день!)", reply_markup=kb_back("m_root"))
            await cb.answer(f"+{amount} ⭐")
        else: await cb.answer("❌ Бонус уже получен сегодня. Приходи завтра!", show_alert=True)
    elif act == "connect":
        await show(cb, 
            f"⚡ <b>Как подключить Vox</b>\n\n"
            f"1️⃣ Нажми «Скопировать @{BOT_USERNAME}»\n"
            f"2️⃣ Нажми «Быстрый доступ» — откроются Настройки\n"
            f"3️⃣ Там: <b>Изменить профиль → Автоматизация чатов</b>\n"
            f"4️⃣ Вставь юзернейм бота и включи <b>все права</b>\n\n"
            f"Как подключишь, я напишу сюда ✅\n\n⚠️ Нужен Telegram Premium.",
            reply_markup=kb_connect()
        )
    elif act == "profile": await show(cb, await user_profile_text(uid, cb.from_user), reply_markup=kb_profile())
    elif act == "info":
        await show(cb, INFO_TEXT, reply_markup=kb_back())
    elif act == "cmds": await show(cb, "📜 <b>Команды Vox</b>\nВыбери раздел:", reply_markup=kb_cmds())
    elif act == "games": await show(cb, CMD_PAGES["games"], reply_markup=kb_back())
    elif act == "ai": await show(cb, CMD_PAGES["ai"], reply_markup=kb_back())
    elif act == "sub":
        row = await get_user(uid); days = row["sub_days"] if row else 0
        if uid == ADMIN_ID: status = "💎 <b>Админ-доступ активен</b>"
        elif days > 0: status = f"💎 Подписка активна. Осталось: <b>{days} дн.</b>"
        else: status = "💎 Подписка <b>неактивна</b>"
        await show(cb, 
            f"{status}\n\n🎁 Новым пользователям — <b>3 дня (72 часа) пробного доступа</b>.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🛒 Купить за ⭐", callback_data="buy_open")],
                [InlineKeyboardButton(text="🤝 Пригласить друга (+1 день)", callback_data="m_ref")],
                [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
            ])
        )
    elif act == "ref":
        link = f"https://t.me/{BOT_USERNAME}?start={uid}"
        row = await fetchrow("SELECT COUNT(*) c FROM users WHERE referrer_id=$1", uid)
        await show(cb, 
            f"🤝 <b>Реферальная программа</b>\n\n"
            f"Твоя ссылка:\n<code>{link}</code>\n\n"
            f"Приглашено: <b>{row['c']}</b>\n"
            f"Награда: <b>+1 день тебе и другу</b>. За покупку друга: <b>+10% звёзд на баланс</b>.",
            reply_markup=kb_back()
        )
    elif act == "anon":
        await show(cb, await anon_info(uid), reply_markup=kb_back())
    elif act == "privacy":
        await show(cb, PRIVACY_TEXT, reply_markup=kb_privacy())
    elif act == "support":
        await show(cb, 
            f"🆘 <b>Поддержка Vox</b>\n\nОпиши проблему, создам тикет.\nСрочно: {ADMIN_USERNAME}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎫 Новый тикет", callback_data="t_new")],
                [InlineKeyboardButton(text="📁 Мои тикеты", callback_data="t_my")],
                [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
            ])
        )
    await cb.answer()

@dp.callback_query(F.data == "conn_check")
async def cb_conn_check(cb: CallbackQuery):
    row = await fetchrow("SELECT enabled FROM connections WHERE owner_id=$1 ORDER BY enabled DESC LIMIT 1", cb.from_user.id)
    if row and row["enabled"] == 1:
        txt = "✅ Vox подключён и готов. Напиши .ping в личном чате." if await sub_ok(cb.from_user.id) else "✅ Vox подключён, но доступ закончился. Продли подписку: /buy"
    else:
        txt = f"❌ Не подключён.\nНастройки → Изменить профиль → Автоматизация чатов → @{BOT_USERNAME}"
    await cb.answer(txt, show_alert=True)

# ==================== ОПЛАТА STARS ====================
@dp.message(Command("buy"))
async def cmd_buy(message: Message):
    await add_user(message.from_user)
    await message.answer("🛒 <b>Выбери тариф Vox</b>\nОплата — Telegram Stars ⭐", reply_markup=kb_plans())

@dp.callback_query(F.data == "buy_open")
async def cb_buy_open(cb: CallbackQuery):
    await show(cb, "🛒 <b>Выбери тариф Vox</b>\nОплата — Telegram Stars ⭐", reply_markup=kb_plans())
    await cb.answer()

@dp.callback_query(F.data.startswith("buy_"))
async def cb_buy_plan(cb: CallbackQuery):
    await log_product_event(cb.from_user.id, "payment_clicked")
    key = cb.data[4:]
    if key not in PLANS: return await cb.answer()
    title, days, price = PLANS[key]
    user = await get_user(cb.from_user.id); balance = user["stars_balance"] if user else 0
    if balance >= price:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"✅ Списать {price} ⭐ с баланса", callback_data=f"pay_balance_{key}")],
            [InlineKeyboardButton(text="💳 Оплатить картой (Stars)", callback_data=f"pay_stars_{key}")],
            [InlineKeyboardButton(text="‹ Назад", callback_data="m_sub")],
        ])
        await show(cb, 
            f"🛒 <b>Тариф: {title}</b>\n\nЦена: <b>{price} ⭐</b>\nТвой баланс: <b>{balance} ⭐</b> (хватает!)\n\nВыбери способ оплаты:",
            reply_markup=kb
        )
    else:
        await cb.answer()
        await bot.send_invoice(
            chat_id=cb.from_user.id, title=f"Подписка Vox — {title}", description=f"Доступ на {days} дн.",
            payload=f"plan:{key}", currency="XTR", prices=[LabeledPrice(label=title, amount=price)],
            start_parameter="vox-sub",
        )

@dp.callback_query(F.data.startswith("pay_balance_"))
async def cb_pay_balance(cb: CallbackQuery):
    key = cb.data[12:]
    if key not in PLANS: return await cb.answer()
    title, days, price = PLANS[key]
    charged = await fetchrow("UPDATE users SET stars_balance = stars_balance - $1, sub_days = sub_days + $2 WHERE user_id = $3 AND stars_balance >= $1 RETURNING user_id", price, days, cb.from_user.id)
    if not charged: return await cb.answer("❌ Недостаточно звёзд на балансе!", show_alert=True)
    await log_product_event(cb.from_user.id, "payment_success")
    await show(cb, f"✅ <b>Оплачено с баланса!</b>\n\nТариф: <b>{title}</b>\nНачислено: <b>+{days} дн.</b>\nСписано: <b>{price} ⭐</b>", reply_markup=kb_connect())
    await cb.answer()

@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery): await bot.answer_pre_checkout_query(q.id, ok=True)

@dp.message(F.successful_payment)
async def on_paid(message: Message):
    sp = message.successful_payment
    key = sp.invoice_payload.split("plan:", 1)[-1]
    if key not in PLANS: return
    title, days, price = PLANS[key]
    await add_user(message.from_user)
    async with pool.acquire() as conn:
        async with conn.transaction():
            payment_row = await conn.fetchrow(
                "INSERT INTO payments (charge_id, user_id, plan, stars, date, refunded) VALUES ($1,$2,$3,$4,$5,0) ON CONFLICT (charge_id) DO NOTHING RETURNING charge_id",
                sp.telegram_payment_charge_id, message.from_user.id, key, price, int(time.time()),
            )
            if payment_row:
                await conn.execute("UPDATE users SET sub_days=sub_days+$1 WHERE user_id=$2", days, message.from_user.id)
    if not payment_row:
        return await message.answer("ℹ️ Этот платёж уже был обработан.")
    await log_product_event(message.from_user.id, "payment_success")
    buyer = await get_user(message.from_user.id)
    if buyer and buyer["referrer_id"]:
        ref_id = buyer["referrer_id"]; bonus_stars = max(1, int(price * 0.1))
        await execute("UPDATE users SET stars_balance = stars_balance + $1 WHERE user_id = $2", bonus_stars, ref_id)
        try: await bot.send_message(ref_id, f"🎉 Твой друг купил подписку! Тебе начислено <b>{bonus_stars} ⭐</b>.\nВсего на балансе: <b>{(await get_user(ref_id))['stars_balance']} ⭐</b>")
        except Exception: pass
    row = await get_user(message.from_user.id)
    await message.answer(f"✅ <b>Оплата прошла!</b>\n\nТариф: <b>{title}</b>\nНачислено: <b>+{days} дн.</b>\nВсего дней: <b>{row['sub_days']}</b>", reply_markup=kb_connect())
    try: await bot.send_message(ADMIN_ID, f"💰 <b>Новая оплата</b>\n\n⭐ {price} Stars\nТариф: {title}\nUser: <code>{message.from_user.id}</code> @{message.from_user.username}\ncharge_id: <code>{sp.telegram_payment_charge_id}</code>")
    except Exception: pass

@dp.callback_query(F.data.startswith("pay_stars_"))
async def cb_pay_stars(cb: CallbackQuery):
    key = cb.data[10:]
    if key not in PLANS: return await cb.answer()
    title, days, price = PLANS[key]
    await cb.answer()
    await bot.send_invoice(chat_id=cb.from_user.id, title=f"Подписка Vox — {title}", description=f"Доступ на {days} дн.", payload=f"plan:{key}", currency="XTR", prices=[LabeledPrice(label=title, amount=price)], start_parameter="vox-sub")

# ==================== ТИКЕТЫ ====================
awaiting_ticket = set()

@dp.callback_query(F.data == "t_new")
async def cb_ticket_new(cb: CallbackQuery):
    awaiting_ticket.add(cb.from_user.id)
    await show(cb, "✍️ Напиши описание проблемы.\nОтмена — /menu", reply_markup=kb_back("m_support"))
    await cb.answer()

@dp.callback_query(F.data == "t_my")
async def cb_ticket_my(cb: CallbackQuery):
    rows = await fetchall("SELECT * FROM tickets WHERE user_id=$1 ORDER BY ticket_id DESC LIMIT 10", cb.from_user.id)
    txt = "📁 <b>Мои тикеты</b>\n\n" + "\n".join(f"#{r['ticket_id']} — {'🟢 открыт' if r['status']=='open' else '⚪️ закрыт'}\n<i>{html.escape((r['text'] or '')[:70])}</i>" for r in rows) if rows else "📁 У тебя пока нет тикетов."
    await show(cb, txt, reply_markup=kb_back("m_support"))
    await cb.answer()

@dp.message(lambda m: m.from_user and m.from_user.id in awaiting_ticket and not (m.text or "").startswith("/"))
async def on_ticket_text(message: Message):
    if message.text and message.text.startswith("/"):
        awaiting_ticket.discard(message.from_user.id); return
    awaiting_ticket.discard(message.from_user.id)
    text = message.text or message.caption or "(медиа)"
    row = await fetchrow("INSERT INTO tickets (user_id, topic, text, date) VALUES ($1,$2,$3,$4) RETURNING ticket_id", message.from_user.id, "general", text, int(time.time()))
    tid = row["ticket_id"]
    await message.answer(f"✅ Тикет <b>#{tid}</b> создан.", reply_markup=kb_back("m_support"))
    try:
        u = message.from_user
        await bot.send_message(ADMIN_ID, f"🎫 <b>Новый тикет #{tid}</b>\n\nОт: {html.escape(u.full_name or '')} @{u.username or '—'}\nID: <code>{u.id}</code>\n\n{html.escape(text)}\n\nОтветить: <code>/answer {tid} текст</code>")
    except Exception: pass

# ==================== АДМИН ====================
@dp.message(Command("admin"))
async def cmd_admin(message: Message):
    if message.from_user.id != ADMIN_ID: return
    awaiting_admin_action.pop(message.from_user.id, None)
    await message.answer(await admin_stats_text(), reply_markup=kb_admin())

@dp.callback_query(F.data == "admin_refresh")
async def cb_admin_refresh(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет доступа", show_alert=True)
    await show(cb, await admin_stats_text(), reply_markup=kb_admin())
    await cb.answer("Обновлено")

# Интерактивные действия админ-панели (ввод следующего сообщения)
awaiting_admin_action = {}
pending_broadcast = {}   # admin_id -> (chat_id, message_id)
background_tasks = set()

async def run_broadcast(from_chat: int, message_id: int):
    rows = await fetchall("SELECT user_id FROM users WHERE COALESCE(banned,0)=0")
    ok = fail = 0
    for r in rows:
        try:
            try: await bot.copy_message(r["user_id"], from_chat, message_id)
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
                await bot.copy_message(r["user_id"], from_chat, message_id)
            ok += 1
        except Exception: fail += 1
        await asyncio.sleep(0.05)
    await bot.send_message(ADMIN_ID, f"📣 <b>Рассылка завершена</b>\nДоставлено: <b>{ok}</b> · ошибок: <b>{fail}</b>")

@dp.callback_query(F.data.startswith("ad:"))
async def cb_admin_panel(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID: return await cb.answer("Нет доступа", show_alert=True)
    parts=cb.data.split(":"); act=parts[1]
    awaiting_admin_action.pop(cb.from_user.id, None)  # «Отмена» и переходы сбрасывают ожидание ввода
    try:
        if act!="bcsend": pending_broadcast.pop(cb.from_user.id, None)
        if act=="home":
            await show(cb, await admin_home_text(),reply_markup=kb_admin())
        elif act=="users":
            t,k=await admin_users_page(int(parts[2])); await show(cb, t,reply_markup=k)
        elif act=="user":
            t,k=await admin_user_card(int(parts[2])); await show(cb, t,reply_markup=k)
        elif act=="payments":
            t,k=await admin_payments_page(int(parts[2])); await show(cb, t,reply_markup=k)
        elif act=="promos":
            t,k=await admin_promos_page(); await show(cb, t,reply_markup=k)
        elif act=="logs":
            t,k=await admin_logs_page(int(parts[2])); await show(cb, t,reply_markup=k)
        elif act=="stats":
            await show(cb, await admin_extended_stats(), reply_markup=kb_admin_back("ad:stats"))
        elif act=="funnel":
            await show(cb, await admin_funnel_text(), reply_markup=kb_admin_back("ad:funnel"))
        elif act=="tickets":
            await show(cb, await admin_tickets_text(), reply_markup=kb_admin_back("ad:tickets"))
        elif act=="system":
            await show(cb, await admin_system_text(), reply_markup=kb_admin_back("ad:system"))
        elif act=="backup":
            await cb.answer("Делаю копию базы…")
            try: await send_backup(manual=True)
            except Exception as e:
                log.exception("admin backup failed: %s",e)
                await bot.send_message(ADMIN_ID, f"❌ Бэкап не получился: {html.escape(str(e))[:300]}")
            return
        elif act=="broadcast":
            pending_broadcast.pop(cb.from_user.id, None)
            awaiting_admin_action[cb.from_user.id]="broadcast"
            await show(cb, "📣 <b>Рассылка</b>\n\nПришли сообщение (текст, фото или видео). Перед отправкой покажу предпросмотр.",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[btn("Отмена","ad:home","danger")]]))
        elif act=="bcsend":
            data=pending_broadcast.pop(cb.from_user.id, None)
            if not data: return await cb.answer("Эта рассылка уже отправлена или отменена",show_alert=True)
            task=asyncio.create_task(run_broadcast(*data)); background_tasks.add(task); task.add_done_callback(background_tasks.discard)
            await show(cb, "🚀 Рассылка запущена. Когда закончу, пришлю отчёт.",reply_markup=kb_admin_back())
        elif act=="newpromo":
            awaiting_admin_action[cb.from_user.id]="promo"
            await show(cb, "🎟 <b>Создание промокода</b>\nОтправь одним сообщением: <code>дни количество_активаций</code>\nНапример: <code>7 50</code>",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена",callback_data="ad:promos")]]))
        elif act=="finduser":
            awaiting_admin_action[cb.from_user.id]="finduser"
            await show(cb, "🔎 Отправь Telegram ID пользователя.",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена",callback_data="ad:users:0")]]))
        elif act in ("give","take"):
            uid=int(parts[2]); awaiting_admin_action[cb.from_user.id]=f"{act}:{uid}"
            await show(cb, ("➕ Сколько дней выдать?" if act=="give" else "➖ Сколько дней снять?")+f"\nПользователь: <code>{uid}</code>",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Отмена",callback_data=f"ad:user:{uid}")]]))
        elif act=="ban":
            uid=int(parts[2]); r=await fetchrow("SELECT banned FROM users WHERE user_id=$1",uid)
            if not r: return await cb.answer("Пользователь не найден",show_alert=True)
            new=0 if r['banned'] else 1
            await execute("UPDATE users SET banned=$1 WHERE user_id=$2",new,uid)
            await admin_log(cb.from_user.id,"Разблокировка" if not new else "Блокировка",uid,"Из карточки пользователя")
            t,k=await admin_user_card(uid); await show(cb, t,reply_markup=k)
        elif act=="delpromo":
            code=parts[2]; await execute("DELETE FROM promo_codes WHERE code=$1",code)
            await admin_log(cb.from_user.id,"Удаление промокода",code,"Промокод удалён из панели")
            t,k=await admin_promos_page(); await show(cb, t,reply_markup=k)
        elif act=="refund":
            r=await fetchrow("SELECT charge_id,user_id,stars,refunded FROM payments WHERE left(md5(charge_id),16)=$1",parts[2])
            if not r: return await cb.answer("Платёж не найден",show_alert=True)
            charge=r['charge_id']
            if r['refunded']: return await cb.answer("Уже возвращён",show_alert=True)
            try:
                await bot.refund_star_payment(user_id=int(r['user_id']),telegram_payment_charge_id=charge)
                await execute("UPDATE payments SET refunded=1 WHERE charge_id=$1",charge)
                await admin_log(cb.from_user.id,"Возврат платежа",r['user_id'],f"{r['stars']} Stars · {charge}")
                await cb.answer("Звёзды возвращены")
            except Exception as e:
                await cb.answer("Не удалось вернуть платёж",show_alert=True)
                log.exception("admin refund failed: %s",e)
            t,k=await admin_payments_page(0); await show(cb, t,reply_markup=k)
    except Exception as e:
        log.exception("admin panel action failed: %s",e)
        await cb.answer("Ошибка. Проверь журнал сервера.",show_alert=True)
    else:
        if not cb.data.startswith("ad:refund:"): await cb.answer()

@dp.message(lambda m: m.from_user and m.from_user.id == ADMIN_ID and m.from_user.id in awaiting_admin_action and not (m.text or "").startswith("/"))
async def on_admin_panel_input(message: Message):
    action=awaiting_admin_action.pop(message.from_user.id,None)
    raw=(message.text or "").strip()
    if not action: return
    try:
        if action=="broadcast":
            pending_broadcast[message.from_user.id]=(message.chat.id, message.message_id)
            await bot.copy_message(message.chat.id, message.chat.id, message.message_id)
            total=await count("SELECT COUNT(*) FROM users WHERE COALESCE(banned,0)=0")
            await message.answer(f"👆 Предпросмотр. Отправить <b>{total}</b> пользователям?",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[btn("✅ Отправить","ad:bcsend","success"),btn("✖️ Отмена","ad:home","danger")]]))
        elif action=="promo":
            bits=raw.split(); days,uses=int(bits[0]),int(bits[1])
            if len(bits)!=2 or days<1 or uses<1 or days>36500 or uses>100000: raise ValueError
            code="FREE_"+"".join(secrets.choice(string.ascii_uppercase+string.digits) for _ in range(8))
            await execute("INSERT INTO promo_codes (code,days,max_uses,used,created) VALUES ($1,$2,$3,0,$4)",code,days,uses,int(time.time()))
            link=f"https://t.me/{BOT_USERNAME}?start={code}"
            await admin_log(message.from_user.id,"Создание промокода",code,f"{days} дней · лимит {uses}")
            await message.answer(f"✅ <b>Промокод создан</b>\n{days} дн. · {uses} активаций\n<code>{link}</code>",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🎟 К промокодам",callback_data="ad:promos")],[InlineKeyboardButton(text="🏠 Панель",callback_data="ad:home")]]))
        elif action=="finduser":
            uid=int(raw)
            t,k=await admin_user_card(uid); await message.answer(t,reply_markup=k)
        elif action.startswith("give:") or action.startswith("take:"):
            kind,uid_s=action.split(":"); uid=int(uid_s); days=int(raw)
            if days<1 or days>36500: raise ValueError
            if kind=="give":
                await add_user(uid=uid); await execute("UPDATE users SET sub_days=sub_days+$1 WHERE user_id=$2",days,uid)
            else: await execute("UPDATE users SET sub_days=GREATEST(0,sub_days-$1) WHERE user_id=$2",days,uid)
            await admin_log(message.from_user.id,"Выдача подписки" if kind=="give" else "Снятие подписки",uid,f"{days} дней")
            try: await bot.send_message(uid,f"{'🎁 Тебе начислено' if kind=='give' else 'ℹ️ С подписки снято'} <b>{days}</b> дн.")
            except Exception: pass
            t,k=await admin_user_card(uid); await message.answer("✅ Готово.\n\n"+t,reply_markup=k)
    except Exception:
        await message.answer("❌ Не получилось обработать ввод. Проверь формат и попробуй снова.",reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 В админ-панель",callback_data="ad:home")]]))

@dp.message(Command("give"))
async def cmd_give(message: Message):
    if message.from_user.id != ADMIN_ID: return
    try:
        _, uid, days = message.text.split()
        await add_user(uid=int(uid))
        await execute("UPDATE users SET sub_days=sub_days+$1 WHERE user_id=$2", int(days), int(uid))
        await message.answer(f"✅ Выдано {days} дн. пользователю {uid}")
        try: await bot.send_message(int(uid), f"🎁 Тебе начислено <b>{days}</b> дней!")
        except Exception: pass
    except Exception as e: await message.answer(f"Формат: /give ID дни\n{e}")

@dp.message(Command("take"))
async def cmd_take(message: Message):
    if message.from_user.id != ADMIN_ID: return
    try:
        _, uid, days = message.text.split()
        await execute("UPDATE users SET sub_days=GREATEST(0, sub_days-$1) WHERE user_id=$2", int(days), int(uid))
        await message.answer(f"✅ Снято {days} дн. у {uid}")
    except Exception as e: await message.answer(f"Формат: /take ID дни\n{e}")

@dp.message(Command("refund"))
async def cmd_refund(message: Message):
    if message.from_user.id != ADMIN_ID: return
    try:
        _, uid, charge = message.text.split()
        await bot.refund_star_payment(user_id=int(uid), telegram_payment_charge_id=charge)
        await execute("UPDATE payments SET refunded=1 WHERE charge_id=$1", charge)
        await message.answer("✅ Звёзды возвращены.")
    except Exception as e: await message.answer(f"Ошибка: {e}")

@dp.message(Command("answer"))
async def cmd_answer(message: Message):
    if message.from_user.id != ADMIN_ID: return
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3: return await message.answer("Формат: /answer ID текст")
    tid, text = int(parts[1]), parts[2]
    row = await fetchrow("SELECT * FROM tickets WHERE ticket_id=$1", tid)
    if not row: return await message.answer("Тикет не найден.")
    try:
        await bot.send_message(row["user_id"], f"💬 <b>Ответ по тикету #{tid}:</b>\n\n{html.escape(text)}")
        await execute("UPDATE tickets SET status='closed' WHERE ticket_id=$1", tid)
        await message.answer("✅ Отправлено.")
    except Exception as e: await message.answer(f"Ошибка: {e}")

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

# ==================== BUSINESS: ПОДКЛЮЧЕНИЕ ====================
@dp.business_connection()
async def on_business_connection(bc: BusinessConnection):
    await save_connection(bc)
    await add_user(bc.user)
    if getattr(bc, "is_enabled", True):
        await log_product_event(bc.user.id, "account_connected")
    try:
        if getattr(bc, "is_enabled", True):
            await bot.send_message(bc.user_chat_id, "✅ <b>Vox подключён!</b>\n\nНапиши <code>.ping</code> в любом личном чате.\nКоманды: <code>.help</code>")
        else:
            await bot.send_message(bc.user_chat_id, "⚠️ Vox отключён от бизнес-аккаунта.")
    except Exception as e: log.warning("connection notify: %s", e)

# ==================== BUSINESS: СООБЩЕНИЯ ====================
bg_tasks = {}
KAOMOJI = ["(｡•́‿•̀｡)", "(≧◡≦)", "ʕ•ᴥ•ʔ", "(＾• ω •＾)", "(´｡• ᵕ •｡`)", "♡(ᐢ ᴥ ᐢ)"]
PODKATY = ["Ты случайно не Wi-Fi? Потому что я чувствую связь.", "У тебя есть карта? Я заблудился в твоих глазах.", "Если бы красота была преступлением, тебе дали бы пожизненное."]
TROLL_REPLIES = ["ага, конечно 🙂", "это ты сейчас серьёзно?", "сильное заявление", "ну ты и выдал", "допустим..."]
TOD_TRUTH = ["Какой самый странный поиск был в твоём браузере?", "Кому ты писал(а) последним в 3 часа ночи?", "Самый стыдный момент за последний год?"]
TOD_DARE = ["Отправь последнее фото из галереи.", "Напиши бывшему(ей) 'привет' и покажи скрин.", "Поставь мою аватарку на час."]

@dp.business_message()
async def on_business_message(message: types.Message):
    cid = message.business_connection_id
    owner_id, owner_chat_id = await owner_of(cid)
    if owner_id is None or not message.from_user: return
    is_owner = message.from_user.id == owner_id
    text = message.text or message.caption

    # После окончания триала/подписки прекращаем сбор новых сообщений и обработку Business-функций.
    if not await sub_ok(owner_id):
        return

    m_type = m_file = None
    if message.photo: m_type, m_file = "photo", message.photo[-1].file_id
    elif message.video: m_type, m_file = "video", message.video.file_id
    elif message.video_note: m_type, m_file = "video_note", message.video_note.file_id
    elif message.document: m_type, m_file = "document", message.document.file_id
    elif message.voice: m_type, m_file = "voice", message.voice.file_id
    elif message.audio: m_type, m_file = "audio", message.audio.file_id
    elif message.sticker: m_type, m_file = "sticker", message.sticker.file_id

    await execute(
        """INSERT INTO messages (message_id, chat_id, connection_id, user_id, username, text, media_type, media_file_id, from_owner, date)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
           ON CONFLICT (connection_id, chat_id, message_id) DO UPDATE SET text=EXCLUDED.text, media_type=EXCLUDED.media_type, media_file_id=EXCLUDED.media_file_id""",
        message.message_id, message.chat.id, cid, message.from_user.id, message.from_user.username, text, m_type, m_file, 1 if is_owner else 0, int(message.date.timestamp()),
    )

    if not is_owner:
        if await is_muted(cid, message.chat.id, message.from_user.id):
            try: await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
            except Exception: pass
            return
        if await sub_ok(owner_id): await extras.on_partner(message, cid, owner_id, text)
        if await get_set(cid, message.chat.id, "clone", "0") == "1" and text:
            try: await message.answer(html.escape(text))
            except Exception: pass
        if await get_set(cid, message.chat.id, "troll", "0") == "1" and text:
            await asyncio.sleep(random.uniform(1, 2.5))
            try: await message.reply(random.choice(TROLL_REPLIES))
            except Exception: pass
        if await get_set(cid, message.chat.id, "autoai", "0") == "1" and text:
            try: await bot.send_chat_action(message.chat.id, ChatAction.TYPING, business_connection_id=cid)
            except Exception: pass
            ans = await ai_text(text, system="Ты — владелец этого аккаунта. Отвечай коротко в 1-2 предложения, на языке собеседника.")
            try: await message.reply(html.escape(ans)[:3000])
            except Exception: pass
        return

    if text and text.startswith("."):
        if not await sub_ok(owner_id):
            try: await message.reply("💎 Пробный период закончился. Продли доступ: /buy")
            except Exception: pass
            return
        await handle_business_command(message, cid, owner_id, owner_chat_id)
        return
    if message.text: await apply_style(message, cid)

async def apply_style(message: types.Message, cid: str):
    chat_id = message.chat.id; out = message.text; changed = False
    lang = await get_set(cid, chat_id, "language", "")
    if lang: out = await translate_text(out, lang); changed = True
    esc = html.escape(out)
    if await get_set(cid, chat_id, "kawaii", "0") == "1": esc = f"{esc} {random.choice(KAOMOJI)}"; changed = True
    if await get_set(cid, chat_id, "monospace", "0") == "1": esc = f"<code>{esc}</code>"; changed = True
    if await get_set(cid, chat_id, "bold", "0") == "1": esc = f"<b>{esc}</b>"; changed = True
    if await get_set(cid, chat_id, "italic", "0") == "1": esc = f"<i>{esc}</i>"; changed = True
    if await get_set(cid, chat_id, "underline", "0") == "1": esc = f"<u>{esc}</u>"; changed = True
    if changed:
        try: await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id, message_id=message.message_id, text=esc)
        except Exception: pass

# ==================== СТАТИСТИКА ЧАТА ====================
async def get_chat_stats(cid, chat_id):
    row = await fetchrow("SELECT COUNT(*) c FROM messages WHERE connection_id=$1 AND chat_id=$2", cid, chat_id)
    total_msgs = row["c"] if row else 0
    owner_row = await fetchrow("SELECT COUNT(*) c FROM messages WHERE connection_id=$1 AND chat_id=$2 AND from_owner=1", cid, chat_id)
    owner_msgs = owner_row["c"] if owner_row else 0
    partner_msgs = total_msgs - owner_msgs
    long_row = await fetchrow("SELECT text FROM messages WHERE connection_id=$1 AND chat_id=$2 AND text IS NOT NULL ORDER BY LENGTH(text) DESC LIMIT 1", cid, chat_id)
    longest = long_row["text"] if long_row else "—"
    return {"total": total_msgs, "owner": owner_msgs, "partner": partner_msgs, "longest": longest}

# ==================== ИГРЫ ====================
def xo_winner(board):
    for a, b, c in [(0,1,2), (3,4,5), (6,7,8), (0,3,6), (1,4,7), (2,5,8), (0,4,8), (2,4,6)]:
        if board[a] != " " and board[a] == board[b] == board[c]: return board[a]
    return None

def xo_text(board, status):
    cells = [v if v != " " else "▫️" for v in board]
    return f"🎮 <b>Крестики-нолики</b>\nВладелец ❌ · собеседник ⭕️\n\n{cells[0]} {cells[1]} {cells[2]}\n{cells[3]} {cells[4]} {cells[5]}\n{cells[6]} {cells[7]} {cells[8]}\n\n<b>{status}</b>"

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

def mines_text(opened, mines, status):
    out = "💣 <b>Сапёр на двоих</b>\nКто попал на мину — проиграл.\n\n"
    for i in range(9):
        if i in opened: out += "💥 " if i in mines else "🟩 "
        else: out += "▫️ "
        if i % 3 == 2: out += "\n"
    out += f"\n<b>{status}</b>"
    return out

def mines_keyboard(game_id, opened, mines, finished=False):
    rows = []
    for r in range(3):
        row = []
        for c in range(3):
            i = r * 3 + c
            if i in opened: label = "💥" if i in mines else "🟩"; cb = "noop"
            else: label = "▫️"; cb = "noop" if finished else f"ms:{game_id}:{i}"
            row.append(InlineKeyboardButton(text=label, callback_data=cb))
        rows.append(row)
    rows.append([InlineKeyboardButton(text="🔄 Новая игра", callback_data=f"ms_new:{game_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def save_game(kind, game_id, data):
    data.setdefault("created", int(time.time()))
    await set_set("_games", 0, f"{kind}:{game_id}", json.dumps(data))

async def load_game(kind, game_id):
    raw = await get_set("_games", 0, f"{kind}:{game_id}", "")
    return json.loads(raw) if raw else None

async def draw_card(cid, name, size):
    """Тянет карточку из перемешанной колоды: пока не выпадут все, повторов нет."""
    key = f"deck_{name}"
    raw = await get_set(cid, 0, key, "")
    try: deck = [i for i in json.loads(raw) if i < size] if raw else []
    except Exception: deck = []
    if not deck: deck = random.sample(range(size), size)
    i = deck.pop()
    await set_set(cid, 0, key, json.dumps(deck))
    return i

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}

def safe_calc(expr: str):
    """Безопасный калькулятор: только числа и арифметика, степени ограничены."""
    if len(expr) > 100: raise ValueError("too long")
    def ev(n, depth=0):
        if depth > 20: raise ValueError("too deep")
        if isinstance(n, ast.Expression): return ev(n.body, depth + 1)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool): return n.value
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS: return _OPS[type(n.op)](ev(n.operand, depth + 1))
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left, depth + 1), ev(n.right, depth + 1)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e6): raise ValueError("pow limit")
            return _OPS[type(n.op)](a, b)
        raise ValueError("bad expr")
    res = ev(ast.parse(expr.strip(), mode="eval"))
    return round(res, 10) if isinstance(res, float) else res

@dp.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery): await cb.answer()

@dp.callback_query(F.data.startswith("xo:"))
async def cb_xo_move(cb: CallbackQuery):
    _, game_id, pos_s = cb.data.split(":")
    data = await load_game("xo", game_id)
    if not data: return await cb.answer("Игра устарела", show_alert=True)
    turn, owner_id, uid = data["turn"], data["owner_id"], cb.from_user.id
    if turn == "X" and uid != owner_id: return await cb.answer("Сейчас ход владельца ❌", show_alert=True)
    if turn == "O" and uid == owner_id: return await cb.answer("Сейчас ход собеседника ⭕️", show_alert=True)
    board = data["board"]; pos = int(pos_s)
    if board[pos] != " ": return await cb.answer("Клетка занята")
    board[pos] = "❌" if turn == "X" else "⭕️"
    winner = xo_winner(board); finished = False
    if winner: status = "🏆 Победил владелец ❌" if winner == "❌" else "🏆 Победил собеседник ⭕️"; finished = True
    elif " " not in board: status = "🤝 Ничья"; finished = True
    else: data["turn"] = "O" if turn == "X" else "X"; status = "Ход владельца ❌" if data["turn"] == "X" else "Ход собеседника ⭕️"
    data["board"] = board; await save_game("xo", game_id, data)
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=xo_text(board, status), reply_markup=xo_keyboard(game_id, board, finished))
    except Exception: pass
    await cb.answer()

@dp.callback_query(F.data.startswith("xo_new:"))
async def cb_xo_new(cb: CallbackQuery):
    _, old_id = cb.data.split(":")
    old = await load_game("xo", old_id)
    if not old: return await cb.answer("Игра устарела", show_alert=True)
    game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
    board = [" "] * 9
    data = {"cid": old["cid"], "chat_id": old["chat_id"], "message_id": old["message_id"], "owner_id": old["owner_id"], "board": board, "turn": "X"}
    await save_game("xo", game_id, data)
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=xo_text(board, "Ход владельца ❌"), reply_markup=xo_keyboard(game_id, board))
    except Exception: pass
    await cb.answer("Новая игра")

@dp.callback_query(F.data.startswith("ms:"))
async def cb_mines_move(cb: CallbackQuery):
    _, game_id, pos_s = cb.data.split(":")
    data = await load_game("ms", game_id)
    if not data: return await cb.answer("Игра устарела", show_alert=True)
    turn, owner_id, uid = data["turn"], data["owner_id"], cb.from_user.id
    if turn == "X" and uid != owner_id: return await cb.answer("Ход владельца", show_alert=True)
    if turn == "O" and uid == owner_id: return await cb.answer("Ход собеседника", show_alert=True)
    pos = int(pos_s); mines = data["mines"]; opened = data["opened"]
    if pos in opened: return await cb.answer("Уже открыто")
    opened.append(pos); finished = False
    if pos in mines:
        opened = list(range(9))
        loser = "владелец" if turn == "X" else "собеседник"; winner = "собеседник ⭕️" if turn == "X" else "владелец ❌"
        status = f"💥 {loser} попал на мину! Победил {winner}"; finished = True
    elif len([x for x in opened if x not in mines]) >= 7:
        opened = list(range(9)); status = "🎉 Все безопасные клетки открыты!"; finished = True
    else: data["turn"] = "O" if turn == "X" else "X"; status = "Ход владельца" if data["turn"] == "X" else "Ход собеседника"
    data["opened"] = opened; await save_game("ms", game_id, data)
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=mines_text(opened, mines, status), reply_markup=mines_keyboard(game_id, opened, mines, finished))
    except Exception: pass
    await cb.answer()

@dp.callback_query(F.data.startswith("ms_new:"))
async def cb_mines_new(cb: CallbackQuery):
    _, old_id = cb.data.split(":")
    old = await load_game("ms", old_id)
    if not old: return await cb.answer("Игра устарела", show_alert=True)
    game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
    mines = random.sample(range(9), 2)
    data = {"cid": old["cid"], "chat_id": old["chat_id"], "message_id": old["message_id"], "owner_id": old["owner_id"], "mines": mines, "opened": [], "turn": "X"}
    await save_game("ms", game_id, data)
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=mines_text([], mines, "Ход владельца"), reply_markup=mines_keyboard(game_id, [], mines))
    except Exception: pass
    await cb.answer("Новая игра")

# ==================== BUSINESS COMMANDS ====================
async def handle_business_command(message: types.Message, cid, owner_id, owner_chat_id):
    raw = message.text; parts = raw.split(maxsplit=1); cmd = parts[0].lower(); arg = parts[1].strip() if len(parts) > 1 else ""
    chat_id = message.chat.id; reply = message.reply_to_message
    async def edit(txt, reply_markup=None):
        try: await bot.edit_message_text(business_connection_id=cid, chat_id=chat_id, message_id=message.message_id, text=txt, reply_markup=reply_markup)
        except Exception: pass

    if cmd == ".help": await edit(HELP_BUSINESS)
    elif cmd == ".ping":
        t0 = time.monotonic(); await edit("🏓 pong"); await edit(f"🏓 pong — {int((time.monotonic() - t0) * 1000)} мс")
    elif cmd == ".stats":
        stats = await get_chat_stats(cid, chat_id)
        text = (
            f"📊 <b>Статистика этого чата</b>\n\n"
            f"💬 Всего сообщений: <b>{stats['total']}</b>\n"
            f"👤 От тебя: <b>{stats['owner']}</b>\n"
            f"👥 От собеседника: <b>{stats['partner']}</b>\n\n"
            f"📝 Самое длинное сообщение:\n"
            f"<blockquote>{html.escape(stats['longest'][:500])}</blockquote>\n\n"
            f"🗑 <i>Все удалённые сообщения уже сохранены в чате с ботом!</i>"
        )
        await edit(text)
    elif cmd == ".top":
        rows = await fetchall("SELECT chat_id, COUNT(*) as cnt FROM messages WHERE connection_id=$1 AND from_owner=0 GROUP BY chat_id ORDER BY cnt DESC LIMIT 5", cid)
        if not rows: return await edit("📊 Нет данных.")
        text = "📊 <b>Топ чатов:</b>\n\n"
        for i, r in enumerate(rows, 1):
            text += f"{i}. Чат <code>{r['chat_id']}</code> — <b>{r['cnt']}</b> сообщ.\n"
        await edit(text)
    elif cmd == ".ask":
        link = f"https://t.me/{BOT_USERNAME}?start=ask_{owner_id}"
        head = html.escape(arg) if arg else "Задай мне анонимный вопрос"
        await edit(f"🎭 <b>{head}</b>\n\n👉 {link}\n\nЯ не узнаю, кто ты 😉")
    elif cmd == ".img":
        if not arg: return await edit("Формат: .img кот в космосе")
        await edit("🎨 Генерирую...")
        url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(arg)}?width=1024&height=1024&nologo=true"
        try:
            await bot.send_photo(chat_id, URLInputFile(url), caption=f"🎨 {html.escape(arg)}", business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ Ошибка: {e}")
    elif cmd == ".online":
        on = await toggle_set(cid, chat_id, "online"); key = (cid, chat_id, "online"); old = bg_tasks.pop(key, None)
        if old: old.cancel()
        if on:
            async def keep_online():
                while True:
                    try: await bot.send_chat_action(chat_id, ChatAction.TYPING, business_connection_id=cid)
                    except Exception: return
                    await asyncio.sleep(4)
            bg_tasks[key] = asyncio.create_task(keep_online()); await edit("🟢 Вечный онлайн включён")
        else: await edit("⚪️ Вечный онлайн выключен")
    elif cmd == ".fuck":
        for f in ["⬛", "⬛⬛", "⬛⬛⬛", "⬛⬛⬛⬛", "⬛⬛⬛⬛⬛", "⬛⬛⬛⬛", "⬛⬛⬛", "⬛⬛", "⬛"]:
            await edit(f); await asyncio.sleep(0.25)
        await edit("<b>ПОШЁЛ НАХУЙ</b>")
    elif cmd == ".love":
        for f in ["❤️", "❤️🧡", "❤️🧡💛", "❤️🧡💛💚", "❤️🧡💛💚💙", "❤️🧡💛💚💙💜", "💜💙💚💛🧡❤️", "💖", "💘", "💝"]:
            await edit(f); await asyncio.sleep(0.3)
        await edit("💖 я тебя люблю 💖")
    elif cmd == ".gay":
        target = reply.from_user.first_name if reply else message.from_user.first_name
        for _ in range(5): await edit(f"🌈 Сканирую {html.escape(target or '')}... {random.randint(0, 100)}%"); await asyncio.sleep(0.3)
        await edit(f"🌈 {html.escape(target or '')} — <b>{random.randint(0, 100)}%</b> гей.")
    elif cmd == ".secret":
        hidden = arg or "это секрет"
        for f in ["▱▱▱▱▱", "▰▱▱▱▱", "▰▰▱▱▱", "▰▰▰▱▱", "▰▰▰▰▱", "▰▰▰▰▰"]: await edit(f"🔐 {f}"); await asyncio.sleep(0.3)
        await edit(f"🔓 <tg-spoiler>{html.escape(hidden)}</tg-spoiler>")
    elif cmd == ".type":
        if not arg: return await edit("Формат: .type текст")
        cur = ""
        for ch in arg: cur += ch; await asyncio.sleep(0.08); await edit(html.escape(cur) + "▌")
        await edit(html.escape(arg))
    elif cmd == ".podkat": await edit(random.choice(PODKATY))
    elif cmd == ".troll":
        on = await toggle_set(cid, chat_id, "troll"); await edit("😈 Подколы включены" if on else "😇 Подколы выключены")
    elif cmd == ".info":
        u = reply.from_user if reply else message.from_user
        await edit(f"👤 <b>Информация</b>\nИмя: {html.escape(u.first_name or '')} {html.escape(u.last_name or '')}\n@{u.username or '—'}\nID: <code>{u.id}</code>\nПремиум: {'да' if u.is_premium else 'нет'}\nЯзык: {u.language_code or '—'}")
    elif cmd == ".who":
        u = reply.from_user if reply else message.from_user; ava = "—"
        try: ch = await bot.get_chat(u.id); ava = "есть" if ch.photo else "—"
        except Exception: pass
        await edit(f"╭─────────────────\n│ 🪪 <b>WHOIS</b>\n├─────────────────\n│ Имя: {html.escape(u.full_name or '')}\n│ @{u.username or 'нет'}\n│ ID: <code>{u.id}</code>\n│ Premium: {'⭐ да' if u.is_premium else '— нет'}\n│ Бот: {'да' if u.is_bot else 'нет'}\n│ Аватар: {ava}\n╰─────────────────")
    elif cmd == ".calc":
        expr = arg.replace("^", "**").replace(",", ".").replace("×", "*").replace("÷", "/")
        if not expr or not re.fullmatch(r"[0-9+\-*/(). %]+", expr): return await edit("🧮 Формат: .calc 2+2*5")
        try: res = safe_calc(expr); await edit(f"🧮 <code>{html.escape(arg)}</code> = <b>{res}</b>")
        except Exception: await edit("🧮 Не могу посчитать.")
    elif cmd == ".weather":
        city = arg or "Москва"
        try: t = await http_text(f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%c+%t,+ощущается+%f,+ветер+%w,+влажность+%h&lang=ru"); await edit(f"🌤 {html.escape(t.strip())}")
        except Exception: await edit("🌤 Не удалось получить погоду.")
    elif cmd == ".time":
        city = arg or "Москва"
        try: t = await http_text(f"https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%T+(%Z)"); await edit(f"🕒 {html.escape(t.strip())}")
        except Exception: await edit("🕒 Не удалось получить время.")
    elif cmd == ".password":
        try: n = max(6, min(64, int(arg))) if arg else 16
        except ValueError: n = 16
        pwd = "".join(secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*-_") for _ in range(n)); await edit(f"🔑 <code>{html.escape(pwd)}</code>")
    elif cmd == ".crypto":
        a = arg.split()
        if len(a) < 2: return await edit("💱 Формат: .crypto 1 btc usd")
        try:
            first_num = a[0].replace(".", "", 1).isdigit(); amount = float(a[0]) if first_num else 1.0
            coin = a[1] if first_num else a[0]; vs = (a[2] if len(a) > 2 else "usd").lower()
            ids = {"btc": "bitcoin", "eth": "ethereum", "ton": "the-open-network", "usdt": "tether", "sol": "solana", "doge": "dogecoin", "bnb": "binancecoin", "xrp": "ripple", "not": "notcoin"}
            coin_id = ids.get(coin.lower(), coin.lower()); d = await http_json(f"https://api.coingecko.com/api/v3/simple/price?ids={coin_id}&vs_currencies={vs}")
            await edit(f"💱 <b>{amount} {coin.upper()}</b> = <b>{round(d[coin_id][vs] * amount, 4)} {vs.upper()}</b>")
        except Exception: await edit("💱 Не нашёл такую пару.")
    elif cmd in (".kawaii", ".bold", ".italic", ".underline", ".monospace", ".clone"):
        key = cmd[1:]; on = await toggle_set(cid, chat_id, key)
        names = {"kawaii": "Кавай", "bold": "Жирный", "italic": "Курсив", "underline": "Подчёркнутый", "monospace": "Моноширинный", "clone": "Клон"}
        await edit(f"{'✅' if on else '❌'} {names[key]} {'включён' if on else 'выключен'}")
    elif cmd == ".language":
        if arg.lower() in ("off", "выкл", ""): await set_set(cid, chat_id, "language", ""); await edit("🌐 Автоперевод выключен")
        else: await set_set(cid, chat_id, "language", arg.lower()[:5]); await edit(f"🌐 Автоперевод: <b>{html.escape(arg.lower())}</b>")

    # ==================== ИГРЫ ====================
    elif cmd == ".slots":
        try:
            msg = await bot.send_dice(chat_id, emoji=DiceEmoji.SLOT_MACHINE, business_connection_id=cid)
            await asyncio.sleep(2.5)
            if msg.dice.value == 64: await message.reply("🎰 <b>ДЖЕКПОТ!</b> 🎉\nТы сорвал куш! Три семерки!")
            elif msg.dice.value in [1, 22, 43]: await message.reply("🎰 <b>Неплохо!</b>\nВыпала выигрышная комбинация!")
            else: await message.reply("🎰 <b>Не повезло...</b>\nПопробуй еще раз!")
        except Exception as e: await edit(f"⚠️ Ошибка анимации: {e}")
    elif cmd == ".roulette":
        try:
            msg = await bot.send_dice(chat_id, emoji=DiceEmoji.DICE, business_connection_id=cid)
            await asyncio.sleep(2.5)
            if msg.dice.value == 6: await message.reply("💥 <b>БАМ!</b>\nТы проиграл. Русская рулетка не прощает ошибок...")
            else: await message.reply(f"🍀 <b>Ты выжил!</b>\nВыпало {msg.dice.value}. В следующий раз может не повезти.")
        except Exception as e: await edit(f"⚠️ Ошибка анимации: {e}")
    elif cmd == ".quiz":
        qi = await draw_card(cid, "quiz", len(content.QUIZ)); q = content.QUIZ[qi]
        order = random.sample(range(4), 4)
        game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
        await save_game("qz", game_id, {"cid": cid, "chat_id": chat_id, "message_id": message.message_id, "qi": qi})
        kb_rows = [[InlineKeyboardButton(text=q[1 + o][:60], callback_data=f"qz:{game_id}:{o}")] for o in order]
        await edit(f"🧠 <b>Викторина</b>\n\n❓ {html.escape(q[0])}\n\nВыбери правильный ответ:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    elif cmd == ".xo":
        game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]; board = [" "] * 9
        data = {"cid": cid, "chat_id": chat_id, "message_id": message.message_id, "owner_id": owner_id, "board": board, "turn": "X"}
        await save_game("xo", game_id, data); await edit(xo_text(board, "Ход владельца ❌"), reply_markup=xo_keyboard(game_id, board))
    elif cmd == ".mins":
        game_id = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]; mines = random.sample(range(9), 2)
        data = {"cid": cid, "chat_id": chat_id, "message_id": message.message_id, "owner_id": owner_id, "mines": mines, "opened": [], "turn": "X"}
        await save_game("ms", game_id, data); await edit(mines_text([], mines, "Ход владельца"), reply_markup=mines_keyboard(game_id, [], mines))
    elif cmd == ".dice":
        try: await bot.send_dice(chat_id, emoji=DiceEmoji.DICE, business_connection_id=cid)
        except Exception: await message.answer_dice(emoji=DiceEmoji.DICE)
    elif cmd == ".casino":
        try: await bot.send_dice(chat_id, emoji=DiceEmoji.SLOT_MACHINE, business_connection_id=cid)
        except Exception: await message.answer_dice(emoji=DiceEmoji.SLOT_MACHINE)
    elif cmd == ".tod":
        a = arg.lower()
        kind = "truth" if a.startswith(("п", "t")) else "dare" if a.startswith(("д", "d")) else random.choice(["truth", "dare"])
        if kind == "truth":
            i = await draw_card(cid, "truth", len(content.TRUTHS))
            await edit(f"🎲 <b>ПРАВДА</b>\n\n{html.escape(content.TRUTHS[i])}")
        else:
            i = await draw_card(cid, "dare", len(content.DARES))
            await edit(f"🎲 <b>ДЕЙСТВИЕ</b>\n\n{html.escape(content.DARES[i])}")
    elif cmd == ".tts":
        if not HAS_GTTS: return await edit("⚠️ gTTS не установлен.")
        txt = arg or (reply.text if reply and reply.text else "")
        if not txt: return await edit("Формат: .tts текст")
        lang = "ru"; first = txt.split(maxsplit=1)
        if len(first) == 2 and first[0].lower() in ("en", "ru", "uk", "de", "fr", "es", "it", "pt", "tr", "pl", "ja", "ko", "zh-cn", "ar", "hi"): lang, txt = first[0].lower(), first[1]
        await edit("🎙 Записываю..."); mp3, ogg = tmp("tts.mp3"), tmp("tts.ogg")
        try:
            await asyncio.to_thread(lambda: gTTS(text=txt, lang=lang).save(mp3))
            if await run_ff(["-i", mp3, "-c:a", "libopus", "-b:a", "48k", ogg]): await bot.send_voice(chat_id, FSInputFile(ogg), business_connection_id=cid)
            else: await bot.send_audio(chat_id, FSInputFile(mp3), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            for f in (mp3, ogg):
                if os.path.exists(f): os.remove(f)
    elif cmd == ".watermark":
        if not HAS_PIL: return await edit("⚠️ Pillow не установлен.")
        if not reply or not reply.photo: return await edit("Реплай на фото: .watermark текст")
        wm = arg or "Vox"; await edit("🖼 Наношу..."); src_p, out_p = tmp("wm.jpg"), tmp("wm_out.jpg")
        try:
            await bot.download(reply.photo[-1].file_id, destination=src_p)
            def draw():
                im = Image.open(src_p).convert("RGB"); d = ImageDraw.Draw(im)
                size = max(20, im.width // 15)
                try: font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
                except Exception:
                    try: font = ImageFont.load_default(size=size)
                    except Exception: font = ImageFont.load_default()
                bb = d.textbbox((0, 0), wm, font=font); x = im.width - (bb[2] - bb[0]) - 20; y = im.height - (bb[3] - bb[1]) - 20
                d.text((x + 2, y + 2), wm, font=font, fill=(0, 0, 0)); d.text((x, y), wm, font=font, fill=(255, 255, 255)); im.save(out_p, quality=92)
            await asyncio.to_thread(draw)
            await bot.send_photo(chat_id, FSInputFile(out_p), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f): os.remove(f)
    elif cmd == ".story":
        if not HAS_PIL: return await edit("⚠️ Pillow не установлен.")
        if not reply or not reply.photo: return await edit("Реплай на фото.")
        await edit("✂️ Режу на 3×3..."); src_p = tmp("st.jpg"); files = []
        try:
            await bot.download(reply.photo[-1].file_id, destination=src_p)
            def cut():
                im = Image.open(src_p).convert("RGB"); w, h = im.width // 3, im.height // 3
                for r in range(3):
                    for c in range(3):
                        part = im.crop((c * w, r * h, (c + 1) * w, (r + 1) * h)); p = tmp(f"st_{r}{c}.jpg"); part.save(p, quality=92); files.append(p)
            await asyncio.to_thread(cut)
            for p in files: await bot.send_photo(chat_id, FSInputFile(p), business_connection_id=cid); await asyncio.sleep(0.3)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            for f in files + [src_p]:
                if os.path.exists(f): os.remove(f)
    elif cmd in (".circle", ".round"):
        src = reply
        if not src or not (src.video or src.animation or src.document): return await edit("Реплай на видео или GIF.")
        await edit("⭕️ Делаю кружок..."); fid = (src.video or src.animation or src.document).file_id; src_p, out_p = tmp("c_in.mp4"), tmp("c_out.mp4")
        try:
            await bot.download(fid, destination=src_p); vf = "crop='min(iw,ih)':'min(iw,ih)',scale=512:512,fps=30"
            ok = await run_ff(["-i", src_p, "-t", "60", "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", out_p])
            if ok:
                await bot.send_video_note(chat_id, FSInputFile(out_p), business_connection_id=cid)
                await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
            else: await edit(f"⚠️ {html.escape(run_ff.err)}")
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            for f in (src_p, out_p):
                if os.path.exists(f): os.remove(f)
    elif cmd == ".qr":
        data = arg or (reply.text if reply and reply.text else "")
        if not data: return await edit("Формат: .qr текст")
        url = "https://api.qrserver.com/v1/create-qr-code/?size=600x600&margin=10&data=" + urllib.parse.quote(data, safe="")
        try:
            await bot.send_photo(chat_id, URLInputFile(url), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
    elif cmd in (".tt", ".inst", ".yt"):
        if not HAS_YTDLP: return await edit("⚠️ yt-dlp не установлен.")
        link = arg or (reply.text if reply and reply.text else "")
        if not link.startswith("http"): return await edit(f"Формат: {cmd} ссылка")
        await edit("⬇️ Скачиваю..."); out_p = tmp("dl.mp4")
        try:
            def dl():
                opts = {"outtmpl": out_p, "format": "mp4/best[filesize<50M]/best", "quiet": True, "noplaylist": True, "max_filesize": 50 * 1024 * 1024}
                with yt_dlp.YoutubeDL(opts) as y: y.download([link])
            await asyncio.to_thread(dl)
            await bot.send_video(chat_id, FSInputFile(out_p), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            if os.path.exists(out_p): os.remove(out_p)
    elif cmd == ".music":
        if not HAS_YTDLP: return await edit("⚠️ yt-dlp не установлен.")
        if not arg: return await edit("Формат: .music название")
        await edit(f"🎵 Ищу «{html.escape(arg)}»..."); out_tpl = tmp("mus.%(ext)s"); final = None
        try:
            def dl():
                nonlocal final
                opts = {"outtmpl": out_tpl, "format": "bestaudio/best", "quiet": True, "noplaylist": True, "default_search": "ytsearch1", "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]}
                with yt_dlp.YoutubeDL(opts) as y:
                    info = y.extract_info(arg, download=True)
                    if "entries" in info: info = info["entries"][0]
                    final = y.prepare_filename(info).rsplit(".", 1)[0] + ".mp3"
            await asyncio.to_thread(dl)
            await bot.send_audio(chat_id, FSInputFile(final), business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
        finally:
            if final and os.path.exists(final): os.remove(final)
    elif cmd == ".copytg":
        if not reply: return await edit("Реплай на сообщение.")
        u = reply.from_user; await edit("👤 Копирую профиль...")
        try:
            ch = await bot.get_chat(u.id)
            await bot.set_business_account_name(business_connection_id=cid, first_name=u.first_name or "User", last_name=u.last_name or "")
            if getattr(ch, "bio", None): await bot.set_business_account_bio(business_connection_id=cid, bio=ch.bio)
            await edit("✅ Профиль скопирован.")
        except Exception as e: await edit(f"⚠️ Нет прав на управление профилем.\n{e}")
    elif cmd == ".ai":
        q = arg or ((reply.text or reply.caption) if reply else "") or ""
        if not q: return await edit("Формат: .ai вопрос")
        for frame in ["🤖 ▱▱▱▱▱", "🤖 ▰▰▱▱▱", "🤖 ▰▰▰▰▱", "🤖 ▰▰▰▰▰"]: await edit(frame); await asyncio.sleep(0.4)
        ans = await ai_text(q, system="Отвечай полезно и кратко, на языке вопроса.")
        await edit(html.escape(ans)[:4000])
    elif cmd == ".autoai":
        on = await toggle_set(cid, chat_id, "autoai"); await edit("🤖 Авто-AI включён" if on else "🤖 Авто-AI выключен")
    elif cmd == ".mute":
        if not reply: return await edit("Реплай на сообщение.")
        await execute("INSERT INTO mutes (connection_id, chat_id, user_id) VALUES ($1,$2,$3) ON CONFLICT (connection_id, chat_id, user_id) DO NOTHING", cid, chat_id, reply.from_user.id)
        await edit(f"🔇 {html.escape(reply.from_user.first_name or '')} замучен.")
    elif cmd == ".unmute":
        if not reply: return await edit("Реплай на сообщение.")
        await execute("DELETE FROM mutes WHERE connection_id=$1 AND chat_id=$2 AND user_id=$3", cid, chat_id, reply.from_user.id)
        await edit(f"🔊 {html.escape(reply.from_user.first_name or '')} размучен.")
    elif cmd == ".pin":
        if not reply: return await edit("Реплай на сообщение.")
        try:
            await bot.pin_chat_message(chat_id, reply.message_id, business_connection_id=cid, disable_notification=True)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
    elif cmd == ".unpin":
        try:
            if reply: await bot.unpin_chat_message(chat_id, message_id=reply.message_id, business_connection_id=cid)
            else: await bot.unpin_chat_message(chat_id, business_connection_id=cid)
            await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception as e: await edit(f"⚠️ {e}")
    elif cmd == ".spam":
        a = arg.split(maxsplit=2)
        try:
            count = max(1, min(50, int(a[0])))
            if len(a) >= 3 and re.fullmatch(r"\d+(\.\d+)?", a[1]): delay, txt = max(0.5, float(a[1])), a[2]
            else: delay, txt = 0.8, arg.split(maxsplit=1)[1]
        except Exception: return await edit("Формат: .spam 10 текст")
        key = (cid, chat_id, "spam"); old = bg_tasks.pop(key, None)
        if old: old.cancel()
        try: await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception: pass
        async def spam_loop():
            try:
                for _ in range(count):
                    await bot.send_message(chat_id, html.escape(txt), business_connection_id=cid); await asyncio.sleep(delay)
            except asyncio.CancelledError: pass
            except Exception: pass
            finally: bg_tasks.pop(key, None)
        bg_tasks[key] = asyncio.create_task(spam_loop())
    elif cmd == ".stop":
        t = bg_tasks.pop((cid, chat_id, "spam"), None)
        if t: t.cancel(); await edit("⛔️ Спам остановлен")
        else: await edit("Нет активного спама.")
    elif cmd == ".del":
        try: n = max(1, min(100, int(arg))) if arg else 1
        except ValueError: n = 1
        rows = await fetchall("SELECT message_id FROM messages WHERE connection_id=$1 AND chat_id=$2 AND from_owner=1 AND message_id<>$3 ORDER BY message_id DESC LIMIT $4", cid, chat_id, message.message_id, n)
        ids = [r["message_id"] for r in rows] + [message.message_id]
        try:
            await bot.delete_business_messages(business_connection_id=cid, message_ids=ids)
            await execute("DELETE FROM messages WHERE connection_id=$1 AND chat_id=$2 AND message_id = ANY($3::bigint[])", cid, chat_id, ids)
        except Exception as e: await edit(f"⚠️ {e}")

    # ==================== НОВЫЕ УТИЛИТЫ ====================
    elif cmd == ".tr":
        if not arg: return await edit("Формат: .tr [язык] текст (например: .tr en Привет)")
        parts_tr = arg.split(maxsplit=1)
        if len(parts_tr) < 2: return await edit("Укажи язык и текст: .tr en Привет")
        lang, txt = parts_tr[0], parts_tr[1]
        await edit("🌐 Перевожу...")
        res = await translate_text(txt, lang)
        await edit(f"🌐 <b>Перевод ({lang}):</b>\n\n{html.escape(res)}")
    elif cmd == ".random":
        try:
            parts_r = arg.split()
            if len(parts_r) == 2: n1, n2 = int(parts_r[0]), int(parts_r[1])
            else: n1, n2 = 1, 100
            res = random.randint(n1, n2)
            await edit(f"🎲 Случайное число от {n1} до {n2}: <b>{res}</b>")
        except Exception: await edit("Формат: .random [от] [до] (например: .random 1 100)")
    elif cmd == ".convert":
        parts_c = arg.split()
        if len(parts_c) < 3: return await edit("Формат: .convert 100 usd rub")
        try:
            amount = float(parts_c[0].replace(",", "."))
            from_c = parts_c[1].lower(); to_c = parts_c[2].lower()
            url = f"https://api.exchangerate-api.com/v4/latest/{from_c.upper()}"
            data = await http_json(url)
            rate = data["rates"].get(to_c.upper())
            if not rate: raise Exception("Валюта не найдена")
            res = round(amount * rate, 2)
            await edit(f"💱 <b>{amount} {from_c.upper()}</b> = <b>{res} {to_c.upper()}</b>")
        except Exception: await edit("💱 Не удалось конвертировать. Проверь коды валют (usd, eur, rub, kzt и т.д.)")
    elif cmd == ".genpass":
        length = 16
        if arg.isdigit(): length = max(6, min(64, int(arg)))
        pwd = "".join(secrets.choice(string.ascii_letters + string.digits + "!@#$%^&*()_+-=") for _ in range(length))
        await edit(f"🔐 <b>Твой пароль:</b>\n<code>{pwd}</code>\n\n<i>Скопируй и сохрани в надежном месте.</i>")
    elif cmd == ".uuid":
        await edit(f"🆔 <b>Твой UUID:</b>\n<code>{uuid.uuid4()}</code>")
    elif cmd in (".b64", ".unb64"):
        if not arg: return await edit(f"Формат: {cmd} текст")
        try:
            if cmd == ".b64":
                res = base64.b64encode(arg.encode()).decode()
                await edit(f"🔒 <b>Зашифровано (Base64):</b>\n<code>{res}</code>")
            else:
                res = base64.b64decode(arg.encode()).decode()
                await edit(f"🔓 <b>Расшифровано:</b>\n<code>{html.escape(res)}</code>")
        except Exception: await edit("❌ Ошибка шифрования/дешифрования")
    elif cmd == ".short":
        if not arg.startswith("http"): return await edit("Формат: .short https://...")
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(f"https://is.gd/create.php?format=simple&url={urllib.parse.quote(arg)}") as r:
                    short = await r.text()
            await edit(f"🔗 <b>Короткая ссылка:</b>\n<code>{short}</code>")
        except Exception: await edit("❌ Не удалось сократить ссылку")
    elif cmd == ".quote":
        quotes = ["Ты сильнее, чем думаешь.", "Каждый день — новый шанс.", "Не сдавайся. Начало всегда самое трудное.", "Твоя жизнь — твои правила.", "Лучшее время начать — сейчас.", "Ошибки — это уроки, а не приговор.", "Ты способен на большее, чем кажется.", "Улыбнись. Всё идёт своим чередом.", "Секрет успеха — начать.", "Сегодня ты на шаг ближе к цели."]
        await edit(f"💬 <b>Цитата дня:</b>\n\n<i>{random.choice(quotes)}</i>")
    elif cmd == ".flip":
        await edit(f"<b>{random.choice(['🪙 Орёл', '🪙 Решка'])}</b>")
    elif cmd == ".rps":
        if arg.lower() not in ("камень", "ножницы", "бумага"): return await edit("Формат: .rps камень (или ножницы, бумага)")
        user_choice = arg.lower(); bot_choice = random.choice(["камень", "ножницы", "бумага"])
        emojis = {"камень": "🪨", "ножницы": "✂️", "бумага": "📄"}
        if user_choice == bot_choice: res = "🤝 Ничья!"
        elif (user_choice == "камень" and bot_choice == "ножницы") or (user_choice == "ножницы" and bot_choice == "бумага") or (user_choice == "бумага" and bot_choice == "камень"): res = "🏆 Ты победил!"
        else: res = "💥 Ты проиграл!"
        await edit(f"{emojis[user_choice]} vs {emojis[bot_choice]}\n\n<b>{res}</b>")
    elif cmd == ".color":
        color = f"#{random.randint(0, 0xFFFFFF):06x}"
        await edit(f"🎨 <b>Случайный цвет:</b> <code>{color.upper()}</code>\n\n<a href='https://singlecolorimage.com/get/{color[1:]}/100x100'>Посмотреть цвет</a>")
    elif cmd == ".reverse":
        if not arg: return await edit("Формат: .reverse текст")
        await edit(f"🔄 <b>Перевернутый текст:</b>\n<code>{arg[::-1]}</code>")
    elif cmd == ".count":
        if not arg: return await edit("Формат: .count текст")
        chars = len(arg); words = len(arg.split())
        await edit(f"📊 <b>Статистика текста:</b>\n\nСимволов: <b>{chars}</b>\nСлов: <b>{words}</b>")
    elif cmd == ".now":
        now = time.strftime("%H:%M:%S", time.gmtime()); date = time.strftime("%d.%m.%Y", time.gmtime())
        await edit(f"🕒 <b>Сейчас (UTC):</b>\n{date} | {now}")

    elif await extras.handle(cmd, arg, message, cid, chat_id, owner_id, owner_chat_id, edit) or await pack.handle(cmd, arg, message, cid, chat_id, owner_id, owner_chat_id, edit): pass
    else: await edit(f"❓ Неизвестная команда <code>{html.escape(cmd)}</code>. Напиши <code>.help</code>")

# ==================== ВИКТОРИНА (ОТВЕТ) ====================
@dp.callback_query(F.data.startswith("qz:"))
async def cb_quiz_answer(cb: CallbackQuery):
    _, game_id, pos_s = cb.data.split(":")
    data = await load_game("qz", game_id)
    if not data: return await cb.answer("Вопрос устарел", show_alert=True)
    if data.get("done"): return await cb.answer("На этот вопрос уже ответили")
    q = content.QUIZ[data["qi"]]; pos = int(pos_s); ok = pos == 0
    data["done"] = True; await save_game("qz", game_id, data)
    head = f"🧠 <b>Викторина</b>\n\n❓ {html.escape(q[0])}\n\n"
    if ok: text = head + f"✅ <b>Правильно!</b> Ответ: {html.escape(q[1])}\n\n🎉 Молодец!"
    else: text = head + f"❌ <b>Ошибка!</b>\nТы выбрал: {html.escape(q[1 + pos])}\nПравильный ответ: <b>{html.escape(q[1])}</b>"
    try: await bot.edit_message_text(business_connection_id=data["cid"], chat_id=data["chat_id"], message_id=data["message_id"], text=text, reply_markup=None)
    except Exception: pass
    await cb.answer("Верно! 🎉" if ok else "Неверно 😔", show_alert=not ok)

# ==================== АНОНИМНЫЕ ВОПРОСЫ ====================
awaiting_anon = {}    # кто пишет вопрос: asker_id -> owner_id
awaiting_answer = {}  # кто пишет ответ: owner_id -> question_id

def clear_wait(uid):
    awaiting_ticket.discard(uid); awaiting_anon.pop(uid, None); awaiting_answer.pop(uid, None)

async def anon_info(uid):
    link = f"https://t.me/{BOT_USERNAME}?start=ask_{uid}"
    n = (await fetchrow("SELECT COUNT(*) c FROM anon_questions WHERE owner_id=$1", uid))["c"]
    a = (await fetchrow("SELECT COUNT(*) c FROM anon_questions WHERE owner_id=$1 AND status='answered'", uid))["c"]
    return (f"🎭 <b>Анонимные вопросы</b>\n\nТвоя ссылка:\n<code>{link}</code>\n\n"
            f"Отправь её друзьям или выложи в сторис: они смогут задать вопрос анонимно, а ты ответишь через бота.\n"
            f"В Business-чате команда <code>.ask</code> покажет её собеседнику.\n\n"
            f"Получено: <b>{n}</b> · Отвечено: <b>{a}</b>")

@dp.message(Command("ask"))
async def cmd_ask(message: Message):
    clear_wait(message.from_user.id); await add_user(message.from_user)
    await message.answer(await anon_info(message.from_user.id))

async def start_anon_ask(message: Message, owner_s: str):
    if not owner_s.isdigit(): return await message.answer("❌ Ссылка неверная.")
    owner = int(owner_s)
    if owner == message.from_user.id: return await message.answer("🙃 Это твоя собственная ссылка — отправь её друзьям.")
    if not await get_user(owner): return await message.answer("❌ Пользователь не найден.")
    awaiting_anon[message.from_user.id] = owner
    await message.answer("🎭 <b>Анонимный вопрос</b>\n\nНапиши вопрос одним сообщением — владелец ссылки не узнает, кто ты.\nОтмена — /menu")

@dp.message(lambda m: m.from_user and m.from_user.id in awaiting_anon and not (m.text or "").startswith("/"))
async def on_anon_question(message: Message):
    uid = message.from_user.id; owner = awaiting_anon.get(uid)
    q = (message.text or "").strip()
    if not q: return await message.answer("Отправь вопрос текстом.")
    awaiting_anon.pop(uid, None)
    recent = (await fetchrow("SELECT COUNT(*) c FROM anon_questions WHERE owner_id=$1 AND chat_id=$2 AND asked_at>$3", owner, uid, int(time.time()) - 3600))["c"]
    if recent >= 5: return await message.answer("⏳ Слишком много вопросов подряд. Попробуй через час.")
    row = await fetchrow("INSERT INTO anon_questions (owner_id, chat_id, question, asked_at) VALUES ($1,$2,$3,$4) RETURNING id", owner, uid, q[:1000], int(time.time()))
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✍️ Ответить", callback_data=f"ans_{row['id']}")]])
    try:
        await bot.send_message(owner, f"🎭 <b>Анонимный вопрос #{row['id']}</b>\n\n<i>{html.escape(q[:1000])}</i>", reply_markup=kb)
        await message.answer("✅ Вопрос отправлен анонимно! Если владелец ответит — я пришлю ответ сюда.")
    except Exception:
        await execute("DELETE FROM anon_questions WHERE id=$1", row["id"])
        await message.answer("⚠️ Не получилось доставить вопрос: владелец не запускал бота.")

@dp.callback_query(F.data.startswith("ans_"))
async def cb_anon_answer(cb: CallbackQuery):
    q_id = int(cb.data.split("_")[1])
    row = await fetchrow("SELECT owner_id, status FROM anon_questions WHERE id=$1", q_id)
    if not row or row["owner_id"] != cb.from_user.id: return await cb.answer("Это не твой вопрос", show_alert=True)
    if row["status"] == "answered": return await cb.answer("Ты уже ответил на этот вопрос", show_alert=True)
    awaiting_answer[cb.from_user.id] = q_id
    await cb.message.reply(f"✍️ Напиши ответ на вопрос <b>#{q_id}</b> одним сообщением — я перешлю его анониму.\nОтмена — /menu")
    await cb.answer()

@dp.message(lambda m: m.from_user and m.from_user.id in awaiting_answer and not (m.text or "").startswith("/"))
async def on_anon_answer(message: Message):
    uid = message.from_user.id; q_id = awaiting_answer.get(uid)
    ans = (message.text or "").strip()
    if not ans: return await message.answer("Отправь ответ текстом.")
    awaiting_answer.pop(uid, None)
    row = await fetchrow("SELECT * FROM anon_questions WHERE id=$1 AND owner_id=$2", q_id, uid)
    if not row or row["status"] == "answered": return await message.answer("Вопрос не найден или уже отвечен.")
    try:
        await bot.send_message(row["chat_id"], f"💬 <b>Тебе ответили на анонимный вопрос!</b>\n\n❓ <i>{html.escape(row['question'])}</i>\n\n💬 {html.escape(ans[:3000])}")
    except Exception:
        return await message.answer("⚠️ Не удалось доставить: автор вопроса заблокировал бота.")
    await execute("UPDATE anon_questions SET answer=$1, answered_at=$2, status='answered' WHERE id=$3", ans, int(time.time()), q_id)
    await message.answer("✅ Ответ отправлен анониму!")

# ==================== ПРИВАТНОСТЬ ====================
PRIVACY_TEXT = (
    "🔒 <b>Приватность Vox</b>\n\n"
    "<b>Что хранится:</b>\n"
    "• сообщения из подключённых Business-чатов — <b>30 дней</b> (нужны, чтобы поймать удаление и правку);\n"
    "• архив удалённых и изменённых сообщений для приложения — <b>90 дней</b>;\n"
    "• анонимные вопросы, заметки и напоминания.\n\n"
    "Файлы хранит сам Telegram, у бота только ссылка на них. В приложении архив видишь только ты.\n"
    "Тексты команд <code>.ai</code>, <code>.tr</code>, <code>.summary</code> и авто-ответов отправляются в AI-сервис DeepSeek.\n\n"
    "Ты можешь удалить свои данные в любой момент:"
)

def kb_privacy():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗑 Удалить мой архив", callback_data="priv_del")],
        [InlineKeyboardButton(text="‹ Главное меню", callback_data="m_root")],
    ])

@dp.message(Command("privacy"))
async def cmd_privacy(message: Message):
    await message.answer(PRIVACY_TEXT, reply_markup=kb_privacy())

@dp.callback_query(F.data == "priv_del")
async def cb_priv_del(cb: CallbackQuery):
    await show(cb, 
        "⚠️ <b>Удалить весь архив?</b>\n\nБудут стёрты сохранённые сообщения, архив удалённых и изменённых, а также анонимные вопросы к тебе. Это нельзя отменить.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, удалить всё", callback_data="priv_del_yes")],
            [InlineKeyboardButton(text="‹ Отмена", callback_data="m_privacy")],
        ]))
    await cb.answer()

@dp.callback_query(F.data == "priv_del_yes")
async def cb_priv_del_yes(cb: CallbackQuery):
    uid = cb.from_user.id
    await execute("DELETE FROM vox_log WHERE owner_id=$1", uid)
    await execute("DELETE FROM messages WHERE connection_id IN (SELECT connection_id FROM connections WHERE owner_id=$1)", uid)
    await execute("DELETE FROM anon_questions WHERE owner_id=$1", uid)
    await execute("DELETE FROM vox_notes WHERE owner_id=$1", uid)
    await execute("DELETE FROM vox_reminders WHERE owner_id=$1", uid)
    await show(cb, "✅ Готово, твой архив удалён.", reply_markup=kb_back())
    await cb.answer()

# ==================== АНТИ-ИЗМЕНЕНИЕ ====================
@dp.edited_business_message()
async def on_edited(event: types.Message):
    cid = event.business_connection_id; owner_id, owner_chat_id = await owner_of(cid)
    if owner_id is None: return
    if event.from_user and event.from_user.id == owner_id: return
    if not await sub_ok(owner_id): return
    row = await fetchrow("SELECT text, media_type, media_file_id FROM messages WHERE connection_id=$1 AND message_id=$2 AND chat_id=$3", cid, event.message_id, event.chat.id)
    if not row: return
    old_text = row["text"]
    new_text = event.text or event.caption
    new_media_type = new_media_file = None
    if event.photo: new_media_type, new_media_file = "photo", event.photo[-1].file_id
    elif event.video: new_media_type, new_media_file = "video", event.video.file_id
    elif event.video_note: new_media_type, new_media_file = "video_note", event.video_note.file_id
    elif event.document: new_media_type, new_media_file = "document", event.document.file_id
    elif event.voice: new_media_type, new_media_file = "voice", event.voice.file_id
    elif event.audio: new_media_type, new_media_file = "audio", event.audio.file_id
    elif event.sticker: new_media_type, new_media_file = "sticker", event.sticker.file_id
    media_changed = (row["media_type"], row["media_file_id"]) != (new_media_type, new_media_file)
    text_changed = old_text != new_text
    if not text_changed and not media_changed: return
    old_display = old_text or ("(старое медиа)" if row["media_type"] else "(текст отсутствовал)")
    new_display = new_text or ("(новое медиа)" if new_media_type else "(текст отсутствует)")
    safe_old = html.escape(old_display); safe_new = html.escape(new_display)
    if event.from_user:
        if event.from_user.username: sender = f"@{html.escape(event.from_user.username)} ({html.escape(event.from_user.first_name or '')})"
        else: sender = f"{html.escape(event.from_user.full_name or 'Пользователь')} (<code>{event.from_user.id}</code>)"
    else: sender = "Неизвестный пользователь"
    u = event.from_user
    event_id = await miniapp.log_event(execute, fetchrow, owner_id, event.chat.id, u.id if u and u.id else 0,
        f"@{u.username}" if u and u.username else f"ID {u.id if u else 0}",
        "edited", old_display, new_display, row["media_type"], row["media_file_id"])
    try: await bot.send_message(owner_chat_id, f"✏️ <b>Сообщение изменено</b>\n\n👤 {sender}\n\n<b>Было:</b>\n<blockquote>{safe_old[:1700]}</blockquote>\n<b>Стало:</b>\n<blockquote>{safe_new[:1700]}</blockquote>",
                                reply_markup=archive_keyboard(event_id))
    except Exception as e: log.warning("edit notify: %s", e)
    await execute("UPDATE messages SET text=$1, media_type=$2, media_file_id=$3 WHERE connection_id=$4 AND message_id=$5 AND chat_id=$6",
                  new_text, new_media_type, new_media_file, cid, event.message_id, event.chat.id)

def archive_keyboard(event_id):
    if not APP_URL or not event_id:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="↗ Открыть запись в Vox App",
            web_app=WebAppInfo(url=f"{APP_URL}/app?item={event_id}"),
        )
    ]])


# ==================== АНТИ-УДАЛЕНИЕ ====================
@dp.deleted_business_messages()
async def on_deleted(event: BusinessMessagesDeleted):
    cid = event.business_connection_id; owner_id, owner_chat_id = await owner_of(cid)
    if owner_id is None or not await sub_ok(owner_id): return
    for msg_id in event.message_ids:
        row = await fetchrow("SELECT text, media_type, media_file_id, user_id, username, from_owner FROM messages WHERE connection_id=$1 AND message_id=$2 AND chat_id=$3", cid, msg_id, event.chat.id)
        if not row or row["from_owner"]: continue
        sender = f"@{html.escape(row['username'])}" if row["username"] else f"ID: <code>{row['user_id']}</code>"
        header = f"🗑 <b>Сообщение удалено</b>\n👤 {sender}\n"
        safe_text = html.escape(row["text"]) if row["text"] else ""; media_type = row["media_type"]; media_file_id = row["media_file_id"]
        event_id = await miniapp.log_event(execute, fetchrow, owner_id, event.chat.id, row["user_id"],
            f"@{row['username']}" if row["username"] else f"ID {row['user_id']}",
            "deleted", row["text"], None, media_type, media_file_id)
        keyboard = archive_keyboard(event_id)
        try:
            if not media_type:
                if safe_text: await bot.send_message(owner_chat_id, header + f"\n<blockquote>{safe_text[:3500]}</blockquote>", reply_markup=keyboard)
                else: await bot.send_message(owner_chat_id, header + "\n<i>Сообщение было без текста.</i>", reply_markup=keyboard)
            else:
                caption = header
                if safe_text: caption += f"\n<blockquote>{safe_text[:750]}</blockquote>"
                if media_type == "photo": await bot.send_photo(owner_chat_id, media_file_id, caption=caption, reply_markup=keyboard)
                elif media_type == "video": await bot.send_video(owner_chat_id, media_file_id, caption=caption, reply_markup=keyboard)
                elif media_type == "document": await bot.send_document(owner_chat_id, media_file_id, caption=caption, reply_markup=keyboard)
                elif media_type == "voice": await bot.send_voice(owner_chat_id, media_file_id, caption=caption, reply_markup=keyboard)
                elif media_type == "audio": await bot.send_audio(owner_chat_id, media_file_id, caption=caption, reply_markup=keyboard)
                elif media_type == "video_note": await bot.send_message(owner_chat_id, header + "\n⭕️ Удалённый видеокружок:", reply_markup=keyboard); await bot.send_video_note(owner_chat_id, media_file_id)
                elif media_type == "sticker": await bot.send_message(owner_chat_id, header + "\n🖼 Удалённый стикер:", reply_markup=keyboard); await bot.send_sticker(owner_chat_id, media_file_id)
                else: await bot.send_message(owner_chat_id, header + "\n<i>Удалён неизвестный тип медиа.</i>", reply_markup=keyboard)
        except Exception as e: log.warning("delete notify: %s", e)
        await execute("DELETE FROM messages WHERE connection_id=$1 AND message_id=$2 AND chat_id=$3", cid, msg_id, event.chat.id)

# ==================== БЭКАП И ОПОВЕЩЕНИЯ АДМИНУ ====================
BACKUP_SKIP = {"messages", "vox_log"}  # кэш сообщений и архив пользователей в копию не кладём

async def make_backup():
    """Копия всех таблиц (кроме кэша и архива) в gzip-JSON. Возвращает (байты, {таблица: строк})."""
    import gzip
    tables = [r["table_name"] for r in await fetchall(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")]
    dump, counts = {}, {}
    for t in sorted(tables):
        if t in BACKUP_SKIP: continue
        rows = await fetchall(f'SELECT * FROM "{t}"')
        dump[t] = [dict(r) for r in rows]; counts[t] = len(rows)
    raw = json.dumps({"created": int(time.time()), "tables": dump}, ensure_ascii=False, default=str).encode("utf-8")
    return gzip.compress(raw), counts

async def send_backup(manual: bool = False):
    from aiogram.types import BufferedInputFile
    data, counts = await make_backup()
    if len(data) > 49 * 1024 * 1024:
        return await bot.send_message(ADMIN_ID, f"⚠️ Бэкап вышел {len(data) // 1048576} МБ, это больше лимита Telegram (50 МБ). Нужна выгрузка вручную.")
    name = time.strftime("vox_backup_%Y-%m-%d_%H%M.json.gz", time.gmtime())
    info = ", ".join(f"{k}: {v}" for k, v in counts.items())
    await bot.send_document(ADMIN_ID, BufferedInputFile(data, filename=name),
                            caption=(f"💾 <b>Бэкап базы</b>{' (вручную)' if manual else ''}\n{info}")[:1000])

async def backup_loop():
    await asyncio.sleep(120)
    while True:
        try:
            today = time.strftime("%Y-%m-%d", time.gmtime())
            if time.gmtime().tm_hour >= 3 and await get_set("_sys", 0, "last_backup", "") != today:
                await send_backup()
                await set_set("_sys", 0, "last_backup", today)
        except Exception as e: log.warning("backup: %s", e)
        await asyncio.sleep(1800)

@dp.message(Command("backup"))
async def cmd_backup(message: Message):
    if message.from_user.id != ADMIN_ID: return
    await message.answer("⏳ Делаю копию базы…")
    try: await send_backup(manual=True)
    except Exception as e: await message.answer(f"❌ Не получилось: {html.escape(str(e))[:300]}")

_last_err_alert = 0.0

@dp.errors()
async def on_error(event: types.ErrorEvent):
    """Любая необработанная ошибка: в лог и админу (не чаще раза в 5 минут)."""
    global _last_err_alert
    exc = event.exception
    if "message is not modified" in str(exc):
        if event.update.callback_query:
            try: await event.update.callback_query.answer()
            except Exception: pass
        return True
    log.error("Unhandled error: %r", exc, exc_info=exc)
    if type(exc).__name__ == "TelegramForbiddenError": return True
    if time.time() - _last_err_alert > 300:
        _last_err_alert = time.time()
        try: await bot.send_message(ADMIN_ID, f"⚠️ <b>Ошибка в боте</b>\n<code>{html.escape(type(exc).__name__ + ': ' + str(exc))[:600]}</code>")
        except Exception: pass
    return True

# ==================== ФОН ====================
async def daily_sub_decrement():
    while True:
        try:
            today = time.strftime("%Y-%m-%d", time.gmtime()); last = await get_set("_sys", 0, "last_decrement", "")
            if last != today:
                if last:
                    expiring_rows = await fetchall("SELECT user_id FROM users WHERE sub_days=1")
                    await execute("UPDATE users SET sub_days=sub_days-1 WHERE sub_days > 0")
                    for row in expiring_rows:
                        try: await bot.send_message(row["user_id"], "⏳ <b>Подписка Vox закончилась</b>\n\nЧтобы продолжить пользоваться Business-командами и анти-удалением, продли доступ: /buy")
                        except Exception: pass
                        await asyncio.sleep(0.05)
                await set_set("_sys", 0, "last_decrement", today)
            expired = await fetchall("UPDATE users SET trial_expired_notified=1 WHERE trial_expires_at IS NOT NULL AND trial_expires_at <= $1 AND trial_expired_notified=0 RETURNING user_id, sub_days", int(time.time()))
            for row in expired:
                await log_product_event(row["user_id"], "trial_expired")
                if row["sub_days"] <= 0:
                    try: await bot.send_message(row["user_id"], "⏳ <b>Пробный период Vox закончился</b>\n\nАрхив остаётся доступен. Чтобы продолжить мониторинг, выбери подписку: /buy")
                    except Exception: pass
                await asyncio.sleep(0.05)
        except Exception as e: log.warning("subscription decrement: %s", e)
        await asyncio.sleep(3600)

async def cleanup_old_messages():
    while True:
        try:
            await execute("DELETE FROM messages WHERE date < $1", int(time.time()) - 30 * 86400)
            await execute("DELETE FROM vox_log WHERE ts < $1", int(time.time()) - 90 * 86400)
        except Exception as e: log.warning("messages cleanup: %s", e)
        await asyncio.sleep(6 * 3600)

async def cleanup_old_games():
    while True:
        try:
            rows = await fetchall("SELECT key, value FROM settings WHERE connection_id='_games'"); now = int(time.time())
            for row in rows:
                try:
                    data = json.loads(row["value"]); created = int(data.get("created", now))
                    if created < now - 86400: await execute("DELETE FROM settings WHERE connection_id='_games' AND chat_id=0 AND key=$1", row["key"])
                except Exception: continue
        except Exception as e: log.warning("games cleanup: %s", e)
        await asyncio.sleep(6 * 3600)

# ==================== WEB ДЛЯ RENDER / UPTIMEROBOT ====================
async def health(request):
    return web.json_response({"status": "ok", "service": "Vox Bot", "time": int(time.time())})

async def start_web():
    app = web.Application(); app.router.add_get("/", health); app.router.add_get("/health", health)
    miniapp.register(app, bot, BOT_TOKEN, fetchrow, fetchall, sub_ok, BOT_USERNAME)
    runner = web.AppRunner(app); await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT); await site.start()
    log.info("Web server on port %s", PORT)

# ==================== START ====================
async def main():
    if not BOT_TOKEN: raise RuntimeError("Нет BOT_TOKEN")
    if not DATABASE_URL: raise RuntimeError("Нет DATABASE_URL")
    await db_init(); await set_commands()
    extras.setup(dp, bot, ADMIN_ID, fetchrow, fetchall, execute, get_set, set_set, ai_text)
    asyncio.create_task(extras.reminder_loop())
    pack.setup(bot=bot, ai=ai_text, http_json=http_json, run_ff=run_ff, tmp=tmp)
    asyncio.create_task(daily_sub_decrement()); asyncio.create_task(cleanup_old_messages()); asyncio.create_task(cleanup_old_games())
    asyncio.create_task(backup_loop())
    await start_web(); await bot.delete_webhook(drop_pending_updates=True)
    log.info("Vox запущен. Все системы активны.")
    try: await bot.send_message(ADMIN_ID, "♻️ <b>Vox запущен</b>\nЕсли ты ничего не выкладывал, значит бот перезапустился после сбоя.")
    except Exception as e: log.warning("startup notice: %s", e)
    try: await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if pool: await pool.close()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())

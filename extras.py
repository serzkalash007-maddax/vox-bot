"""Vox extras: новые команды, автоответчик, напоминания, заметки, админ-инструменты."""
import asyncio
import html
import logging
import random
import re
import time
import zlib
from collections import Counter

from aiogram.filters import Command

log = logging.getLogger("vox")
D = {}

EXTRA_PAGE = (
    "<b>✨ Новое</b>\\n\\n"
    "<code>.8ball вопрос</code> — магический шар\\n"
    "<code>.choose вариант 1 | вариант 2 | ...</code> — выбор из 2–30 вариантов\\n"
    "<code>.wyr</code> — дилемма дня\\n"
    "<code>.coin</code> — орёл или решка\\n"
    "<code>.number 1 100</code> — случайное число\\n"
    "<code>.dicebattle</code> — дуэль кубиков с Vox\\n"
    "<code>.ship</code> — совместимость (реплаем)\n"
    "<code>.rate что-то</code> — оценка от 0 до 10\n"
    "<code>.joke</code> / <code>.fact</code> — шутка / факт от AI\n"
    "<code>.roast</code> / <code>.compliment</code> — добрая подколка / комплимент\n"
    "<code>.horo овен</code> — гороскоп\n"
    "<code>.summary</code> — AI-пересказ последних сообщений чата (придёт тебе в личку)\n"
    "<code>.remind 30m текст</code> — напоминание (s, m, h, d), <code>.remind list</code>\n"
    "<code>.note текст</code> — личная заметка, <code>.note</code> — список, <code>.note del 3</code>\n"
    "<code>.afk текст</code> — автоответчик «меня нет», повтор команды выключает\n"
    "<code>.guess 100</code> — угадай число (собеседник пишет числа в чат)\n"
    "<code>.mock</code> / <code>.clap</code> / <code>.spoiler</code> — стили текста (текст или реплай)\n"
    "<code>.activity</code> — активность чата по часам\n"
    "<code>.words</code> — любимые слова чата\n\n"
    "<b>В боте:</b> /top — топ приглашающих"
)

BALL = ["Бесспорно ✅", "Предрешено ✅", "Никаких сомнений ✅", "Определённо да ✅", "Можешь быть уверен ✅",
        "Мне кажется — да 👍", "Вероятнее всего 👍", "Хорошие перспективы 👍", "Знаки говорят — да 👍",
        "Пока не ясно, попробуй снова 🌀", "Спроси позже 🌀", "Лучше не рассказывать 🌀", "Сейчас нельзя предсказать 🌀",
        "Сконцентрируйся и спроси опять 🌀", "Даже не думай ❌", "Мой ответ — нет ❌", "По моим данным — нет ❌",
        "Перспективы не очень ❌", "Весьма сомнительно ❌"]

STOP = {"этого", "который", "просто", "когда", "если", "чтобы", "потому", "тогда", "сейчас", "очень", "меня", "тебя",
        "было", "есть", "этот", "только", "ещё", "уже", "будет", "тоже", "что-то", "как-то", "вообще", "можно"}


def setup(dp, bot, admin_id, fetchrow, fetchall, execute, get_set, set_set, ai_text):
    D.update(bot=bot, admin=admin_id, fetchrow=fetchrow, fetchall=fetchall, execute=execute,
             get_set=get_set, set_set=set_set, ai=ai_text)
    dp.message.register(cmd_top, Command("top"))
    dp.message.register(cmd_ban, Command("ban"))
    dp.message.register(cmd_unban, Command("unban"))
    dp.message.register(cmd_find, Command("find"))


async def init_db(conn):
    await conn.execute("CREATE TABLE IF NOT EXISTS vox_notes (id BIGSERIAL PRIMARY KEY, owner_id BIGINT, text TEXT, ts BIGINT)")
    await conn.execute("CREATE TABLE IF NOT EXISTS vox_reminders (id BIGSERIAL PRIMARY KEY, owner_id BIGINT, chat_id BIGINT, text TEXT, due BIGINT)")


# ---------------- команды бота ----------------
async def cmd_top(m):
    rows = await D["fetchall"](
        """SELECT COALESCE(u.first_name, u.username, '—') AS n, COUNT(r.user_id) AS c
           FROM users u JOIN users r ON r.referrer_id = u.user_id
           GROUP BY u.user_id, u.first_name, u.username ORDER BY c DESC LIMIT 10""")
    if not rows:
        return await m.answer("🏆 Пока никого нет. Стань первым: /ref")
    medals = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    await m.answer("🏆 <b>Топ приглашающих</b>\n\n" + "\n".join(
        f"{medals[i]} {html.escape(r['n'])[:24]} — <b>{r['c']}</b>" for i, r in enumerate(rows)))


async def _admin_uid(m):
    if m.from_user.id != D["admin"]:
        return None
    parts = (m.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await m.answer("Формат: /команда ID")
        return None
    return int(parts[1])


async def cmd_ban(m):
    uid = await _admin_uid(m)
    if uid:
        await D["execute"]("UPDATE users SET banned=1 WHERE user_id=$1", uid)
        await m.answer(f"🚫 {uid} заблокирован.")


async def cmd_unban(m):
    uid = await _admin_uid(m)
    if uid:
        await D["execute"]("UPDATE users SET banned=0 WHERE user_id=$1", uid)
        await m.answer(f"✅ {uid} разблокирован.")


async def cmd_find(m):
    uid = await _admin_uid(m)
    if not uid:
        return
    u = await D["fetchrow"]("SELECT * FROM users WHERE user_id=$1", uid)
    if not u:
        return await m.answer("Не найден.")
    c = (await D["fetchrow"]("SELECT COUNT(*) c FROM connections WHERE owner_id=$1 AND enabled=1", uid))["c"]
    r = (await D["fetchrow"]("SELECT COUNT(*) c FROM users WHERE referrer_id=$1", uid))["c"]
    await m.answer(
        f"🔎 <b>Пользователь</b> <code>{uid}</code>\n@{html.escape(u['username'] or '—')} · {html.escape(u['first_name'] or '')}\n"
        f"💎 Дней: {u['sub_days']} · ⭐ {u['stars_balance']} · 🔥 серия {u['streak'] or 0}\n"
        f"🔌 Подключений: {c} · 🤝 Приглашено: {r} · реферер: {u['referrer_id'] or '—'}\n"
        f"🚫 Бан: {'да' if u['banned'] else 'нет'} · с {time.strftime('%d.%m.%Y', time.gmtime(u['joined'] or 0))}")


# ---------------- напоминания ----------------
async def reminder_loop():
    while True:
        try:
            rows = await D["fetchall"]("SELECT id, chat_id, text FROM vox_reminders WHERE due <= $1 ORDER BY due LIMIT 50", int(time.time()))
            for r in rows:
                try:
                    await D["bot"].send_message(r["chat_id"], f"⏰ <b>Напоминание</b>\n\n{html.escape(r['text'])}")
                except Exception:
                    pass
                await D["execute"]("DELETE FROM vox_reminders WHERE id=$1", r["id"])
        except Exception as e:
            log.warning("reminders: %s", e)
        await asyncio.sleep(20)


def _parse_dur(s):
    units = {"s": 1, "с": 1, "m": 60, "м": 60, "h": 3600, "ч": 3600, "d": 86400, "д": 86400}
    return sum(int(n) * units[u] for n, u in re.findall(r"(\d+)([smhdсмчд])", s.lower()))


def _fmt(sec):
    out = []
    for name, v in (("д", 86400), ("ч", 3600), ("мин", 60), ("с", 1)):
        if sec >= v:
            out.append(f"{sec // v} {name}"); sec %= v
    return " ".join(out) or "0 с"


# ---------------- реакции на сообщения собеседника ----------------
async def on_partner(message, cid, owner_id, text):
    """Игра «угадай число» и автоответчик AFK. Вызывается для сообщений собеседника."""
    try:
        if not text:
            return
        chat_id = message.chat.id; get_set, set_set = D["get_set"], D["set_set"]
        g = await get_set(cid, chat_id, "guess", "")
        if g and text.strip().isdigit():
            secret, mx, tries = map(int, g.split(":")); n = int(text.strip()); tries += 1
            if n == secret:
                await set_set(cid, chat_id, "guess", "")
                await message.reply(f"🎉 Угадал(а)! Это <b>{secret}</b>. Попыток: <b>{tries}</b>")
            else:
                await set_set(cid, chat_id, "guess", f"{secret}:{mx}:{tries}")
                await message.reply("⬆️ Больше" if n < secret else "⬇️ Меньше")
            return
        afk = await get_set(cid, 0, "afk", "")
        if afk:
            last = int(await get_set(cid, chat_id, "afk_last", "0") or 0)
            if time.time() - last > 1800:
                await set_set(cid, chat_id, "afk_last", int(time.time()))
                await message.reply(f"😴 {html.escape(afk)}")
    except Exception as e:
        log.warning("on_partner: %s", e)


# ---------------- Business-команды ----------------
HANDLED = {".8ball", ".choose", ".wyr", ".coin", ".number", ".dicebattle", ".ship", ".rate", ".joke", ".fact", ".roast", ".compliment", ".horo", ".summary",
           ".remind", ".note", ".afk", ".guess", ".mock", ".clap", ".spoiler", ".activity", ".words"}


async def handle(cmd, arg, message, cid, chat_id, owner_id, owner_chat_id, edit):
    if cmd not in HANDLED:
        return False
    bot = D["bot"]; reply = message.reply_to_message; fetchall = D["fetchall"]; execute = D["execute"]
    src = arg or ((reply.text or reply.caption) if reply else "") or ""
    esc = html.escape

    async def private(txt):
        """Ответ только владельцу в личку бота, команда в чате удаляется."""
        try: await bot.send_message(owner_chat_id, txt)
        except Exception: pass
        try: await bot.delete_business_messages(business_connection_id=cid, message_ids=[message.message_id])
        except Exception: pass

    async def ai(prompt, system):
        await edit("🤔 Думаю...")
        return esc((await D["ai"](prompt, system=system))[:3500])

    if cmd == ".8ball":
        if not arg: await edit("🎱 Формат: .8ball вопрос")
        else: await edit(f"🎱 <i>{esc(arg)}</i>\n\n<b>{random.choice(BALL)}</b>")
    elif cmd == ".choose":
        # Поддержка |, «или», запятых и переносов строк; до 30 непустых вариантов.
        raw = re.sub(r"(?i)\s+или\s+", "|", arg or "")
        opts = [x.strip(" \t\r\n•-") for x in re.split(r"[|,;\n]+", raw) if x.strip(" \t\r\n•-")]
        # Убираем дубликаты без учёта регистра, сохраняя исходный порядок.
        unique = list(dict((x.casefold(), x) for x in opts).values())[:30]
        if len(unique) < 2:
            await edit("🤷 <b>Выбери за меня!</b>\nФормат: <code>.choose пицца | суши | бургер | паста</code>\nМожно указать до 30 вариантов через |, запятую или с новой строки.")
        else:
            winner = random.choice(unique)
            listing = "\n".join(f"▫️ {esc(x[:100])}" for x in unique)
            await edit(f"🎲 <b>Vox выбирает</b>\n\n{listing}\n\n✨ Выпал вариант:\n👉 <b>{esc(winner[:180])}</b>") 
    elif cmd == ".wyr":
        dilemmas = [
            ("Всегда говорить только правду", "Всегда слышать чужие мысли"),
            ("Получить 10 миллионов сейчас", "Получать по 100 тысяч каждый месяц"),
            ("Уметь телепортироваться", "Уметь останавливать время"),
            ("Жить без музыки", "Жить без фильмов и сериалов"),
            ("Вернуться в прошлое на один день", "Увидеть один день своего будущего"),
            ("Быть самым умным в мире", "Быть самым счастливым в мире"),
            ("Никогда не спать", "Никогда не уставать"),
            ("Путешествовать бесплатно", "Есть бесплатно в любом ресторане"),
            ("Потерять все старые фото", "Забыть все пароли"),
            ("Всегда опаздывать на 10 минут", "Всегда приходить на час раньше"),
            ("Жить у моря", "Жить в горах"),
            ("Читать мысли животных", "Разговаривать на всех языках"),
            ("Иметь идеальную память", "Уметь забывать любой плохой момент"),
            ("Стать знаменитым на весь мир", "Быть очень богатым, но неизвестным"),
            ("Один год без телефона", "Один год без сладкого"),
            ("Получить ответ на любой вопрос", "Исполнить любое одно желание"),
            ("Всегда выигрывать в спорте", "Всегда выигрывать в настольных играх"),
            ("Провести ночь в заброшенном отеле", "Провести ночь в лесу без связи"),
            ("Иметь личного повара", "Иметь личного водителя"),
            ("Каждый день менять город", "Каждый день менять профессию"),
            ("Уметь летать, но только метр над землёй", "Стать невидимым, но только на 5 минут"),
            ("Никогда не пользоваться соцсетями", "Никогда не смотреть YouTube"),
            ("Знать дату своей смерти", "Знать причину своей смерти"),
            ("Быть героем фильма ужасов", "Быть героем фильма-катастрофы"),
            ("Всегда иметь идеальную погоду", "Всегда иметь идеальное настроение"),
        ]
        a, b = random.choice(dilemmas)
        await edit(f"⚖️ <b>ЧТО ВЫБЕРЕШЬ?</b>\n\n🅰️ {esc(a)}\n\nили\n\n🅱️ {esc(b)}\n\n<i>Напиши в ответ А или Б и объясни свой выбор 👀</i>")
    elif cmd == ".coin":
        side = random.choice(["Орёл 🦅", "Решка 🪙"])
        await edit(f"🪙 <b>Подбрасываю монетку...</b>\n\n✨ Выпало: <b>{side}</b>")
    elif cmd == ".number":
        nums = [int(x) for x in re.findall(r"-?\d+", arg or "")]
        if len(nums) < 2:
            await edit("🎯 Формат: <code>.number 1 100</code>")
        else:
            lo, hi = sorted(nums[:2])
            if hi-lo > 10**9: hi = lo + 10**9
            await edit(f"🎯 Случайное число: <b>{random.randint(lo, hi)}</b>")
    elif cmd == ".dicebattle":
        player = random.randint(1, 6)
        vox = random.randint(1, 6)
        if player > vox:
            result = "🏆 Ты победил Vox!"
        elif player < vox:
            result = "🤖 Vox победил. Реванш?"
        else:
            result = "🤝 Ничья! Бросайте ещё раз."
        await edit(f"🎲 <b>ДУЭЛЬ КУБИКОВ</b>\\n\\nТвой бросок: <b>{player}</b> 🎯\\nБросок Vox: <b>{vox}</b> 🤖\\n\\n<b>{result}</b>")
    elif cmd == ".ship":
        if not reply or not reply.from_user: return await edit("💘 Ответь командой .ship на сообщение человека") or True
        a, b = owner_id, reply.from_user.id
        pct = zlib.crc32(f"{min(a, b)}:{max(a, b)}".encode()) % 101
        bar = "❤️" * (pct // 10) + "🖤" * (10 - pct // 10)
        await edit(f"💘 <b>{esc(message.from_user.first_name or 'Я')}</b> + <b>{esc(reply.from_user.first_name or '...')}</b>\n\n{bar}\n<b>{pct}%</b> совместимости")
    elif cmd == ".rate":
        if not src: await edit("⭐ Формат: .rate что-нибудь")
        else:
            sc = zlib.crc32(src.lower().encode()) % 11
            await edit(f"⭐ <b>{esc(src[:100])}</b>\n\nОценка: <b>{sc}/10</b> {'⭐' * sc}")
    elif cmd == ".joke":
        await edit("😂 " + await ai("Расскажи одну короткую смешную шутку или анекдот.", "Ты юморист. Без мата и политики. Только сама шутка."))
    elif cmd == ".fact":
        await edit("🧠 " + await ai("Расскажи один неожиданный интересный факт.", "Отвечай 1-2 предложениями на русском. Только проверенные факты."))
    elif cmd == ".roast":
        who = arg or (reply.from_user.first_name if reply and reply.from_user else "собеседник")
        await edit("🔥 " + await ai(f"Подколи: {who}", "Сделай добрую дружескую подколку в 1-2 предложения. Без мата и оскорблений, не трогай внешность, национальность, здоровье."))
    elif cmd == ".compliment":
        who = arg or (reply.from_user.first_name if reply and reply.from_user else "тебе")
        await edit("💖 " + await ai(f"Комплимент для: {who}", "Скажи искренний тёплый комплимент в 1-2 предложения."))
    elif cmd == ".horo":
        if not arg: await edit("🔮 Формат: .horo овен")
        else: await edit(f"🔮 <b>{esc(arg.title())}</b>\n\n" + await ai(f"Гороскоп на сегодня для знака: {arg}", "Шуточный гороскоп на 2-3 предложения на русском."))
    elif cmd == ".summary":
        rows = await fetchall("SELECT text, from_owner FROM messages WHERE connection_id=$1 AND chat_id=$2 AND text IS NOT NULL ORDER BY date DESC LIMIT 40", cid, chat_id)
        if len(rows) < 5: return await private("📝 В этом чате пока мало сообщений для пересказа.") or True
        dialog = "\n".join(f"{'Я' if r['from_owner'] else 'Собеседник'}: {r['text'][:200]}" for r in reversed(rows))
        ans = await D["ai"](dialog, system="Кратко перескажи переписку в 3-5 пунктах на русском: о чём говорили, о чём договорились.")
        await private(f"📝 <b>Саммари чата</b>\n\n{esc(ans[:3500])}")
    elif cmd == ".remind":
        a = arg.strip()
        if a == "list" or not a:
            rows = await fetchall("SELECT id, text, due FROM vox_reminders WHERE owner_id=$1 ORDER BY due LIMIT 15", owner_id)
            body = "\n".join(f"#{r['id']} · через {_fmt(max(0, r['due'] - int(time.time())))} — {esc(r['text'][:60])}" for r in rows) or "Пусто."
            return await private(f"⏰ <b>Напоминания</b>\n\n{body}\n\n<i>.remind 30m текст · .remind del ID</i>") or True
        if a.startswith("del "):
            n = a[4:].strip()
            if n.isdigit(): await execute("DELETE FROM vox_reminders WHERE id=$1 AND owner_id=$2", int(n), owner_id)
            return await private("🗑 Напоминание удалено.") or True
        m = re.match(r"((?:\d+[smhdсмчд])+)\s+(.+)", a, re.S | re.I)
        sec = _parse_dur(m.group(1)) if m else 0
        if not m or sec < 5 or sec > 30 * 86400:
            return await edit("⏰ Формат: .remind 30m купить хлеб (s, m, h, d; от 5 с до 30 дн.)") or True
        await execute("INSERT INTO vox_reminders (owner_id, chat_id, text, due) VALUES ($1,$2,$3,$4)", owner_id, owner_chat_id, m.group(2)[:500], int(time.time()) + sec)
        await private(f"⏰ Напомню через <b>{_fmt(sec)}</b>:\n{esc(m.group(2)[:500])}")
    elif cmd == ".note":
        a = arg.strip()
        if a.startswith("del "):
            n = a[4:].strip()
            if n.isdigit(): await execute("DELETE FROM vox_notes WHERE id=$1 AND owner_id=$2", int(n), owner_id)
            return await private("🗑 Заметка удалена.") or True
        if not a:
            rows = await fetchall("SELECT id, text FROM vox_notes WHERE owner_id=$1 ORDER BY id DESC LIMIT 15", owner_id)
            body = "\n\n".join(f"<b>#{r['id']}</b> {esc(r['text'][:300])}" for r in rows) or "Пока пусто."
            return await private(f"📝 <b>Твои заметки</b>\n\n{body}\n\n<i>.note текст · .note del ID</i>") or True
        row = await D["fetchrow"]("INSERT INTO vox_notes (owner_id, text, ts) VALUES ($1,$2,$3) RETURNING id", owner_id, a[:2000], int(time.time()))
        await private(f"📝 Заметка <b>#{row['id']}</b> сохранена.")
    elif cmd == ".afk":
        cur = await D["get_set"](cid, 0, "afk", "")
        if arg or not cur:
            txt = arg or "Сейчас не на связи, отвечу позже."
            await D["set_set"](cid, 0, "afk", txt[:300])
            await private(f"😴 AFK включён. Собеседникам отвечу:\n<i>{esc(txt[:300])}</i>\n\nПовтори <code>.afk</code>, чтобы выключить.")
        else:
            await D["set_set"](cid, 0, "afk", "")
            await private("✅ AFK выключен. С возвращением!")
    elif cmd == ".guess":
        if arg.lower() in ("stop", "стоп"):
            await D["set_set"](cid, chat_id, "guess", ""); return await edit("🔢 Игра остановлена.") or True
        mx = max(10, min(100000, int(arg))) if arg.isdigit() else 100
        await D["set_set"](cid, chat_id, "guess", f"{random.randint(1, mx)}:{mx}:0")
        await edit(f"🔢 Я загадал число от 1 до <b>{mx}</b>!\nПишите числа в чат — подскажу «больше» или «меньше».")
    elif cmd == ".mock":
        await edit(esc("".join(c.upper() if i % 2 else c.lower() for i, c in enumerate(src))) if src else "Формат: .mock текст")
    elif cmd == ".clap":
        await edit(" 👏 ".join(esc(w) for w in src.split()) + " 👏" if src else "Формат: .clap текст")
    elif cmd == ".spoiler":
        await edit(f"<tg-spoiler>{esc(src)}</tg-spoiler>" if src else "Формат: .spoiler текст")
    elif cmd == ".activity":
        rows = await fetchall("SELECT ((date / 3600) % 24) AS h, COUNT(*) AS c FROM messages WHERE connection_id=$1 AND chat_id=$2 GROUP BY 1", cid, chat_id)
        if not rows: return await edit("📈 Пока нет данных.") or True
        by = {int(r["h"]): r["c"] for r in rows}; mx = max(by.values()); peak = max(by, key=by.get)
        bars = "".join("▁▂▃▄▅▆▇█"[min(7, int(by.get(h, 0) / mx * 7.99))] if by.get(h) else "·" for h in range(24))
        await edit(f"📈 <b>Активность чата по часам (UTC)</b>\n\n<code>{bars}</code>\n<i>слева направо: 00:00 → 23:00</i>\n\n🔥 Пик: <b>{peak:02d}:00</b> ({by[peak]} сообщ.)")
    elif cmd == ".words":
        rows = await fetchall("SELECT text FROM messages WHERE connection_id=$1 AND chat_id=$2 AND text IS NOT NULL ORDER BY date DESC LIMIT 2000", cid, chat_id)
        cnt = Counter(w for r in rows for w in re.findall(r"[а-яёa-z]{4,}", r["text"].lower()) if w not in STOP)
        top = cnt.most_common(10)
        if not top: return await edit("🔤 Пока мало слов.") or True
        await edit("🔤 <b>Любимые слова чата</b>\n\n" + "\n".join(f"{i}. {esc(w)} — <b>{n}</b>" for i, (w, n) in enumerate(top, 1)))
    return True

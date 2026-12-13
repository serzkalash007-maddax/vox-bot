"""Vox pack: ИИ-инструменты, работа с текстом, голос, фото, утилиты, мини-игры."""
import asyncio
import datetime
import html
import os
import re
import urllib.parse

from aiogram.enums import DiceEmoji
from aiogram.types import FSInputFile

try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
    HAS_PIL = True
except Exception:
    HAS_PIL = False

D = {}
H = {}
esc = html.escape


def setup(**deps):
    D.update(deps)


def reg(*names):
    def deco(f):
        for n in names:
            H[n] = f
        return f
    return deco


class C:
    def __init__(s, cmd, arg, message, cid, chat_id, owner_id, owner_chat_id, edit):
        s.cmd, s.arg, s.m, s.cid, s.chat_id = cmd, arg, message, cid, chat_id
        s.owner_id, s.owner_chat_id, s.edit = owner_id, owner_chat_id, edit
        s.reply = message.reply_to_message
        s.src = arg or ((s.reply.text or s.reply.caption) if s.reply else "") or ""

    async def drop(s):
        try:
            await D["bot"].delete_business_messages(business_connection_id=s.cid, message_ids=[s.m.message_id])
        except Exception:
            pass


async def handle(cmd, arg, message, cid, chat_id, owner_id, owner_chat_id, edit):
    f = H.get(cmd)
    if not f:
        return False
    await f(C(cmd, arg, message, cid, chat_id, owner_id, owner_chat_id, edit))
    return True


# ============================ ИИ ============================
AI = {
    ".fix": ("🛠", "Исправленный текст", "Исправь орфографию, пунктуацию и грамматику. Верни ТОЛЬКО исправленный текст на том же языке, не меняя смысл и стиль.", "text"),
    ".rewrite": ("✍️", "Переписано", "", "text"),
    ".tldr": ("📌", "Коротко", "Перескажи текст в 1-3 предложениях, сохранив главное.", "text"),
    ".explain": ("🧑‍🏫", "Объяснение", "Объясни простыми словами, как школьнику, кратко.", "text"),
    ".suggest": ("💡", "Варианты ответа", "Предложи 3 коротких варианта ответа на это сообщение: нейтральный, дружеский, шутливый. Пронумеруй.", "text"),
    ".poem": ("📜", "Стих", "Напиши короткое стихотворение (4-8 строк) на заданную тему. Только стих.", "text"),
    ".tale": ("📖", "Мини-рассказ", "Напиши очень короткий рассказ (до 600 символов) на заданную тему.", "text"),
    ".define": ("📚", "Значение", "Кратко объясни значение слова или выражения и приведи пример.", "text"),
    ".cook": ("🍳", "Что приготовить", "Предложи 3 простых блюда из перечисленных продуктов с кратким описанием.", "text"),
    ".name": ("🏷", "Идеи названий", "Придумай 10 креативных названий или ников на тему. Списком.", "text"),
    ".tarot": ("🃏", "Расклад Таро", "Сделай шуточный расклад Таро из 3 карт на вопрос: карты, краткое толкование каждой, вывод.", "text"),
    ".dream": ("🌙", "Сонник", "Дай шуточное толкование сна в 2-4 предложениях.", "text"),
    ".idea": ("💭", "Идеи", "Предложи 5 конкретных идей по запросу. Списком, кратко.", "text"),
    ".wyr": ("⚖️", "Что выберешь?", "Придумай один смешной или каверзный вопрос «Что бы ты выбрал(а): А или Б?». Только вопрос.", "none"),
    ".riddle": ("🧩", "Загадка", "Загадай одну загадку. Формат: сначала сама загадка, затем с новой строки «Ответ: ...».", "none"),
}


@reg(*AI)
async def ai_cmd(c):
    emoji, title, system, mode = AI[c.cmd]
    if c.cmd == ".rewrite":
        t = (c.reply.text or c.reply.caption) if c.reply else ""
        if not t:
            return await c.edit("✍️ Ответь командой на сообщение: <code>.rewrite официально</code>")
        system = f"Перепиши текст в стиле: {c.arg or 'дружелюбнее'}. Верни только переписанный текст."
        prompt = t
    elif mode == "none":
        prompt = c.arg or "любая тема"
    else:
        prompt = c.src
        if not prompt:
            return await c.edit(f"{emoji} Формат: <code>{c.cmd} текст</code> (или ответь командой на сообщение)")
    await c.edit(f"{emoji} Думаю...")
    ans = esc((await D["ai"](prompt, system=system))[:3500])
    if c.cmd == ".riddle" and "Ответ:" in ans:
        q, a = ans.split("Ответ:", 1)
        ans = f"{q.strip()}\n\nОтвет: <tg-spoiler>{a.strip()}</tg-spoiler>"
    await c.edit(f"{emoji} <b>{title}</b>\n\n{ans}")


# ============================ ТЕКСТ ============================
MORSE_EN = {"a": ".-", "b": "-...", "c": "-.-.", "d": "-..", "e": ".", "f": "..-.", "g": "--.", "h": "....", "i": "..", "j": ".---",
            "k": "-.-", "l": ".-..", "m": "--", "n": "-.", "o": "---", "p": ".--.", "q": "--.-", "r": ".-.", "s": "...", "t": "-",
            "u": "..-", "v": "...-", "w": ".--", "x": "-..-", "y": "-.--", "z": "--..", "0": "-----", "1": ".----", "2": "..---",
            "3": "...--", "4": "....-", "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----."}
MORSE_RU = {"а": ".-", "б": "-...", "в": ".--", "г": "--.", "д": "-..", "е": ".", "ж": "...-", "з": "--..", "и": "..", "й": ".---",
            "к": "-.-", "л": ".-..", "м": "--", "н": "-.", "о": "---", "п": ".--.", "р": ".-.", "с": "...", "т": "-", "у": "..-",
            "ф": "..-.", "х": "....", "ц": "-.-.", "ч": "---.", "ш": "----", "щ": "--.-", "ъ": "--.--", "ы": "-.--", "ь": "-..-",
            "э": "..-..", "ю": "..--", "я": ".-.-", "ё": "."}
TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                    ["a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f",
                     "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))
LEET = {"a": "4", "e": "3", "i": "1", "o": "0", "s": "5", "t": "7", "а": "4", "е": "3", "о": "0", "з": "3", "б": "6", "в": "8", "я": "9"}


@reg(".upper", ".lower", ".title", ".vapor", ".strike", ".bq", ".leet", ".translit", ".morse", ".unmorse")
async def text_cmd(c):
    t, n = c.src, c.cmd
    if not t:
        return await c.edit(f"✍️ Формат: <code>{n} текст</code> (или ответь командой на сообщение)")
    if n == ".upper": r = esc(t.upper())
    elif n == ".lower": r = esc(t.lower())
    elif n == ".title": r = esc(t.title())
    elif n == ".vapor": r = esc("".join("\u3000" if ch == " " else chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" else ch for ch in t))
    elif n == ".strike": r = f"<s>{esc(t)}</s>"
    elif n == ".bq": r = f"<blockquote>{esc(t)}</blockquote>"
    elif n == ".leet": r = esc("".join(LEET.get(ch.lower(), ch) for ch in t))
    elif n == ".translit":
        r = esc("".join((TRANSLIT[ch.lower()].capitalize() if ch.isupper() else TRANSLIT[ch]) if ch.lower() in TRANSLIT else ch for ch in t))
    elif n == ".morse":
        table = {**MORSE_RU, **MORSE_EN}
        r = f"<code>{esc(' / '.join(' '.join(table[ch] for ch in w if ch in table) for w in t.lower().split()))}</code>"
    else:  # .unmorse: по умолчанию кириллица, «en ...» — латиница
        table = MORSE_EN if t.lower().startswith("en ") else MORSE_RU
        t = t[3:] if t.lower().startswith("en ") else t
        rev = {v: k for k, v in table.items() if k != "ё"}
        r = esc(" ".join("".join(rev.get(code, "?") for code in w.split()) for w in re.split(r"\s*/\s*", t.strip())))
    await c.edit(r)


# ============================ УТИЛИТЫ ============================
def _yw(n):
    return "лет" if 11 <= n % 100 <= 14 else "год" if n % 10 == 1 else "года" if 2 <= n % 10 <= 4 else "лет"


def _date(s):
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", s or "")
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y += 2000 if y < 100 and y < 50 else 1900 if y < 100 else 0
    try:
        return datetime.date(y, mo, d)
    except ValueError:
        return None


@reg(".age")
async def age_cmd(c):
    b = _date(c.arg)
    if not b or b > datetime.date.today():
        return await c.edit("🎂 Формат: <code>.age 15.03.2005</code>")
    t = datetime.date.today()
    years = t.year - b.year - ((t.month, t.day) < (b.month, b.day))
    try: nxt = b.replace(year=t.year)
    except ValueError: nxt = datetime.date(t.year, 3, 1)
    if nxt < t:
        try: nxt = b.replace(year=t.year + 1)
        except ValueError: nxt = datetime.date(t.year + 1, 3, 1)
    left = (nxt - t).days
    await c.edit(f"🎂 <b>Возраст:</b> {years} {_yw(years)}\n📅 Прожито дней: <b>{(t - b).days}</b>\n🎉 До дня рождения: <b>{left}</b> дн." + (" — СЕГОДНЯ! 🥳" if left == 0 else ""))


@reg(".countdown")
async def countdown_cmd(c):
    d = _date(c.arg)
    if not d:
        return await c.edit("⏳ Формат: <code>.countdown 31.12.2026 Новый год</code>")
    title = esc(re.sub(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}", "", c.arg).strip() or "Событие")
    n = (d - datetime.date.today()).days
    await c.edit(f"⏳ <b>{title}</b>\n\n" + (f"Осталось: <b>{n}</b> дн." if n > 0 else "Это уже сегодня! 🎉" if n == 0 else f"Прошло: <b>{-n}</b> дн."))


@reg(".wiki")
async def wiki_cmd(c):
    if not c.arg:
        return await c.edit("📖 Формат: <code>.wiki тема</code>")
    try:
        url = "https://ru.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(c.arg.strip().replace(" ", "_"), safe="")
        d = await D["http_json"](url, headers={"User-Agent": "VoxBot/1.0 (telegram bot)"})
        ext = d.get("extract")
        if not ext or d.get("type") == "disambiguation":
            return await c.edit("📖 Ничего конкретного не нашёл. Уточни запрос.")
        link = (d.get("content_urls") or {}).get("desktop", {}).get("page", "")
        await c.edit(f"📖 <b>{esc(d.get('title', c.arg))}</b>\n\n{esc(ext[:900])}" + (f"\n\n<a href='{esc(link)}'>Читать в Википедии</a>" if link else ""))
    except Exception:
        await c.edit("📖 Не удалось получить статью.")


# ============================ ИГРЫ ============================
DICES = {".darts": "DART", ".bowling": "BOWLING", ".football": "FOOTBALL", ".basket": "BASKETBALL"}


@reg(*DICES)
async def dice_cmd(c):
    emoji = getattr(DiceEmoji, DICES[c.cmd], DiceEmoji.DICE)
    await D["bot"].send_dice(c.chat_id, emoji=emoji, business_connection_id=c.cid)


@reg(".duel")
async def duel_cmd(c):
    bot = D["bot"]
    a = await bot.send_dice(c.chat_id, emoji=DiceEmoji.DICE, business_connection_id=c.cid)
    b = await bot.send_dice(c.chat_id, emoji=DiceEmoji.DICE, business_connection_id=c.cid)
    await asyncio.sleep(4.5)
    va, vb = a.dice.value, b.dice.value
    res = "🤝 Ничья!" if va == vb else "🏆 Победил первый кубик!" if va > vb else "🏆 Победил второй кубик!"
    await c.m.reply(f"⚔️ <b>Дуэль:</b> {va} vs {vb}\n<b>{res}</b>")


# ============================ ГОЛОС ============================
FX = {
    "бас": "aresample=48000,asetrate=36000,atempo=1.3333,aresample=48000,bass=g=8",
    "хелий": "aresample=48000,asetrate=72000,atempo=0.6667,aresample=48000",
    "белка": "aresample=48000,asetrate=86400,atempo=0.5556,aresample=48000",
    "робот": "aresample=48000,afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75",
    "эхо": "aresample=48000,aecho=0.8:0.9:500|1000:0.3|0.2",
    "быстро": "atempo=1.5",
    "медленно": "atempo=0.7",
    "телефон": "highpass=f=400,lowpass=f=3400,acompressor",
    "реверс": "areverse",
    "громко": "volume=2.5,alimiter=limit=0.95",
    "хор": "chorus=0.5:0.9:50|60|40:0.4|0.32|0.3:0.25|0.4|0.3:2|2.3|1.3",
}


def _audio_of(msg):
    return msg and (msg.voice or msg.audio or msg.video_note or msg.video)


async def _convert(c, af, as_voice, label):
    """Скачать реплай, прогнать через ffmpeg, отправить голосовым (ogg/opus) или mp3-аудио."""
    bot, run_ff, tmp = D["bot"], D["run_ff"], D["tmp"]
    media = _audio_of(c.reply)
    src_p, ogg, mp3 = tmp("in.bin"), tmp("out.ogg"), tmp("out.mp3")
    await c.edit(f"🎛 {label}...")
    try:
        await bot.download(media.file_id, destination=src_p)
        pre = ["-i", src_p, "-vn"] + (["-af", af] if af else [])
        if as_voice and await run_ff(pre + ["-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", "48k", ogg]):
            await bot.send_voice(c.chat_id, FSInputFile(ogg), business_connection_id=c.cid)
        elif await run_ff(pre + ["-c:a", "libmp3lame", "-q:a", "4", mp3]):
            await bot.send_audio(c.chat_id, FSInputFile(mp3), business_connection_id=c.cid)
        else:
            return await c.edit(f"⚠️ Не получилось обработать: {esc(run_ff.err or 'неизвестная ошибка')}")
        await c.drop()
    except Exception as e:
        await c.edit(f"⚠️ Ошибка: {esc(str(e))[:200]}")
    finally:
        for f in (src_p, ogg, mp3):
            if os.path.exists(f):
                os.remove(f)


@reg(".voicefx")
async def voicefx_cmd(c):
    if not _audio_of(c.reply):
        return await c.edit("🎛 Ответь командой на голосовое, кружок или аудио.\n<b>Эффекты:</b> " + ", ".join(FX))
    fx = (c.arg or "бас").lower().strip()
    if fx not in FX:
        return await c.edit("🎛 Нет такого эффекта.\n<b>Доступно:</b> " + ", ".join(FX))
    await _convert(c, FX[fx], True, f"Накладываю эффект «{fx}»")


@reg(".tomp3", ".tovoice")
async def convert_cmd(c):
    if not _audio_of(c.reply):
        return await c.edit(f"🎛 Ответь командой {c.cmd} на голосовое, кружок, видео или аудио.")
    await _convert(c, "", c.cmd == ".tovoice", "Конвертирую")


# ============================ ФОТО ============================
def _font(size):
    for n in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try: return ImageFont.truetype(n, size)
        except Exception: pass
    try: return ImageFont.load_default(size=size)
    except Exception: return ImageFont.load_default()


def _fx(im, n):
    if n in ("чб", "bw"): return ImageOps.grayscale(im).convert("RGB")
    if n in ("сепия", "sepia"): return ImageOps.colorize(ImageOps.grayscale(im), "#2b1a08", "#f3deb5")
    if n in ("инверт", "invert"): return ImageOps.invert(im)
    if n in ("размытие", "blur"): return im.filter(ImageFilter.GaussianBlur(max(4, im.width // 80)))
    if n in ("резкость", "sharp"): return im.filter(ImageFilter.UnsharpMask(radius=3, percent=250))
    if n in ("зеркало", "mirror"): return ImageOps.mirror(im)
    if n in ("пиксели", "pixel"):
        w, h = im.size
        return im.resize((max(8, w // 24), max(8, h // 24)), Image.NEAREST).resize((w, h), Image.NEAREST)
    if n in ("контраст", "contrast"): return ImageEnhance.Contrast(im).enhance(1.8)
    if n in ("рельеф", "emboss"): return im.filter(ImageFilter.EMBOSS)
    if n in ("контур", "edges"): return im.filter(ImageFilter.FIND_EDGES)
    return None


PHOTO_FX = "чб, сепия, инверт, размытие, резкость, зеркало, пиксели, контраст, рельеф, контур"


def _meme(src, out, top, bottom):
    im = Image.open(src).convert("RGB"); d = ImageDraw.Draw(im); W, H_ = im.size

    def put(text, at_bottom):
        if not text:
            return
        text = text.upper(); size = max(18, W // 9)
        while True:
            f = _font(size); sw = max(2, size // 12)
            bb = d.textbbox((0, 0), text, font=f, stroke_width=sw)
            if bb[2] - bb[0] <= W - 20 or size <= 14:
                break
            size -= 2
        x = (W - (bb[2] - bb[0])) // 2 - bb[0]
        y = (H_ - (bb[3] - bb[1]) - 15 - bb[1]) if at_bottom else (10 - bb[1])
        d.text((x, y), text, font=f, fill="white", stroke_width=sw, stroke_fill="black")

    put(top, False); put(bottom, True)
    im.save(out, quality=92)


@reg(".photofx", ".meme")
async def photo_cmd(c):
    if not HAS_PIL:
        return await c.edit("⚠️ Pillow не установлен.")
    if not c.reply or not c.reply.photo:
        return await c.edit("🖼 Ответь командой на фото.\n" + ("<code>.photofx сепия</code>\nЭффекты: " + PHOTO_FX if c.cmd == ".photofx" else "<code>.meme верхний текст | нижний текст</code>"))
    bot, tmp = D["bot"], D["tmp"]
    effect = c.arg.lower().strip()
    if c.cmd == ".photofx" and not _fx(Image.new("RGB", (64, 64)), effect):
        return await c.edit("🖼 Эффекты: " + PHOTO_FX)
    await c.edit("🖼 Обрабатываю...")
    src_p, out_p = tmp("pf.jpg"), tmp("pf_out.jpg")
    try:
        await bot.download(c.reply.photo[-1].file_id, destination=src_p)
        if c.cmd == ".photofx":
            def run():
                _fx(Image.open(src_p).convert("RGB"), effect).convert("RGB").save(out_p, quality=92)
        else:
            top, _, bottom = c.arg.partition("|")
            def run():
                _meme(src_p, out_p, top.strip(), bottom.strip())
        await asyncio.to_thread(run)
        await bot.send_photo(c.chat_id, FSInputFile(out_p), business_connection_id=c.cid)
        await c.drop()
    except Exception as e:
        await c.edit(f"⚠️ {esc(str(e))[:200]}")
    finally:
        for f in (src_p, out_p):
            if os.path.exists(f):
                os.remove(f)

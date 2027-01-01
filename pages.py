"""Тексты разделов бота: команды по категориям, справка, «что умеет Vox»."""

CMD_PAGES = {
    "ai": """<b>🤖 ИИ</b>

<code>.ai вопрос</code> — спросить DeepSeek
<code>.autoai</code> — автоответы за тебя в чате
<code>.summary</code> — пересказ последних сообщений чата (придёт тебе в личку)
<code>.tr en Привет</code> — перевод
<code>.language en</code> — автоперевод твоих сообщений
<code>.fix</code> — исправить ошибки в тексте (реплаем или с текстом)
<code>.rewrite официально</code> — переписать сообщение в другом стиле (реплаем)
<code>.tldr</code> — сжать длинный текст
<code>.explain</code> — объяснить простыми словами
<code>.suggest</code> — 3 варианта ответа на сообщение (реплаем)
<code>.poem тема</code> — стих
<code>.tale тема</code> — мини-рассказ
<code>.define слово</code> — значение слова
<code>.cook яйца сыр</code> — что приготовить
<code>.name тема</code> — идеи названий и ников
<code>.idea запрос</code> — идеи
<code>.tarot вопрос</code> — расклад Таро
<code>.dream сон</code> — сонник
<code>.horo овен</code> — гороскоп
<code>.joke</code> · <code>.fact</code> — шутка · факт
<code>.roast</code> · <code>.compliment</code> — подколка · комплимент
<code>.wyr</code> — «что выберешь?»
<code>.riddle</code> — загадка
<code>.img описание</code> — генерация картинки""",

    "text": """<b>✍️ Работа с текстом</b>

<b>Включаются на весь чат:</b>
<code>.bold</code> <code>.italic</code> <code>.underline</code> <code>.monospace</code> — оформление
<code>.kawaii</code> — каваи-смайлы
<code>.clone</code> — повтор сообщений собеседника

<b>Разово (текстом или реплаем):</b>
<code>.upper</code> <code>.lower</code> <code>.title</code> — регистр
<code>.mock</code> — сАрКаЗм
<code>.clap</code> — 👏 между 👏 словами
<code>.vapor</code> — ｗｉｄｅ шрифт
<code>.strike</code> — зачёркнутый
<code>.spoiler</code> — скрытый текст
<code>.bq</code> — цитата
<code>.leet</code> — l33t-стиль
<code>.translit</code> — транслит
<code>.morse</code> · <code>.unmorse</code> — азбука Морзе
<code>.reverse</code> — перевернуть
<code>.count</code> — символов и слов
<code>.type</code> — печатает по буквам
<code>.secret</code> — спрятанное сообщение
<code>.b64</code> · <code>.unb64</code> — Base64
<code>.fix</code> · <code>.rewrite</code> · <code>.tr</code> — с помощью ИИ""",

    "games": """<b>🎮 Игры</b>

<code>.xo</code> — крестики-нолики кнопками
<code>.mins</code> — сапёр по очереди
<code>.quiz</code> — викторина (100 вопросов, без повторов)
<code>.tod</code> — правда или действие (по 100 карточек)
<code>.guess 100</code> — угадай число
<code>.duel</code> — дуэль кубиков
<code>.rps камень</code> — камень/ножницы/бумага
<code>.dice</code> — кубик
<code>.slots</code> · <code>.casino</code> — слот-машина
<code>.roulette</code> — русская рулетка
<code>.darts</code> · <code>.bowling</code> · <code>.football</code> · <code>.basket</code> — спортивные мини-игры
<code>.flip</code> — орёл/решка · <code>.coin</code> — монетка\n<code>.number 1 100</code> — случайное число
<code>.wyr</code> — дилемма дня · <code>.riddle</code> — загадка
<code>.8ball</code> — шар предсказаний
<code>.choose а | б | в | ...</code> — выбор из 2–30 вариантов\n<code>.coin</code> — орёл или решка\n<code>.number 1 100</code> — случайное число\n<code>.dicebattle</code> — дуэль кубиков с Vox""",

    "voice": """<b>🎙 Голос</b>

<code>.tts текст</code> — текст в голосовое (русский)
<code>.tts en Hello</code> — другой язык: en, uk, de, fr, es, it, pt, tr, pl, ja, ko, zh-cn, ar, hi
<code>.voicefx бас</code> — эффект на голосовое (реплаем)

<b>Эффекты:</b> бас, хелий, белка, робот, эхо, быстро, медленно, телефон, реверс, громко, хор

<code>.tomp3</code> — голосовое/кружок/видео в mp3
<code>.tovoice</code> — аудио или видео в голосовое
<code>.circle</code> · <code>.round</code> — видео в кружок""",

    "media": """<b>🖼 Медиа</b>

<code>.img описание</code> — генерация картинки
<code>.photofx сепия</code> — эффект на фото (реплаем)
<b>Эффекты:</b> чб, сепия, инверт, размытие, резкость, зеркало, пиксели, контраст, рельеф, контур
<code>.meme верх | низ</code> — мем из фото (реплаем)
<code>.watermark текст</code> — водяной знак
<code>.story</code> — сетка 3×3 из фото
<code>.circle</code> · <code>.round</code> — видео в кружок
<code>.qr текст</code> — QR-код
<code>.tt</code> · <code>.inst</code> · <code>.yt ссылка</code> — скачать видео
<code>.music запрос</code> — скачать музыку""",

    "utils": """<b>🛠 Утилиты</b>

<code>.calc 2+2*5</code> — калькулятор
<code>.convert 100 usd rub</code> — валюты
<code>.crypto 1 btc usd</code> — курс крипты
<code>.weather Москва</code> — погода
<code>.time Москва</code> — время в городе · <code>.now</code> — UTC
<code>.wiki тема</code> — статья из Википедии
<code>.age 15.03.2005</code> — возраст и дни до ДР
<code>.countdown 31.12.2026 Новый год</code> — обратный отсчёт
<code>.random 1 100</code> — случайное число
<code>.password 16</code> · <code>.genpass 16</code> — пароли
<code>.uuid</code> — уникальный ID
<code>.short ссылка</code> — сократить ссылку
<code>.color</code> — случайный цвет
<code>.rate что-то</code> — оценка от 0 до 10
<code>.ship</code> — совместимость (реплаем)""",

    "info": """<b>📊 Инфо и статистика</b>

<code>.help</code> — список команд
<code>.ping</code> — проверка связи
<code>.online</code> — вечный онлайн
<code>.stats</code> — статистика чата
<code>.activity</code> — активность чата по часам
<code>.words</code> — любимые слова чата
<code>.top</code> — топ чатов
<code>.info</code> — инфо о пользователе (реплаем)
<code>.who</code> — WHOIS
<code>.ask</code> — ссылка для анонимных вопросов

<b>В боте:</b> /top — топ приглашающих · /profile — твой профиль""",

    "personal": """<b>🗂 Личное (приходит только тебе)</b>

<code>.remind 30m купить хлеб</code> — напоминание (s, m, h, d)
<code>.remind list</code> — список · <code>.remind del 3</code>
<code>.note текст</code> — заметка · <code>.note</code> — все заметки · <code>.note del 3</code>
<code>.afk текст</code> — автоответчик «меня нет», повтор — выключить
<code>.summary</code> — AI-пересказ чата
Команда в чате сразу удаляется, собеседник ничего не видит.""",

    "mod": """<b>🛡 Модерация</b>

<code>.mute</code> · <code>.unmute</code> — мут собеседника (реплаем)
<code>.pin</code> · <code>.unpin</code> — закреп
<code>.spam 10 текст</code> — повтор сообщения
<code>.stop</code> — остановить спам
<code>.del 5</code> — удалить свои сообщения
<code>.troll</code> — подколки на сообщения собеседника""",

    "fun": """<b>😄 Веселье</b>

<code>.fuck</code> · <code>.love</code> · <code>.gay</code> — анимации
<code>.podkat</code> — подкат
<code>.troll</code> — ответы-подколки
<code>.quote</code> — цитата дня
<code>.8ball вопрос</code> — шар предсказаний
<code>.roast</code> · <code>.compliment</code> — подколка · комплимент
<code>.ship</code> — совместимость
<code>.photofx</code> · <code>.meme</code> — приколы с фото
<code>.voicefx</code> — смешные голоса""",

    "profile": """<b>👤 Профиль</b>

<code>.copytg</code> — скопировать профиль по реплаю
<code>.who</code> — WHOIS
<code>.info</code> — информация о пользователе""",
}

HELP_BUSINESS = """📜 <b>Команды Vox</b>

<b>🤖 ИИ:</b> .ai .autoai .summary .tr .language .fix .rewrite .tldr .explain .suggest .poem .tale .define .cook .name .idea .tarot .dream .horo .joke .fact .roast .compliment .wyr .riddle .img
<b>✍️ Текст:</b> .bold .italic .underline .monospace .kawaii .clone .upper .lower .title .mock .clap .vapor .strike .spoiler .bq .leet .translit .morse .unmorse .reverse .count .type .secret .b64 .unb64
<b>🎮 Игры:</b> .xo .mins .quiz .tod .guess .duel .rps .dice .slots .casino .roulette .darts .bowling .football .basket .flip .8ball .choose
<b>🎙 Голос:</b> .tts .voicefx .tomp3 .tovoice .circle .round
<b>🖼 Медиа:</b> .img .photofx .meme .watermark .story .qr .tt .inst .yt .music
<b>🛠 Утилиты:</b> .calc .convert .crypto .weather .time .now .wiki .age .countdown .random .password .genpass .uuid .short .color .rate .ship
<b>📊 Инфо:</b> .help .ping .online .stats .activity .words .top .info .who .ask
<b>🗂 Личное:</b> .remind .note .afk .summary
<b>🛡 Модерация:</b> .mute .unmute .pin .unpin .spam .stop .del .troll
<b>😄 Веселье:</b> .fuck .love .gay .podkat .quote

Подробности по разделам — в боте: /help"""

INFO_TEXT = """📖 <b>Что умеет Vox</b>

🕵️ <b>Анти-удаление и анти-правка.</b> Ловит удалённые сообщения, фото, видео, голосовые и кружки, показывает «было → стало».
📱 <b>Vox App.</b> Архив удалённого и изменённого, поиск, фильтры, статистика и профиль в одном приложении.
🤖 <b>ИИ.</b> Ответы, перевод, исправление текста, пересказ чата, подсказки ответов, стихи, идеи, Таро и многое другое.
✍️ <b>Текст.</b> Оформление, регистр, сарказм, транслит, Морзе, зашифровка и автоперевод.
🎮 <b>Игры.</b> Крестики-нолики, сапёр, викторина на 100 вопросов, правда или действие, угадай число, дуэли и мини-игры.
🎙 <b>Голос.</b> Текст в речь на 15 языках и 11 голосовых эффектов.
🖼 <b>Медиа.</b> Эффекты на фото, мемы, водяные знаки, QR, кружки, скачивание видео и музыки.
🗂 <b>Личное.</b> Напоминания, заметки и автоответчик, которые видишь только ты.
🎭 <b>Анонимные вопросы.</b> Своя ссылка, а ответы приходят прямо автору вопроса.
💎 <b>Подписка.</b> Оплата звёздами, ежедневный бонус с серией и рефералка.

🎁 Новым пользователям — <b>3 дня (72 часа) бесплатного пробного доступа</b> с момента первого запуска."""

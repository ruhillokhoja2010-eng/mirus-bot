import os, html, random, base64, asyncio, sqlite3, re, urllib.parse
from datetime import datetime, timedelta, date

import aiohttp
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.enums import ChatAction
from gtts import gTTS
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from flask import Flask
import threading

BOT_TOKEN = os.getenv("BOT_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_KEY")
DB_FILE = "mirus.db"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# ============ WEB (keep-alive для хостинга) ============
app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is alive!"

def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# ============ БАЗА ============
def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'ru', premium_until TEXT,
        msg_date TEXT, msg_count INTEGER DEFAULT 0, img_date TEXT, img_count INTEGER DEFAULT 0)""")
    conn.execute("CREATE TABLE IF NOT EXISTS site_usage (user_id INTEGER, date TEXT, count INTEGER, PRIMARY KEY (user_id, date))")
    conn.execute("CREATE TABLE IF NOT EXISTS ppt_usage (user_id INTEGER, date TEXT, count INTEGER, PRIMARY KEY (user_id, date))")
    conn.commit()
    conn.close()

def get_lang(user_id, tg_lang=None):
    conn = get_db()
    row = conn.execute("SELECT lang FROM users WHERE user_id=?", (user_id,)).fetchone()
    conn.close()
    if row and row["lang"]:
        return row["lang"]
    if tg_lang:
        if tg_lang.startswith("tg"): return "tj"
        if tg_lang.startswith("uz"): return "uz"
        if tg_lang.startswith("en"): return "en"
    return "ru"

def set_lang(user_id, lang):
    conn = get_db()
    conn.execute("INSERT INTO users (user_id, lang) VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang", (user_id, lang))
    conn.commit()
    conn.close()

def is_premium(user_id):
    conn = get_db()
    row = conn.execute("SELECT premium_until FROM users WHERE user_id=?", (user_id,)).fetchone()
    conn.close()
    if not row or not row["premium_until"]:
        return False
    try:
        return datetime.fromisoformat(row["premium_until"]) > datetime.now()
    except ValueError:
        return False

def get_premium_until(user_id):
    conn = get_db()
    row = conn.execute("SELECT premium_until FROM users WHERE user_id=?", (user_id,)).fetchone()
    conn.close()
    return row["premium_until"] if row else None

def add_premium(user_id, days):
    conn = get_db()
    row = conn.execute("SELECT premium_until FROM users WHERE user_id=?", (user_id,)).fetchone()
    base = datetime.now()
    if row and row["premium_until"]:
        try:
            old = datetime.fromisoformat(row["premium_until"])
            if old > base:
                base = old
        except ValueError:
            pass
    new = base + timedelta(days=days)
    conn.execute("INSERT INTO users (user_id, premium_until) VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET premium_until=excluded.premium_until",
                 (user_id, new.isoformat()))
    conn.commit()
    conn.close()
    return new

def check_msg_limit(user_id):
    if is_premium(user_id):
        return True
    today = str(date.today())
    conn = get_db()
    row = conn.execute("SELECT msg_date, msg_count FROM users WHERE user_id=?", (user_id,)).fetchone()
    if not row or row["msg_date"] != today:
        conn.execute("INSERT INTO users (user_id, msg_date, msg_count) VALUES (?,?,1) ON CONFLICT(user_id) DO UPDATE SET msg_date=excluded.msg_date, msg_count=1",
                     (user_id, today))
        conn.commit(); conn.close()
        return True
    if row["msg_count"] >= 300:
        conn.close()
        return False
    conn.execute("UPDATE users SET msg_count=msg_count+1 WHERE user_id=?", (user_id,))
    conn.commit(); conn.close()
    return True

def check_img_limit(user_id):
    if is_premium(user_id):
        return True
    today = str(date.today())
    conn = get_db()
    row = conn.execute("SELECT img_date, img_count FROM users WHERE user_id=?", (user_id,)).fetchone()
    if not row or row["img_date"] != today:
        conn.execute("INSERT INTO users (user_id, img_date, img_count) VALUES (?,?,1) ON CONFLICT(user_id) DO UPDATE SET img_date=excluded.img_date, img_count=1",
                     (user_id, today))
        conn.commit(); conn.close()
        return True
    if row["img_count"] >= 10:
        conn.close()
        return False
    conn.execute("UPDATE users SET img_count=img_count+1 WHERE user_id=?", (user_id,))
    conn.commit(); conn.close()
    return True

def check_site_limit(user_id):
    if is_premium(user_id):
        return True
    today = str(date.today())
    conn = get_db()
    row = conn.execute("SELECT count FROM site_usage WHERE user_id=? AND date=?", (user_id, today)).fetchone()
    cur = row[0] if row else 0
    if cur >= 2:
        conn.close()
        return False
    conn.execute("INSERT OR REPLACE INTO site_usage VALUES (?,?,?)", (user_id, today, cur + 1))
    conn.commit(); conn.close()
    return True

def get_site_left(user_id):
    if is_premium(user_id):
        return "♾️"
    today = str(date.today())
    conn = get_db()
    row = conn.execute("SELECT count FROM site_usage WHERE user_id=? AND date=?", (user_id, today)).fetchone()
    conn.close()
    return max(0, 2 - (row[0] if row else 0))

def check_ppt_limit(user_id):
    if is_premium(user_id):
        return True
    today = str(date.today())
    conn = get_db()
    row = conn.execute("SELECT count FROM ppt_usage WHERE user_id=? AND date=?", (user_id, today)).fetchone()
    cur = row[0] if row else 0
    if cur >= 1:
        conn.close()
        return False
    conn.execute("INSERT OR REPLACE INTO ppt_usage VALUES (?,?,?)", (user_id, today, cur + 1))
    conn.commit(); conn.close()
    return True

def get_ppt_left(user_id):
    if is_premium(user_id):
        return "♾️"
    today = str(date.today())
    conn = get_db()
    row = conn.execute("SELECT count FROM ppt_usage WHERE user_id=? AND date=?", (user_id, today)).fetchone()
    conn.close()
    return max(0, 1 - (row[0] if row else 0))

def arg_of(message, cmd):
    return (message.text or "")[len(cmd):].strip()

# ============ ИИ ============
LANG_INSTRUCTIONS = {
    "ru": "Отвечай на русском.",
    "tj": "Отвечай на таджикском.",
    "en": "Answer in English.",
    "uz": "O'zbek tilida javob ber.",
}

SYSTEM_BASE = (
    "Ты Mirus AI — умный, дружелюбный ИИ-ассистент. "
    "Никогда не называй модель, компанию-разработчика, провайдера или сервис, через который работаешь "
    "(в том числе Gemini, Google, OpenAI, ChatGPT, Pollinations). "
    "Если спросят, на чём ты работаешь или кто тебя создал, ответь, что ты ассистент Mirus AI "
    "и подробности технологии не раскрываются. "
    "Если спросят прямо, являешься ли ты ИИ, честно подтверди, что да. "
)

# Узкий фильтр: только названия провайдеров, без слов вроде «API», чтобы не портить технические ответы
BRAND_RE = re.compile(r"\b(gemini|openai|chatgpt|pollinations)\b", re.IGNORECASE)

def sanitize(text):
    if not text:
        return text
    return BRAND_RE.sub("Mirus AI", text)

async def ask_gemini(prompt, lang="ru", is_premium=False):
    system = SYSTEM_BASE + LANG_INSTRUCTIONS.get(lang, LANG_INSTRUCTIONS["ru"])
    full_prompt = system + "\n\n" + prompt

    # 1. Gemini (ключ в заголовке, не в URL)
    if GEMINI_KEY:
        payload = {
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {
                "maxOutputTokens": 3000 if is_premium else 1200,
                "temperature": 0.8,
            },
        }
        headers = {"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(GEMINI_URL, json=payload, headers=headers,
                                  timeout=aiohttp.ClientTimeout(total=60)) as r:
                    data = await r.json()
                    if "candidates" in data:
                        text = data["candidates"][0]["content"]["parts"][0]["text"]
                        return sanitize(text)
                    print("Gemini error:", data)
        except Exception as e:
            print("Gemini exception:", e)

    # 2. Запасной вариант без ключа (без указания модели)
    try:
        url = f"https://text.pollinations.ai/{urllib.parse.quote(full_prompt)}"
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=aiohttp.ClientTimeout(total=60)) as r:
                txt = await r.text()
                if txt and len(txt) > 5:
                    return sanitize(txt)
    except Exception as e:
        print("Fallback error:", e)

    return None

async def gen_image(prompt):
    seed = random.randint(1, 999999)
    url = (f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}"
           f"?width=1024&height=1024&seed={seed}&nologo=true")
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=aiohttp.ClientTimeout(total=60)) as r:
                if r.status == 200:
                    data = await r.read()
                    path = f"img_{seed}.jpg"
                    await asyncio.to_thread(lambda: open(path, "wb").write(data))
                    return path
    except Exception as e:
        print("Image error:", e)
    return None

# ============ КЛАВИАТУРЫ ============
def main_keyboard(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Сайт", callback_data="go_site"),
         InlineKeyboardButton(text="📊 Презентация", callback_data="go_ppt")],
        [InlineKeyboardButton(text="🎨 Картинка", callback_data="go_img"),
         InlineKeyboardButton(text="🎤 Голосовой", callback_data="go_voice")],
        [InlineKeyboardButton(text="👑 Premium — БЕЗЛИМИТ", callback_data="premium_menu")],
        [InlineKeyboardButton(text="🌍 Язык / Language", callback_data="lang_menu")],
    ])

def premium_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚡ 7 дней — 49 ⭐  Попробовать", callback_data="buy_7")],
        [InlineKeyboardButton(text="🔥 30 дней — 299 ⭐  ВЫГОДНО", callback_data="buy_30")],
        [InlineKeyboardButton(text="💎 90 дней — 499 ⭐  МАКСИМУМ", callback_data="buy_90")],
        [InlineKeyboardButton(text="🌐 Сделай мне сайт!", callback_data="want_site")],
    ])

def lang_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang_ru"),
         InlineKeyboardButton(text="🇹🇯 Тоҷикӣ", callback_data="lang_tj")],
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="lang_en"),
         InlineKeyboardButton(text="🇺🇿 O'zbek", callback_data="lang_uz")],
    ])

# ============ КОМАНДЫ ============
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    lang = get_lang(message.from_user.id, message.from_user.language_code)
    await message.answer(
        "👋 <b>Привет! Я Mirus AI</b> ✨\n\nЯ умею:\n💬 Отвечать на вопросы\n🎨 Рисовать картинки\n"
        "🌐 Делать САЙТЫ\n📊 Делать ПРЕЗЕНТАЦИИ\n🎤 Понимать голосовые\n\nПросто напиши мне что-нибудь!\n\n"
        "🎁 <b>Твой подарок:</b> 300 сообщений + 10 картинок + 2 сайта + 1 презентация бесплатно!\n\n"
        "👑 Хочешь БЕЗЛИМИТ? Жми ниже 👇",
        reply_markup=main_keyboard(lang), parse_mode="HTML")
    await message.answer(
        "👑 <b>Premium — от 49 ⭐, дешевле шоколадки!</b>\nБезлимит всё: сообщения, картинки, сайты, презентации.",
        reply_markup=premium_keyboard(), parse_mode="HTML")

@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "📖 <b>Команды Mirus AI:</b>\n\n💬 Просто напиши вопрос — я отвечу\n"
        "🎨 <code>/img кот в космосе</code> — картинка\n"
        "🌐 <code>/site кофейня</code> — сайт (бесплатно 2, Premium безлимит)\n"
        "📊 <code>/ppt история Таджикистана</code> — презентация (бесплатно 1, Premium безлимит)\n"
        "👑 <code>/premium</code> — Premium\n🌍 <code>/lang</code> — язык",
        parse_mode="HTML")

@dp.message(Command("lang"))
async def cmd_lang(message: types.Message):
    await message.answer("🌍 Выбери язык / Забонро интихоб кун:", reply_markup=lang_keyboard())

@dp.message(Command("premium"))
async def cmd_premium(message: types.Message):
    user_id = message.from_user.id
    if is_premium(user_id):
        until = get_premium_until(user_id)
        try:
            until_str = datetime.fromisoformat(until).strftime("%d.%m.%Y")
        except (ValueError, TypeError):
            until_str = until
        await message.answer(f"👑 <b>У тебя уже Premium до {until_str}!</b>\nТы — легенда ❤️",
                             reply_markup=main_keyboard(get_lang(user_id)), parse_mode="HTML")
        return
    await message.answer(
        "🚀 <b>MIRUS AI PREMIUM — ЛУЧШАЯ ВЕРСИЯ</b> 🚀\n\n👑 <b>ЧТО В PREMIUM:</b>\n\n"
        "🧠 <b>Лучшая модель Mirus AI Pro</b>\n⚡ <b>Мгновенные ответы</b>\n💬 <b>Сообщения — БЕЗЛИМИТ</b>\n"
        "🎨 <b>Картинки — БЕЗЛИМИТ</b>\n🌐 <b>Сайты — БЕЗЛИМИТ</b> (бесплатно всего 2)\n"
        "📊 <b>Презентации — БЕЗЛИМИТ</b> (бесплатно всего 1)\n🎤 <b>Голосовые ответы</b>\n📝 <b>Длинные ответы</b>\n\n"
        "🆚 <b>Бесплатно vs Premium:</b>\nБесплатно: 300 💬 / 10 🎨 / 2 🌐 / 1 📊\nPremium: <b>♾️ ВСЁ БЕЗЛИМИТ</b>",
        reply_markup=premium_keyboard(), parse_mode="HTML")

@dp.callback_query(F.data == "premium_menu")
async def cb_premium_menu(callback: CallbackQuery):
    await callback.message.answer(
        "👑 <b>Mirus AI Premium — Твой безлимит</b>\n\n💬 Сообщения — БЕЗЛИМИТ\n🎨 Картинки — БЕЗЛИМИТ\n"
        "🌐 Сайты — БЕЗЛИМИТ\n📊 Презентации — БЕЗЛИМИТ\n🧠 Лучшая модель\n⚡ Быстрые ответы\n\n"
        "🔥 От 49 ⭐ — дешевле шоколадки!",
        reply_markup=premium_keyboard(), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data.startswith("lang_"))
async def cb_lang(callback: CallbackQuery):
    lang = callback.data.replace("lang_", "")
    set_lang(callback.from_user.id, lang)
    names = {"ru": "Русский 🇷🇺", "tj": "Тоҷикӣ 🇹🇯", "en": "English 🇬🇧", "uz": "O'zbek 🇺🇿"}
    await callback.message.answer(f"✅ Язык: {names.get(lang, lang)}")
    await callback.answer()

@dp.callback_query(F.data == "go_site")
async def cb_go_site(callback: CallbackQuery):
    await callback.message.answer("🌐 Напиши: <code>/site кофейня в Худжанде</code>", parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "go_ppt")
async def cb_go_ppt(callback: CallbackQuery):
    await callback.message.answer("📊 Напиши: <code>/ppt история Таджикистана</code>", parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "go_img")
async def cb_go_img(callback: CallbackQuery):
    await callback.message.answer("🎨 Напиши: <code>/img кот в космосе</code>", parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "go_voice")
async def cb_go_voice(callback: CallbackQuery):
    await callback.message.answer("🎤 Просто отправь голосовое — я пойму и отвечу!")
    await callback.answer()

@dp.callback_query(F.data == "want_site")
async def cb_want_site(callback: CallbackQuery):
    await callback.message.answer(
        "🌐 <b>Хочешь сайт? Легко!</b>\n\nНапиши:\n<i>«/site сделай сайт для кафе»</i>\n\n"
        "А в Premium я сделаю его <b>в 3 раза подробнее!</b>",
        reply_markup=premium_keyboard(), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "lang_menu")
async def cb_lang_menu(callback: CallbackQuery):
    await callback.message.answer("🌍 Выбери язык:", reply_markup=lang_keyboard())
    await callback.answer()

# ============ ПОКУПКА ============
@dp.callback_query(F.data.startswith("buy_"))
async def cb_buy(callback: CallbackQuery):
    days_map = {"buy_7": (7, 49, "7 дней"), "buy_30": (30, 299, "30 дней"), "buy_90": (90, 499, "90 дней")}
    days, stars, label = days_map[callback.data]
    await callback.message.answer_invoice(
        title=f"Mirus AI Premium — {label}",
        description="Безлимит: сообщения, картинки, сайты, презентации. Лучшая модель, быстрые ответы!",
        payload=f"premium_{days}",
        provider_token="",
        currency="XTR",
        prices=[types.LabeledPrice(label=f"Premium {label}", amount=stars)],
    )
    await callback.answer()

@dp.pre_checkout_query()
async def pre_checkout(q: types.PreCheckoutQuery):
    await q.answer(ok=True)

@dp.message(F.successful_payment)
async def success_pay(message: types.Message):
    days = int(message.successful_payment.invoice_payload.split("_")[1])
    new_until = add_premium(message.from_user.id, days)
    await message.answer(
        "🎉 <b>ДОБРО ПОЖАЛОВАТЬ В PREMIUM!</b> 👑\n\nТеперь у тебя:\n✅ Безлимит сообщений\n"
        "✅ Безлимит картинок\n✅ Безлимит сайтов\n✅ Безлимит презентаций\n\n"
        f"Premium до: <b>{new_until.strftime('%d.%m.%Y')}</b>\n\nНапиши мне что-нибудь — проверим силу Premium 😎",
        parse_mode="HTML")

# ============ САЙТ ============
@dp.message(Command("site"))
async def cmd_site(message: types.Message):
    prompt = arg_of(message, "/site")
    if not prompt:
        left = get_site_left(message.from_user.id)
        await message.answer(
            "🌐 <b>Создание сайтов — Mirus AI</b>\n\nНапиши:\n<code>/site кофейня в Худжанде, меню, красиво</code>\n\n"
            f"У тебя осталось сайтов сегодня: <b>{left}</b>\n\n👑 В Premium — <b>БЕЗЛИМИТ сайтов!</b>",
            reply_markup=premium_keyboard(), parse_mode="HTML")
        return
    if not check_site_limit(message.from_user.id):
        await message.answer(
            "😅 <b>Твои 2 бесплатных сайта закончились!</b>\n\nХочешь делать сайты <b>БЕЗЛИМИТ?</b>\n\n"
            "👑 В Premium:\n🌐 Сайты — БЕЗЛИМИТ\n📊 Презентации — БЕЗЛИМИТ\n💬 Сообщения — БЕЗЛИМИТ\n"
            "🎨 Картинки — БЕЗЛИМИТ\n\n🔥 Всего 49 ⭐ — и делай сайты всю ночь! 👇",
            reply_markup=premium_keyboard(), parse_mode="HTML")
        return

    lang = get_lang(message.from_user.id, message.from_user.language_code)
    await message.answer(f"🌐 Делаю твой сайт: <b>{html.escape(prompt)}</b>... ⏳", parse_mode="HTML")
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    site_prompt = (
        f"Сделай ПОЛНЫЙ готовый сайт в ОДНОМ HTML файле. Тема: {prompt}. Включи CSS внутри <style>, "
        "JS внутри <script>. Дизайн современный, красивый, с картинками из unsplash, с анимациями, "
        "мобильная версия. Верни ТОЛЬКО код HTML, без объяснений, без ```."
    )
    html_code = await ask_gemini(site_prompt, lang, is_premium=is_premium(message.from_user.id))
    if not html_code or "<html" not in html_code.lower():
        await message.answer("Не получилось, попробуй ещё раз 🙏")
        return

    html_code = html_code.replace("```html", "").replace("```", "").strip()
    filename = f"site_{message.from_user.id}.html"
    await asyncio.to_thread(lambda: open(filename, "w", encoding="utf-8").write(html_code))
    await message.answer_document(
        types.FSInputFile(filename),
        caption=(f"✅ <b>Готов! Твой сайт: {html.escape(prompt)}</b>\n\n1. Скачай файл\n2. Открой в браузере\n3. Готово!\n\n"
                 f"Осталось сайтов сегодня: <b>{get_site_left(message.from_user.id)}</b>\n👑 Хочешь безлимит? /premium"),
        parse_mode="HTML")
    try:
        os.remove(filename)
    except OSError:
        pass

# ============ ПРЕЗЕНТАЦИЯ ============
@dp.message(Command("ppt"))
async def cmd_ppt(message: types.Message):
    prompt = arg_of(message, "/ppt")
    if not prompt:
        left = get_ppt_left(message.from_user.id)
        await message.answer(
            "📊 <b>Создание презентаций — Mirus AI</b>\n\nНапиши:\n<code>/ppt история Таджикистана, 7 слайдов</code>\n\n"
            f"У тебя осталось презентаций сегодня: <b>{left}</b>\n\n👑 В Premium — <b>БЕЗЛИМИТ!</b>",
            reply_markup=premium_keyboard(), parse_mode="HTML")
        return
    if not check_ppt_limit(message.from_user.id):
        await message.answer(
            "😅 <b>Твоя 1 бесплатная презентация закончилась!</b>\n\nХочешь <b>БЕЗЛИМИТ?</b>\n\n"
            "👑 В Premium:\n📊 Презентации — БЕЗЛИМИТ\n🌐 Сайты — БЕЗЛИМИТ\n💬 Сообщения — БЕЗЛИМИТ\n"
            "🎨 Картинки — БЕЗЛИМИТ\n\n🔥 Всего 49 ⭐ 👇",
            reply_markup=premium_keyboard(), parse_mode="HTML")
        return

    lang = get_lang(message.from_user.id, message.from_user.language_code)
    await message.answer(f"📊 Делаю презентацию: <b>{html.escape(prompt)}</b>... ⏳", parse_mode="HTML")
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    ppt_prompt = (
        f"Сделай презентацию на тему: {prompt}. Верни строго в формате, каждый слайд так:\n"
        "===СЛАЙД===\nЗАГОЛОВОК: ...\nТЕКСТ: 3-4 коротких пункта, каждый с новой строки с -. "
        "Сделай 7 слайдов. Первый - титульный, последний - спасибо. Без лишних слов."
    )
    text = await ask_gemini(ppt_prompt, lang, is_premium=is_premium(message.from_user.id))
    if not text or "СЛАЙД" not in text:
        await message.answer("Не получилось, попробуй ещё раз 🙏")
        return

    prs = Presentation()
    prs.slide_width = Inches(13.33)
    prs.slide_height = Inches(7.5)

    for s in text.split("===СЛАЙД==="):
        s = s.strip()
        if not s or "ЗАГОЛОВОК" not in s:
            continue
        try:
            title = s.split("ЗАГОЛОВОК:")[1].split("ТЕКСТ:")[0].strip()
            body = s.split("ТЕКСТ:")[1].strip()
        except IndexError:
            continue

        slide = prs.slides.add_slide(prs.slide_layouts[6])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(0x0F, 0x0F, 0x1A)

        tb = slide.shapes.add_textbox(Inches(0.7), Inches(0.6), Inches(11.9), Inches(1.2))
        tb.text_frame.word_wrap = True
        p = tb.text_frame.paragraphs[0]
        p.text = title
        p.font.size = Pt(44)
        p.font.bold = True
        p.font.color.rgb = RGBColor(0xFF, 0xD7, 0x00)

        tb2 = slide.shapes.add_textbox(Inches(0.7), Inches(2.2), Inches(11.9), Inches(4.5))
        tb2.text_frame.word_wrap = True
        first = True
        for line in body.split("\n"):
            line = line.strip().lstrip("-•* ").strip()
            if not line:
                continue
            p = tb2.text_frame.paragraphs[0] if first else tb2.text_frame.add_paragraph()
            first = False
            p.text = f"• {line}"
            p.font.size = Pt(24)
            p.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            p.space_after = Pt(14)

        tb3 = slide.shapes.add_textbox(Inches(0.7), Inches(6.8), Inches(5), Inches(0.4))
        p3 = tb3.text_frame.paragraphs[0]
        p3.text = "Сделано в Mirus AI ✨"
        p3.font.size = Pt(12)
        p3.font.color.rgb = RGBColor(0x88, 0x88, 0x99)

    filename = f"ppt_{message.from_user.id}.pptx"
    await asyncio.to_thread(prs.save, filename)
    await message.answer_document(
        types.FSInputFile(filename),
        caption=(f"✅ <b>Готово! Твоя презентация: {html.escape(prompt)}</b>\n\n"
                 "Скачай и открывай в PowerPoint / Google Slides!\n\n"
                 f"Осталось сегодня: <b>{get_ppt_left(message.from_user.id)}</b>\n👑 Хочешь безлимит? /premium"),
        parse_mode="HTML")
    try:
        os.remove(filename)
    except OSError:
        pass

# ============ КАРТИНКА ============
@dp.message(Command("img"))
async def cmd_img(message: types.Message):
    prompt = arg_of(message, "/img")
    if not prompt:
        await message.answer("🎨 Напиши: <code>/img кот в космосе</code>", parse_mode="HTML")
        return
    if not check_img_limit(message.from_user.id):
        await message.answer(
            "🎨 <b>Картинки закончились!</b>\n\nТы уже нарисовал 10 картинок!\n\nХочешь <b>БЕЗЛИМИТ?</b> 👑\nВсего 49 ⭐ 👇",
            reply_markup=premium_keyboard(), parse_mode="HTML")
        return

    await message.answer("🎨 Рисую... ⏳")
    path = await gen_image(prompt)
    if path:
        await message.answer_photo(types.FSInputFile(path),
                                   caption=f"🎨 {html.escape(prompt)}\nСделано в Mirus AI ✨")
        try:
            os.remove(path)
        except OSError:
            pass
    else:
        await message.answer("Не получилось, попробуй ещё раз 🙏")

# ============ ГОЛОСОВОЙ ============
async def transcribe_voice(file_path):
    def read_b64():
        with open(file_path, "rb") as f:
            return base64.b64encode(f.read()).decode()

    audio_data = await asyncio.to_thread(read_b64)
    payload = {"contents": [{"parts": [
        {"text": "Расшифруй это голосовое сообщение дословно, только текст."},
        {"inline_data": {"mime_type": "audio/ogg", "data": audio_data}},
    ]}]}
    headers = {"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(GEMINI_URL, json=payload, headers=headers,
                              timeout=aiohttp.ClientTimeout(total=30)) as r:
                data = await r.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print("Voice error:", e)
        return None

async def text_to_voice(text, lang):
    code = {"ru": "ru", "tj": "ru", "en": "en", "uz": "uz"}.get(lang, "ru")
    path = f"voice_{random.randint(1, 999999)}.ogg"

    def make():
        gTTS(text=text[:500], lang=code).save(path)

    await asyncio.to_thread(make)
    return path

@dp.message(F.voice)
async def voice_handler(message: types.Message):
    user_id = message.from_user.id
    lang = get_lang(user_id, message.from_user.language_code)
    if not check_msg_limit(user_id):
        await message.answer("😅 <b>СТОП! Лимит закончился!</b>\n\n👑 С Premium безлимит! /premium",
                             reply_markup=premium_keyboard(), parse_mode="HTML")
        return

    await message.answer("🎤 Слушаю...")
    file = await bot.get_file(message.voice.file_id)
    file_path = f"input_{user_id}.ogg"
    await bot.download_file(file.file_path, file_path)
    try:
        text = await transcribe_voice(file_path)
        if not text:
            await message.answer("Не расслышал, повтори ещё раз 🎤")
            return

        await message.answer(f"Ты сказал: <i>{html.escape(text)}</i>", parse_mode="HTML")
        ai_answer = await ask_gemini(text, lang, is_premium=is_premium(user_id))
        if not ai_answer:
            ai_answer = "ИИ сейчас перегружен, попробуй ещё раз через 10 секунд 🙏"
        await message.answer(ai_answer)

        if is_premium(user_id):
            try:
                vp = await text_to_voice(ai_answer, lang)
                await message.answer_voice(types.FSInputFile(vp))
                os.remove(vp)
            except Exception as e:
                print("TTS error:", e)
    finally:
        try:
            os.remove(file_path)
        except OSError:
            pass

# ============ ОБЫЧНЫЙ ЧАТ ============
AD_COUNTER = {}

@dp.message(F.text)
async def chat(message: types.Message):
    text = message.text or ""
    if text.startswith("/"):
        return
    user_id = message.from_user.id
    lang = get_lang(user_id, message.from_user.language_code)

    if not check_msg_limit(user_id):
        await message.answer(
            "😅 <b>СТОП! Лимит закончился!</b>\n\nТы задал уже <b>300 вопросов</b> сегодня 🔥\n\n"
            "👑 <b>С Premium ты бы сейчас не ждал до завтра!</b>\n\n✅ Сообщения — БЕЗЛИМИТ\n✅ Картинки — БЕЗЛИМИТ\n"
            "✅ Сайты — БЕЗЛИМИТ\n✅ Презентации — БЕЗЛИМИТ\n\n🔥 <b>Всего 49 ⭐ — и ты снова в игре!</b> 👇",
            reply_markup=premium_keyboard(), parse_mode="HTML")
        return

    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    ans = await ask_gemini(text, lang, is_premium=is_premium(user_id))
    if not ans:
        ans = "ИИ сейчас перегружен, попробуй ещё раз через 10 секунд 🙏"
    await message.answer(ans)

    if not is_premium(user_id):
        AD_COUNTER[user_id] = AD_COUNTER.get(user_id, 0) + 1
        if AD_COUNTER[user_id] % 20 == 0:
            await message.answer(
                "💡 <b>Лайфхак:</b> Ты уже задал 20 вопросов!\n\nС Premium ответы в 2 раза длиннее + безлимит всего!\n\n"
                "👑 Попробовать за 49 ⭐ 👇",
                reply_markup=premium_keyboard(), parse_mode="HTML")

# ============ ЗАПУСК ============
async def main():
    init_db()
    threading.Thread(target=run_web, daemon=True).start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

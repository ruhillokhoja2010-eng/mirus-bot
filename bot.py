# ============================================================
# MIRUS V3 - FINAL - ВСЁ В ОДНОМ
# Разработчик : Рухиллоходжа
# Агент + Голос + Музыка + Радио + Расходы + Графики + Сайт
# + Презентация + Картинка + Память + Дневник + Домашка
# + Напоминания + Настройки + Уровни + Игры + Файлы
# + Premium + ТРИО + /give + Моё Приложение Lovable
# + ИИ: Gemini -> OpenAI -> Pollinations (запасной)
# ============================================================
import os, sqlite3, random, string, re, html, json, base64, asyncio, threading, urllib.parse
from datetime import datetime, timedelta, date
from flask import Flask
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.enums import ChatAction
import aiohttp
from gtts import gTTS
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor

BOT_TOKEN = os.getenv("BOT_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_KEY")
OPENAI_KEY = os.getenv("OPENAI_KEY")
ADMIN_ID = 7306883771  # <-- ВСТАВЬ СВОЙ ID из @userinfobot, Рухиллоходжа!
DB_FILE = "mirus.db"
APP_URL = "https://everyday-money-minder.lovable.app/app.html"
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

def get_db():
    c = sqlite3.connect(DB_FILE); c.row_factory = sqlite3.Row; return c
def init_db():
    c = get_db()
    c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'ru', premium_until TEXT, msg_date TEXT, msg_count INTEGER DEFAULT 0, img_date TEXT, img_count INTEGER DEFAULT 0, trial_used INTEGER DEFAULT 0, style TEXT DEFAULT 'друг', voice_mode INTEGER DEFAULT 0, xp INTEGER DEFAULT 0, level INTEGER DEFAULT 1)")
    c.execute("CREATE TABLE IF NOT EXISTS expenses (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount REAL, category TEXT, text TEXT, date TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS site_usage (user_id INTEGER, date TEXT, count INTEGER, PRIMARY KEY (user_id, date))")
    c.execute("CREATE TABLE IF NOT EXISTS ppt_usage (user_id INTEGER, date TEXT, count INTEGER, PRIMARY KEY (user_id, date))")
    c.execute("CREATE TABLE IF NOT EXISTS music_usage (user_id INTEGER, date TEXT, count INTEGER, PRIMARY KEY (user_id, date))")
    c.execute("CREATE TABLE IF NOT EXISTS memory (user_id INTEGER, key TEXT, value TEXT, PRIMARY KEY (user_id, key))")
    c.execute("CREATE TABLE IF NOT EXISTS diary (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, type TEXT, text TEXT, date TEXT, done INTEGER DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, text TEXT, time TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS my_files (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, type TEXT, title TEXT, date TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS trio_codes (code TEXT PRIMARY KEY, owner_id INTEGER, used INTEGER DEFAULT 0, expires TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS games (user_id INTEGER PRIMARY KEY, quiz_score INTEGER DEFAULT 0, guess_number INTEGER DEFAULT 0)")
    c.commit(); c.close()
init_db()

def get_lang(uid):
    c=get_db(); r=c.execute("SELECT lang FROM users WHERE user_id=?", (uid,)).fetchone(); c.close()
    return r["lang"] if r and r["lang"] else "ru"
def get_user_row(uid):
    c=get_db(); r=c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone(); c.close(); return r
def is_premium(uid):
    c=get_db(); r=c.execute("SELECT premium_until FROM users WHERE user_id=?", (uid,)).fetchone(); c.close()
    if not r or not r["premium_until"]: return False
    try: return datetime.fromisoformat(r["premium_until"]) > datetime.now()
    except: return False
def add_premium(uid, days):
    c=get_db(); r=c.execute("SELECT premium_until FROM users WHERE user_id=?", (uid,)).fetchone(); base=datetime.now()
    if r and r["premium_until"]:
        try:
            old=datetime.fromisoformat(r["premium_until"])
            if old>base: base=old
        except: pass
    new=base+timedelta(days=days)
    c.execute("INSERT INTO users (user_id, premium_until) VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET premium_until=excluded.premium_until", (uid, new.isoformat())); c.commit(); c.close(); return new
def save_memory(uid, key, value):
    c=get_db(); c.execute("INSERT OR REPLACE INTO memory VALUES (?,?,?)", (uid, key, value)); c.commit(); c.close()
def get_memory(uid):
    c=get_db(); rows=c.execute("SELECT key, value FROM memory WHERE user_id=?", (uid,)).fetchall(); c.close()
    return {r["key"]: r["value"] for r in rows}
def add_diary(uid, type_, text):
    c=get_db(); c.execute("INSERT INTO diary (user_id, type, text, date) VALUES (?,?,?,?)", (uid, type_, text, str(date.today()))); c.commit(); c.close()
def add_xp(uid, amount=10):
    c=get_db(); c.execute("INSERT INTO users (user_id, xp) VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET xp=xp+?", (uid, amount, amount)); c.commit()
    r=c.execute("SELECT xp, level FROM users WHERE user_id=?", (uid,)).fetchone()
    new_level = r["xp"]//200 + 1
    if new_level > r["level"]:
        c.execute("UPDATE users SET level=? WHERE user_id=?", (new_level, uid)); c.commit(); c.close(); return new_level
    c.close(); return None
def add_file(uid, type_, title):
    c=get_db(); c.execute("INSERT INTO my_files (user_id, type, title, date) VALUES (?,?,?,?)", (uid, type_, title, str(date.today()))); c.commit(); c.close()

def check_msg_limit(uid):
    if is_premium(uid): return True
    today=str(date.today()); c=get_db(); r=c.execute("SELECT msg_date, msg_count FROM users WHERE user_id=?", (uid,)).fetchone()
    if not r or r["msg_date"]!=today:
        c.execute("INSERT INTO users (user_id, msg_date, msg_count) VALUES (?,?,1) ON CONFLICT(user_id) DO UPDATE SET msg_date=excluded.msg_date, msg_count=1", (uid, today)); c.commit(); c.close(); return True
    if r["msg_count"]>=300: c.close(); return False
    c.execute("UPDATE users SET msg_count=msg_count+1 WHERE user_id=?", (uid,)); c.commit(); c.close(); return True
def check_img_limit(uid):
    if is_premium(uid): return True
    today=str(date.today()); c=get_db(); r=c.execute("SELECT img_date, img_count FROM users WHERE user_id=?", (uid,)).fetchone()
    if not r or r["img_date"]!=today:
        c.execute("INSERT INTO users (user_id, img_date, img_count) VALUES (?,?,1) ON CONFLICT(user_id) DO UPDATE SET img_date=excluded.img_date, img_count=1", (uid, today)); c.commit(); c.close(); return True
    if r["img_count"]>=10: c.close(); return False
    c.execute("UPDATE users SET img_count=img_count+1 WHERE user_id=?", (uid,)); c.commit(); c.close(); return True
def check_site_limit(uid):
    if is_premium(uid): return True
    today=str(date.today()); c=get_db(); r=c.execute("SELECT count FROM site_usage WHERE user_id=? AND date=?", (uid, today)).fetchone(); cur=r[0] if r else 0
    if cur>=2: c.close(); return False
    c.execute("INSERT OR REPLACE INTO site_usage VALUES (?,?,?)", (uid, today, cur+1)); c.commit(); c.close(); return True
def check_ppt_limit(uid):
    if is_premium(uid): return True
    today=str(date.today()); c=get_db(); r=c.execute("SELECT count FROM ppt_usage WHERE user_id=? AND date=?", (uid, today)).fetchone(); cur=r[0] if r else 0
    if cur>=1: c.close(); return False
    c.execute("INSERT OR REPLACE INTO ppt_usage VALUES (?,?,?)", (uid, today, cur+1)); c.commit(); c.close(); return True
def check_music_limit(uid):
    if is_premium(uid): return True
    today=str(date.today()); c=get_db(); r=c.execute("SELECT count FROM music_usage WHERE user_id=? AND date=?", (uid, today)).fetchone(); cur=r[0] if r else 0
    if cur>=5: c.close(); return False
    c.execute("INSERT OR REPLACE INTO music_usage VALUES (?,?,?)", (uid, today, cur+1)); c.commit(); c.close(); return True

def premium_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚡ 7 дней — 49 ⭐", callback_data="buy_7")],
        [InlineKeyboardButton(text="🔥 30 дней — 299 ⭐", callback_data="buy_30")],
        [InlineKeyboardButton(text="💎 90 дней — 499 ⭐", callback_data="buy_90")],
        [InlineKeyboardButton(text="👥 ТРИО на троих — 599 ⭐", callback_data="buy_trio")],
        [InlineKeyboardButton(text="🎁 1 день БЕСПЛАТНО", callback_data="trial")],
    ])
def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Открыть Моё Приложение 📱", web_app=types.WebAppInfo(url=APP_URL))],
        [InlineKeyboardButton(text="💰 Расходы", callback_data="menu_money"), InlineKeyboardButton(text="🎵 Музыка", callback_data="menu_music")],
        [InlineKeyboardButton(text="🌐 Сайт", callback_data="menu_site"), InlineKeyboardButton(text="📊 Презентация", callback_data="menu_ppt")],
        [InlineKeyboardButton(text="🎨 Картинка", callback_data="menu_img"), InlineKeyboardButton(text="📻 Радио", callback_data="menu_radio")],
        [InlineKeyboardButton(text="📚 Домашка", callback_data="menu_hw"), InlineKeyboardButton(text="🗂️ Мои файлы", callback_data="menu_files")],
        [InlineKeyboardButton(text="⚙️ Настройки", callback_data="menu_settings"), InlineKeyboardButton(text="👑 Premium", callback_data="menu_premium")],
        [InlineKeyboardButton(text="🎮 Игра", callback_data="menu_game"), InlineKeyboardButton(text="🏆 Мой уровень", callback_data="menu_level")],
    ])

async def ask_gemini(prompt, lang="ru", is_prem=False, style="друг"):
    lang_map = {"ru": "Отвечай на русском.", "tj": "Отвечай на таджикском.", "en": "Answer in English.", "uz": "O'zbek tilida javob ber."}
    style_map = {"друг": "Говори как лучший друг, весело, коротко, с эмодзи.", "учитель": "Говори как умный учитель, подробно.", "коротко": "Отвечай очень коротко, 1-2 предложения."}
    system = f"Ты Mirus AI - личный агент. {lang_map.get(lang,'Отвечай на русском.')} {style_map.get(style,'Говори как друг.')}"
    # 1. GEMINI - главный
    if GEMINI_KEY:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_KEY}"
            payload = {"contents": [{"parts": [{"text": system + "\n\n" + prompt}]}], "generationConfig": {"maxOutputTokens": 3000 if is_prem else 1200, "temperature": 0.8}}
            async with aiohttp.ClientSession() as s:
                async with s.post(url, json=payload, timeout=30) as r:
                    data = await r.json()
                    if "candidates" in data:
                        print("✅ Ответ от Gemini")
                        return data["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as e:
            print("❌ Gemini упал:", e)
    # 2. OPENAI - запасной, если Gemini не работает
    if OPENAI_KEY:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post("https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {OPENAI_KEY}", "Content-Type": "application/json"},
                    json={"model": "gpt-4o-mini", "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}], "max_tokens": 3000 if is_prem else 1200, "temperature": 0.8},
                    timeout=30) as r:
                    data = await r.json()
                    if "choices" in data:
                        print("✅ Ответ от OpenAI")
                        return data["choices"][0]["message"]["content"]
        except Exception as e:
            print("❌ OpenAI упал:", e)
    # 3. POLLINATIONS - бесплатный, самый последний запасной
    try:
        url2 = f"https://text.pollinations.ai/{urllib.parse.quote(system + chr(10)+chr(10) + prompt)}?model=openai"
        async with aiohttp.ClientSession() as s:
            async with s.get(url2, timeout=30) as r:
                txt = await r.text()
                if txt and len(txt) > 5:
                    print("✅ Ответ от Pollinations")
                    return txt
    except Exception as e:
        print("❌ Pollinations упал:", e)
    return None

async def gen_image(prompt):
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}?width=1024&height=1024&seed={random.randint(1,999999)}&nologo=true"
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=60) as r:
                if r.status==200:
                    data=await r.read(); path=f"img_{random.randint(1,999999)}.jpg"; open(path,"wb").write(data); return path
    except: pass
    return None

async def search_music(query):
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(f"https://itunes.apple.com/search?term={urllib.parse.quote(query)}&media=music&limit=5") as r:
                d=await r.json(); return d.get("results", [])
    except: return []

async def speak(text, lang='ru'):
    try:
        tts = gTTS(text=text[:800], lang=lang if lang in ['ru','en'] else 'ru')
        fp = f"voice_{random.randint(1,999999)}.mp3"; tts.save(fp); return fp
    except: return None

async def make_chart(uid):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        c=get_db(); rows=c.execute("SELECT date, SUM(amount) as s FROM expenses WHERE user_id=? GROUP BY date ORDER BY date DESC LIMIT 7", (uid,)).fetchall(); c.close()
        if not rows: return None
        dates=[r["date"][5:] for r in rows][::-1]; vals=[r["s"] for r in rows][::-1]
        plt.figure(figsize=(8,4)); plt.bar(dates, vals, color='#FFD700'); plt.title('Твои расходы за неделю'); plt.ylabel('Сомони')
        fp=f"chart_{uid}.png"; plt.savefig(fp); plt.close(); return fp
    except: return None

app = Flask(__name__)
@app.route('/')
def home():
    c=get_db(); rows=c.execute("SELECT * FROM expenses ORDER BY id DESC LIMIT 50").fetchall(); c.close()
    total=sum(r["amount"] for r in rows)
    html_rows="".join([f"<tr><td>{r['date']}</td><td>{html.escape(r['text'] or '')}</td><td>{r['amount']} сом</td><td>{html.escape(r['category'] or '')}</td></tr>" for r in rows])
    return f"<html><head><meta name='viewport' content='width=device-width,initial-scale=1'><style>body{{font-family:sans-serif;padding:20px;background:#111;color:white}}table{{width:100%;border-collapse:collapse}}td,th{{border:1px solid #333;padding:10px}}h1{{color:#FFD700}}</style></head><body><h1>💰 Mirus - Мои расходы</h1><h2>Всего: {total} сомони</h2><p><a href='{APP_URL}' style='color:#FFD700'>📱 Открыть Моё Приложение - Everyday Money Minder</a></p><table><tr><th>Дата</th><th>Что</th><th>Сумма</th><th>Категория</th></tr>{html_rows}</table></body></html>"
def run_web():
    port=int(os.environ.get("PORT",10000)); app.run(host="0.0.0.0", port=port)
threading.Thread(target=run_web, daemon=True).start()

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    mem = get_memory(message.from_user.id); name = mem.get("name", "")
    txt = f"Привет, {name}! 👑 Я помню тебя!" if name else "👋 Привет! Я Mirus — твой личный агент ✨\n\nПросто пиши как человеку, без команд!"
    await message.answer(txt + "\n\n💰 «Я потратил 24 сомони на школу»\n🎨 «Нарисуй кота»\n🌐 «Сделай сайт»\n📊 «Создай презентацию»\n🎵 «Найди музыку»\n📻 «Включи радио»\n🎮 «Давай играть»\n\nИли отправь голосовое!", reply_markup=main_menu())

@dp.message(Command("premium"))
async def cmd_premium(message: types.Message):
    await message.answer("👑 Mirus Premium — безлимит всего!", reply_markup=premium_keyboard())
@dp.message(Command("menu"))
async def cmd_menu(message: types.Message):
    await message.answer("Выбери, что нужно 👇", reply_markup=main_menu())
@dp.message(Command("app"))
async def cmd_app(message: types.Message):
    await message.answer("💰 Твоё приложение Everyday Money Minder 👇\n\nНажми кнопку, чтобы открыть:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📱 Открыть Приложение", web_app=types.WebAppInfo(url=APP_URL))],[InlineKeyboardButton(text="🔗 Открыть в браузере", url=APP_URL)]]))
@dp.message(Command("give"))
async def cmd_give(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ Только для админа"); return
    try:
        parts = message.text.split(); target_id = int(parts[1]); days = int(parts[2])
        new = add_premium(target_id, days)
        await message.answer(f"✅ {target_id} получил Premium на {days} дней до {new.strftime('%d.%m.%Y')}")
        await bot.send_message(target_id, f"🎉 Тебе выдали Premium на {days} дней! ♾️")
    except: await message.answer("Так: /give 123456789 30")
@dp.message(Command("trio"))
async def cmd_trio(message: types.Message):
    await message.answer("👥 ТРИО — 599⭐️ на 30 дней! Платишь ты, Premium у троих!", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👑 Купить ТРИО - 599⭐️", callback_data="buy_trio")]]))
@dp.message(Command("join"))
async def cmd_join(message: types.Message):
    try:
        code = message.text.split()[1].upper()
        conn = get_db(); row = conn.execute("SELECT owner_id, used FROM trio_codes WHERE code=?", (code,)).fetchone()
        if not row: await message.answer("❌ Такого кода нет!"); return
        if row["used"] >= 2: await message.answer("❌ Мест нет!"); return
        if message.from_user.id == row["owner_id"]: await message.answer("Ты и так владелец 😄"); return
        add_premium(message.from_user.id, 30); conn.execute("UPDATE trio_codes SET used = used + 1 WHERE code=?", (code,)); conn.commit(); conn.close()
        await message.answer("🎉 Добро пожаловать в ТРИО! Premium на 30 дней! 👑")
    except: await message.answer("Так: /join TRIO-1234")

@dp.callback_query(F.data.startswith("menu_"))
async def menu_cb(callback: CallbackQuery):
    m = {"menu_money":"Напиши: «Я потратил 24 сомони на школу» — я запишу 💰\nИли «Покажи график» — я нарисую график 📊","menu_music":"Напиши: «Найди музыку Моргенштерн» 🎵","menu_site":"Напиши: «Сделай сайт для кофейни» 🌐","menu_ppt":"Напиши: «Создай презентацию про Землю» 📊","menu_img":"Напиши: «Нарисуй кота в космосе» 🎨","menu_radio":"Напиши: «Включи радио весёлое / грустное / для учёбы» 📻","menu_hw":"Напиши: «Запиши домашку - математика стр 45» или «Покажи домашку» 📚","menu_files":"Напиши: «Мои файлы» — покажу все твои сайты и презентации 🗂️","menu_settings":"Напиши: «Говори коротко» / «Говори как учитель» / «Говори на таджикском» / «Включи голос» ⚙️","menu_premium":"Premium — безлимит всего!","menu_game":"Напиши: «Давай играть» или «Викторина» 🎮","menu_level":"Напиши: «Мой уровень» 🏆"}
    if callback.data=="menu_premium":
        await callback.message.answer("👑 Premium:", reply_markup=premium_keyboard())
    else:
        await callback.message.answer(m.get(callback.data, "Выбери 👇"), reply_markup=main_menu())
    await callback.answer()

@dp.callback_query(F.data == "trial")
async def trial(callback: CallbackQuery):
    uid = callback.from_user.id; c=get_db(); row=c.execute("SELECT trial_used FROM users WHERE user_id=?", (uid,)).fetchone(); c.close()
    if row and row["trial_used"]==1: await callback.answer("Уже использовал!", show_alert=True); return
    c=get_db(); c.execute("UPDATE users SET trial_used=1 WHERE user_id=?", (uid,)); c.commit(); c.close(); add_premium(uid, 1)
    await callback.message.answer("🎁 1 день Premium БЕСПЛАТНО!")
@dp.callback_query(F.data.startswith("buy_"))
async def cb_buy(callback: CallbackQuery):
    if callback.data == "buy_trio":
        await bot.send_invoice(callback.from_user.id, title="Mirus ТРИО", description="Premium для ТЕБЯ + 2 друзей на 30 дней!", payload="trio_30", currency="XTR", prices=[types.LabeledPrice(label="ТРИО", amount=599)]); await callback.answer(); return
    m={"buy_7":(7,49,"7 дней"),"buy_30":(30,299,"30 дней"),"buy_90":(90,499,"90 дней")}
    days,stars,label=m[callback.data]
    await callback.message.answer_invoice(title=f"Mirus Premium — {label}", description="Безлимит", payload=f"premium_{days}", provider_token="", currency="XTR", prices=[types.LabeledPrice(label=f"Premium {label}", amount=stars)]); await callback.answer()
@dp.pre_checkout_query()
async def pre(q: types.PreCheckoutQuery): await q.answer(ok=True)
@dp.message(F.successful_payment)
async def pay(message: types.Message):
    payload = message.successful_payment.invoice_payload
    if payload == "trio_30":
        code = "TRIO-" + ''.join(random.choices(string.digits, k=4)); add_premium(message.from_user.id, 30)
        c=get_db(); c.execute("INSERT INTO trio_codes (code, owner_id, expires) VALUES (?,?,?)", (code, message.from_user.id, (datetime.now() + timedelta(days=30)).isoformat())); c.commit(); c.close()
        await message.answer(f"🎉 ТРИО куплено! Код: `{code}`\nОтправь 2 друзьям! Пусть напишут `/join {code}`")
    else:
        days=int(payload.split("_")[1]); new=add_premium(message.from_user.id, days); await message.answer(f"🎉 Premium до {new.strftime('%d.%m.%Y')}! ♾️")

async def do_site(message, prompt):
    if not check_site_limit(message.from_user.id):
        await message.answer("😅 Лимит сайтов (2). Хочешь безлимит? 👇", reply_markup=premium_keyboard()); return
    await message.answer(f"🌐 Делаю сайт: {html.escape(prompt)}... ⏳")
    code=await ask_gemini(f"Сделай ПОЛНЫЙ сайт в ОДНОМ HTML. Тема: {prompt}. CSS в <style>, JS в <script>. Красивый, картинки unsplash, анимации, мобильная версия. Верни ТОЛЬКО HTML.", get_lang(message.from_user.id), is_premium(message.from_user.id))
    if not code or "<html" not in code.lower(): await message.answer("Не получилось, попробуй ещё раз 🙏"); return
    code=code.replace("```html","").replace("```","").strip(); fn=f"site_{message.from_user.id}.html"; open(fn,"w",encoding="utf-8").write(code)
    add_file(message.from_user.id, "site", prompt); add_xp(message.from_user.id, 30)
    await message.answer_document(types.FSInputFile(fn), caption=f"✅ Готово! Сайт: {html.escape(prompt)}")
    try: os.remove(fn)
    except: pass
async def do_ppt(message, prompt):
    if not check_ppt_limit(message.from_user.id):
        await message.answer("😅 Лимит презентаций (1). Хочешь безлимит? 👇", reply_markup=premium_keyboard()); return
    await message.answer(f"📊 Делаю презентацию: {html.escape(prompt)}... ⏳")
    text=await ask_gemini(f"Презентация на тему: {prompt}. Верни строго:\n===СЛАЙД===\nЗАГОЛОВОК:...\nТЕКСТ: 3-4 пункта. 7 слайдов.", get_lang(message.from_user.id), is_premium(message.from_user.id))
    if not text or "СЛАЙД" not in text: await message.answer("Не получилось, попробуй ещё раз 🙏"); return
    prs=Presentation(); prs.slide_width=Inches(13.33); prs.slide_height=Inches(7.5)
    for s in text.split("===СЛАЙД==="):
        s=s.strip()
        if not s or "ЗАГОЛОВОК" not in s: continue
        try: title=s.split("ЗАГОЛОВОК:")[1].split("ТЕКСТ:")[0].strip(); body=s.split("ТЕКСТ:")[1].strip()
        except: continue
        slide=prs.slides.add_slide(prs.slide_layouts[6]); fill=slide.background.fill; fill.solid(); fill.fore_color.rgb=RGBColor(0x0F,0x0F,0x1A)
        tb=slide.shapes.add_textbox(Inches(0.7),Inches(0.6),Inches(11.9),Inches(1.2)); tf=tb.text_frame; tf.word_wrap=True; p=tf.paragraphs[0]; p.text=title; p.font.size=Pt(44); p.font.bold=True; p.font.color.rgb=RGBColor(0xFF,0xD7,0x00)
        tb2=slide.shapes.add_textbox(Inches(0.7),Inches(2.2),Inches(11.9),Inches(4.5)); tf2=tb2.text_frame; tf2.word_wrap=True
        for i,line in enumerate(body.split("\n")):
            line=line.strip().lstrip("-•* ").strip()
            if not line: continue
            p=tf2.paragraphs[0] if i==0 else tf2.add_paragraph(); p.text=f"• {line}"; p.font.size=Pt(24); p.font.color.rgb=RGBColor(0xFF,0xFF,0xFF); p.space_after=Pt(14)
        tb3=slide.shapes.add_textbox(Inches(0.7),Inches(6.8),Inches(5),Inches(0.4)); p3=tb3.text_frame.paragraphs[0]; p3.text="Сделано в Mirus AI ✨"; p3.font.size=Pt(12); p3.font.color.rgb=RGBColor(0x88,0x88,0x99)
    fn=f"ppt_{message.from_user.id}.pptx"; prs.save(fn); add_file(message.from_user.id, "ppt", prompt); add_xp(message.from_user.id, 30)
    await message.answer_document(types.FSInputFile(fn), caption=f"✅ Готово! Презентация: {html.escape(prompt)}")
    try: os.remove(fn)
    except: pass
async def do_img(message, prompt):
    if not check_img_limit(message.from_user.id):
        await message.answer("😅 Лимит картинок (10). Хочешь безлимит? 👇", reply_markup=premium_keyboard()); return
    await message.answer("🎨 Рисую... ⏳")
    path=await gen_image(prompt)
    if path: add_file(message.from_user.id, "image", prompt); add_xp(message.from_user.id, 20); await message.answer_photo(types.FSInputFile(path), caption=f"🎨 {html.escape(prompt)}")
    else: await message.answer("Не получилось, попробуй ещё раз 🙏")
    try: os.remove(path)
    except: pass
async def do_music(message, query):
    if not check_music_limit(message.from_user.id):
        await message.answer("😅 Лимит музыки (5). Хочешь безлимит? 👇", reply_markup=premium_keyboard()); return
    await message.answer(f"🎵 Ищу: {html.escape(query)}... ⏳")
    res=await search_music(query)
    if not res: await message.answer("Не нашёл, попробуй другое имя 🙏"); return
    for r in res[:3]:
        await message.answer(f"🎵 <b>{html.escape(r.get('trackName',''))}</b> — {html.escape(r.get('artistName',''))}\n<a href='{r.get('previewUrl','')}'>▶️ Слушать 30 сек</a>\n<a href='{r.get('trackViewUrl','')}'>Открыть в Apple Music</a>", parse_mode="HTML")
async def do_radio(message, mood):
    moods = {"весёлое": "happy pop dance", "грустное": "sad chill piano", "учёбы": "lofi study beats", "спорт": "workout gym energy", "весело": "happy pop dance", "грустно": "sad chill piano"}
    q = moods.get(mood, "top hits pop")
    await message.answer(f"📻 Радио «{mood}» — включаю! 🎧")
    await do_music(message, q)

@dp.message(F.text)
async def agent_chat(message: types.Message):
    uid=message.from_user.id; lang=get_lang(uid); text=(message.text or "").strip()
    if text.startswith("/"): return
    low=text.lower()
    if not check_msg_limit(uid):
        await message.answer("😅 Лимит сообщений (300). Хочешь безлимит? 👇", reply_markup=premium_keyboard()); return
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    mem = get_memory(uid); row = get_user_row(uid); style = row["style"] if row and row["style"] else "друг"; voice_mode = row["voice_mode"] if row else 0
    lvl_up = add_xp(uid, 5)
    if "говори коротко" in low: c=get_db(); c.execute("UPDATE users SET style='коротко' WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Понял! Теперь говорю коротко ✅"); return
    if "говори как учитель" in low: c=get_db(); c.execute("UPDATE users SET style='учитель' WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Понял! Теперь как учитель 📚"); return
    if "говори как друг" in low: c=get_db(); c.execute("UPDATE users SET style='друг' WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Понял! Снова как друг 😎"); return
    if "говори на таджикском" in low: c=get_db(); c.execute("UPDATE users SET lang='tj' WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Фаҳмидам! Акнун ба тоҷикӣ гап мезанам 🇹🇯"); return
    if "говори на русском" in low: c=get_db(); c.execute("UPDATE users SET lang='ru' WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Понял! Снова на русском 🇷🇺"); return
    if "включи голос" in low: c=get_db(); c.execute("UPDATE users SET voice_mode=1 WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Голос включён! 🎙️ Теперь я буду отвечать голосом."); return
    if "выключи голос" in low: c=get_db(); c.execute("UPDATE users SET voice_mode=0 WHERE user_id=?", (uid,)); c.commit(); c.close(); await message.answer("Голос выключен. Отвечаю текстом."); return
    if "меня зовут" in low:
        name = text.split("меня зовут")[-1].strip(); save_memory(uid, "name", name); await message.answer(f"Запомнил, {name}! ✅ Теперь я помню тебя всегда."); return
    if "я учусь в" in low or "моя школа" in low: save_memory(uid, "school", text); await message.answer("Запомнил школу! 🏫"); return
    if "я люблю" in low: save_memory(uid, "likes", text); await message.answer("Запомнил, что ты любишь! ❤️"); return
    if "мой уровень" in low or "мой xp" in low:
        r=get_user_row(uid); await message.answer(f"🏆 Твой уровень: {r['level'] if r else 1}\n⭐ XP: {r['xp'] if r else 0}\n\nЧем больше пользуешься Mirus — тем выше уровень!"); return
    if "мои файлы" in low or "мои сайты" in low:
        c=get_db(); rows=c.execute("SELECT type, title, date FROM my_files WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,)).fetchall(); c.close()
        if not rows: await message.answer("У тебя пока нет файлов. Сделай сайт или презентацию!"); return
        txt="🗂️ <b>Твои файлы:</b>\n\n" + "\n".join([f"• {r['type']} — {html.escape(r['title'])} ({r['date']})" for r in rows]); await message.answer(txt, parse_mode="HTML"); return
    if "давай играть" in low or "викторина" in low or "игра" in low:
        q = random.choice([("Столица Таджикистана?", "Душанбе"), ("2+2*2 = ?", "6"), ("Самая большая планета?", "Юпитер")])
        save_memory(uid, "quiz_answer", q[1]); await message.answer(f"🎮 Викторина!\n\n{q[0]}\n\nНапиши ответ!"); return
    if mem.get("quiz_answer") and low == mem.get("quiz_answer","").lower():
        await message.answer("🎉 Правильно! Ты молодец! +50 XP"); add_xp(uid, 50); save_memory(uid, "quiz_answer", ""); return
    if any(w in low for w in ["запиши домашку", "запиши домашнее", "домашка", "запиши в дневник", "запиши цель", "запиши урок", "запиши расписание"]):
        typ = "homework" if "домашк" in low else "diary"
        clean = text
        for w in ["запиши домашку", "запиши", "домашка", "в дневник", "пожалуйста"]: clean = clean.replace(w, "").replace(w.capitalize(), "")
        add_diary(uid, typ, clean.strip() or text); await message.answer(f"✅ Записал! 📝\n{clean.strip()}\n\nНапиши «покажи домашку»"); return
    if "покажи домашку" in low or "моя домашка" in low or "что задали" in low:
        c=get_db(); rows=c.execute("SELECT text, date FROM diary WHERE user_id=? AND type='homework' AND done=0 ORDER BY id DESC", (uid,)).fetchall(); c.close()
        if not rows: await message.answer("Домашки нет! Отдыхай 😎"); return
        txt="📚 <b>Твоя домашка:</b>\n\n" + "\n".join([f"• {r['text']} ({r['date']})" for r in rows]); await message.answer(txt, parse_mode="HTML"); return
    if "напомни" in low:
        c=get_db(); c.execute("INSERT INTO reminders (user_id, text, time) VALUES (?,?,?)", (uid, text, str(datetime.now()+timedelta(hours=12)))); c.commit(); c.close(); await message.answer(f"Понял! 🔔 Я сам напомню:\n«{text}»"); return
    if "покажи график" in low or "график расходов" in low:
        fp = await make_chart(uid)
        if fp: await message.answer_photo(types.FSInputFile(fp), caption="📊 Твои расходы за неделю!")
        else: await message.answer("Пока нет расходов для графика. Напиши: «Я потратил 24 сомони на школу»")
        try: os.remove(fp)
        except: pass
        return
    m=re.search(r'(потратил|потратила|купил|купила|заплатил|расход|потрачено|стоил|стоит)\D*(\d+(?:[.,]\d+)?)', low)
    if m or ("сомони" in low and any(c.isdigit() for c in low)):
        nums=re.findall(r'\d+(?:[.,]\d+)?', text)
        if nums:
            amount=float(nums[0].replace(",",".")); cat="Другое"
            if "на " in low: cat=text.lower().split("на ")[-1].strip()[:30]
            elif "за " in low: cat=text.lower().split("за ")[-1].strip()[:30]
            c=get_db(); c.execute("INSERT INTO expenses (user_id, amount, category, text, date) VALUES (?,?,?,?,?)", (uid, amount, cat, text, str(date.today()))); c.commit()
            total=c.execute("SELECT SUM(amount) FROM expenses WHERE user_id=? AND date=?", (uid, str(date.today()))).fetchone()[0]; c.close()
            await message.answer(f"✅ Добавил: <b>{amount} сомони — {html.escape(cat)}</b>\n\n📊 Сегодня: <b>{total} сомони</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📱 Посмотреть в приложении", web_app=types.WebAppInfo(url=APP_URL))],[InlineKeyboardButton(text="📊 Покажи график", callback_data="menu_money")]])); return
    if any(w in low for w in ["сколько я потратил", "мои расходы", "покажи расходы", "баланс"]):
        c=get_db(); rows=c.execute("SELECT * FROM expenses WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,)).fetchall(); total=c.execute("SELECT SUM(amount) FROM expenses WHERE user_id=? AND date=?", (uid, str(date.today()))).fetchone()[0] or 0; c.close()
        if not rows: await message.answer("Расходов нет. Напиши: «Я потратил 24 сомони на школу»"); return
        txt="💰 <b>Твои расходы:</b>\n\n" + "\n".join([f"• {r['amount']} сом — {html.escape(r['category'])}" for r in rows]) + f"\n\n<b>Сегодня: {total} сомони</b>"; await message.answer(txt, parse_mode="HTML"); return
    if any(w in low for w in ["презентац", "слайд"]):
        topic=text
        for w in ["создай","сделай","презентацию","презентация","про","пожалуйста"]: topic=topic.replace(w,"").replace(w.capitalize(),"")
        await do_ppt(message, topic.strip() or text); return
    if any(w in low for w in ["сайт", "веб"]):
        topic=text
        for w in ["создай","сделай","сайт","пожалуйста"]: topic=topic.replace(w,"").replace(w.capitalize(),"")
        await do_site(message, topic.strip() or text); return
    if any(w in low for w in ["нарисуй", "рисунок", "картинк"]):
        topic=text
        for w in ["нарисуй","создай","сделай","картинку","картинка","пожалуйста"]: topic=topic.replace(w,"").replace(w.capitalize(),"")
        await do_img(message, topic.strip() or text); return
    if "радио" in low:
        mood = "весёлое" if "весёл" in low or "весел" in low else "грустное" if "груст" in low else "учёбы" if "учёб" in low or "учеб" in low else "спорт" if "спорт" in low else "весёлое"
        await do_radio(message, mood); return
    if any(w in low for w in ["музык", "песн", "найди трек", "включи"]):
        q=text
        for w in ["найди","музыку","песню","включи","пожалуйста"]: q=q.replace(w,"").replace(w.capitalize(),"")
        await do_music(message, q.strip() or text); return
    if "сделай всё" in low or "сделай все за меня" in low:
        await message.answer("🔥 Режим «Сделай всё за меня»!\n\nНапиши что нужно, например:\n«Завтра урок, надо презентацию про Землю, сайт и картинку» — я сделаю всё 3 сразу!")
        return
    name = mem.get("name", ""); context = f"Пользователя зовут {name}. " if name else ""
    ans=await ask_gemini(context + text, lang, is_premium(uid), style)
    if not ans: ans="ИИ перегружен, попробуй через 10 сек 🙏"
    if lvl_up: ans += f"\n\n🎉 Новый уровень! Теперь у тебя {lvl_up} уровень! 🏆"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔊 Слушать голосом", callback_data="tts_1"), InlineKeyboardButton(text="📋 Меню", callback_data="menu_")]])
    if voice_mode:
        fp = await speak(ans, 'ru')
        if fp: await message.answer_voice(types.FSInputFile(fp), caption=ans[:900])
        else: await message.answer(ans, reply_markup=kb)
        try: os.remove(fp)
        except: pass
    else:
        await message.answer(ans, reply_markup=kb)

@dp.callback_query(F.data.startswith("tts_"))
async def tts_cb(callback: CallbackQuery):
    text = callback.message.text or "Привет"
    fp = await speak(text)
    if fp: await callback.message.answer_voice(types.FSInputFile(fp))
    else: await callback.answer("Не получилось", show_alert=True)
    try: os.remove(fp)
    except: pass
    await callback.answer()

async def transcribe_voice(path):
    with open(path,"rb") as f: audio=base64.b64encode(f.read()).decode()
    url=f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_KEY}"
    payload={"contents":[{"parts":[{"text":"Расшифруй дословно, только текст."},{"inline_data":{"mime_type":"audio/ogg","data":audio}}]}]}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(url, json=payload, timeout=30) as r:
                d=await r.json(); return d["candidates"][0]["content"]["parts"][0]["text"]
    except: return None
@dp.message(F.voice)
async def voice_handler(message: types.Message):
    await message.answer("🎤 Слушаю...")
    f=await bot.get_file(message.voice.file_id); fp=f"input_{message.from_user.id}.ogg"; await bot.download_file(f.file_path, fp)
    text=await transcribe_voice(fp)
    if not text: await message.answer("Не расслышал, повтори 🎤"); return
    await message.answer(f"Ты сказал: <i>{html.escape(text)}</i>", parse_mode="HTML")
    message.text=text; await agent_chat(message)
    try: os.remove(fp)
    except: pass

async def auto_reminder_loop():
    while True:
        await asyncio.sleep(3600)
        c=get_db(); rows=c.execute("SELECT DISTINCT user_id FROM diary WHERE done=0").fetchall()
        for r in rows:
            mem=get_memory(r["user_id"]); name=mem.get("name","друг")
            try: await bot.send_message(r["user_id"], f"Привет, {name}! 👋\nУ тебя есть домашка. Напиши «покажи домашку»")
            except: pass
        c.close()
async def main():
    asyncio.create_task(auto_reminder_loop())
    await dp.start_polling(bot)
if __name__=="__main__": asyncio.run(main())
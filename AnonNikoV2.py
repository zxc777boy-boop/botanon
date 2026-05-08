import asyncio
import time
import math
import aiosqlite  # Библиотека для работы с базой данных
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandObject
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder

# --- КОНФИГУРАЦИЯ (Данные сохранены) ---
TOKEN = '8765300244:AAGUklC0ZlKmvAkeP1Xu9I7esf18RIHkl5I'
ADMIN_ID = 7765181495  
DB_NAME = 'database.db'

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Эти данные остаются в оперативной памяти (сбрасываются при перезагрузке)
queue = []
active_chats = {} 

# --- ИНИЦИАЛИЗАЦИЯ И ФУНКЦИИ БАЗЫ ДАННЫХ ---
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        # Таблица пользователей (все поля из твоего словаря users_db)
        await db.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            name TEXT,
            lang TEXT DEFAULT "rus",
            reputation INTEGER DEFAULT 0,
            chats_count INTEGER DEFAULT 0,
            start_time REAL,
            last_bonus TEXT,
            accepted_rules BOOLEAN DEFAULT 0
        )''')
        # Таблица промокодов
        await db.execute('''CREATE TABLE IF NOT EXISTS promos (
            code TEXT PRIMARY KEY,
            activations INTEGER,
            reward INTEGER
        )''')
        # Таблица истории использований (чтобы не юзали дважды)
        await db.execute('''CREATE TABLE IF NOT EXISTS promo_history (
            user_id INTEGER,
            code TEXT,
            PRIMARY KEY (user_id, code)
        )''')
        await db.commit()

async def get_user_data(user_id, name="Пользователь"):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
            user = await cursor.fetchone()
            if not user:
                now = time.time()
                await db.execute(
                    "INSERT INTO users (user_id, name, start_time) VALUES (?, ?, ?)",
                    (user_id, name, now)
                )
                await db.commit()
                return {"user_id": user_id, "name": name, "lang": "rus", "reputation": 0,
                        "chats_count": 0, "start_time": now, "last_bonus": None, "accepted_rules": False}
            return dict(user)

async def update_user(user_id, **kwargs):
    async with aiosqlite.connect(DB_NAME) as db:
        keys = ", ".join([f"{k} = ?" for k in kwargs.keys()])
        values = list(kwargs.values()) + [user_id]
        await db.execute(f"UPDATE users SET {keys} WHERE user_id = ?", values)
        await db.commit()

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ (Твой оригинал) ---
def get_status(rep):
    if rep >= 45000: return "🏆 Николаевская Легенда"
    if rep >= 27500: return "👟 Прошаренный пешеход"
    if rep >= 20000: return "🏙️ Легенда Ситика"
    if rep >= 13500: return "🌳 Каштановский"
    if rep >= 7500: return "⛲ Знаток Соборной"
    if rep >= 2500: return "🌊 Знакомый с Намыва"
    if rep >= 500: return "🌉 Прохожий с Варваровки"
    return "🐣 Новичок"

def get_main_kb(lang):
    builder = ReplyKeyboardBuilder()
    if lang == "rus":
        btns = ["🔍 Найти собеседника", "⚙️ Настройки", "🏆 Рейтинг", "👤 Мой профиль", "🎁 Бонус", "🎫 Промокоды"]
    else:
        btns = ["🔍 Знайти співрозмовника", "⚙️ Налаштування", "🏆 Рейтинг", "👤 Мій профіль", "🎁 Бонус", "🎫 Промокоди"]
    for btn in btns: builder.add(types.KeyboardButton(text=btn))
    builder.adjust(2, 2, 2)
    return builder.as_markup(resize_keyboard=True)

# --- АДМИНКА ---
@dp.message(Command("createpromo"))
async def create_promo(message: types.Message, command: CommandObject):
    if message.from_user.id != ADMIN_ID: return
    try:
        args = command.args.split()
        name, acts, reward = args[0], int(args[1]), int(args[2])
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT OR REPLACE INTO promos (code, activations, reward) VALUES (?, ?, ?)", 
                             (name, acts, reward))
            await db.commit()
        await message.answer(f"✅ Промокод `{name}` успешно создан!\nАктиваций: {acts}\nНаграда: {reward} реп.")
    except:
        await message.answer("Ошибка! Формат: `/createpromo название кол_во реп`", parse_mode="Markdown")

# --- ПРОМОКОДЫ ---
@dp.message(F.text.in_(["🎫 Промокоды", "🎫 Промокоди"]))
async def promo_menu(message: types.Message):
    await message.answer("💬 Введите промокод сообщением в чат:")

# Обработчик ввода текста (проверка на промокод или пересылка сообщения в чате)
@dp.message(lambda m: not m.text.startswith('/') and not m.text.startswith('🔍') and not m.text.startswith('⚙️') and not m.text.startswith('🏆') and not m.text.startswith('👤') and not m.text.startswith('🎁') and not m.text.startswith('🎫'))
async def text_handler(message: types.Message):
    uid = message.from_user.id
    # 1. Если в активном чате — пересылаем
    if uid in active_chats:
        await bot.send_message(active_chats[uid]["partner"], message.text)
        return

    # 2. Иначе проверяем на промокод
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM promos WHERE code = ?", (message.text,)) as cursor:
            p = await cursor.fetchone()
            if p:
                async with db.execute("SELECT * FROM promo_history WHERE user_id = ? AND code = ?", (uid, p['code'])) as hist:
                    if await hist.fetchone():
                        await message.answer("❌ Вы уже использовали этот код!")
                    elif p['activations'] <= 0:
                        await message.answer("❌ Промокод больше не действителен.")
                    else:
                        u = await get_user_data(uid)
                        new_rep = u["reputation"] + p["reward"]
                        await update_user(uid, reputation=new_rep)
                        await db.execute("UPDATE promos SET activations = activations - 1 WHERE code = ?", (p['code'],))
                        await db.execute("INSERT INTO promo_history (user_id, code) VALUES (?, ?)", (uid, p['code']))
                        await db.commit()
                        await message.answer(f"✅ Активировано! +{p['reward']} репутации!\nВаш статус: {get_status(new_rep)}")

# --- СИСТЕМА СТАРТА ---
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await get_user_data(message.from_user.id, message.from_user.full_name)
    await message.answer("👋 **Добро пожаловать в Бота Николаевские Анонимы!**\n\nБот создан для анонимного общения с рандомными людьми из города Николаев.", parse_mode="Markdown")
    
    status_msg = (
        "📊 **Расценки и статусы Николаева:**\n"
        "▫️ 500 — Прохожий с Варваровки\n"
        "▫️ 2500 — Знакомый с Намыва\n"
        "▫️ 7500 — Знаток Соборной\n"
        "▫️ 13500 — Каштановский\n"
        "▫️ 20000 — Легенда Ситика\n"
        "▫️ 27500 — Прошаренный пешеход\n"
        "▫️ 45000 — Николаевская Легенда"
    )
    pinned = await message.answer(status_msg, parse_mode="Markdown")
    try: await bot.pin_chat_message(message.chat.id, pinned.message_id)
    except: pass

    builder = InlineKeyboardBuilder()
    builder.add(types.InlineKeyboardButton(text="Прочитал ✅", callback_data="accept_rules"))
    await message.answer("⚖️ **Правила:** Будь вежлив, не спамь и уважай земляков!", reply_markup=builder.as_markup(), parse_mode="Markdown")

@dp.callback_query(F.data == "accept_rules")
async def accept_rules(callback: types.CallbackQuery):
    await update_user(callback.from_user.id, accepted_rules=True)
    u = await get_user_data(callback.from_user.id)
    await callback.message.delete()
    await callback.message.answer("🎉 Приятного общения! Воспользуйся меню ниже:", reply_markup=get_main_kb(u["lang"]))

# --- РЕЙТИНГ ---
@dp.message(F.text.in_(["🏆 Рейтинг"]))
async def view_rating(message: types.Message):
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        # Сортировка по репутации (Топ-5)
        async with db.execute("SELECT * FROM users ORDER BY reputation DESC LIMIT 5") as cursor:
            rows = await cursor.fetchall()
    
    res = "👑 **ТОП-5 ЛЮДЕЙ В БОТЕ** 👑\n\n"
    medals = ["🥇", "🥈", "🥉", "👤", "👤"]
    for i, row in enumerate(rows):
        hours = int((time.time() - row["start_time"]) // 3600)
        res += (
            f"{medals[i]} **{row['name']}**\n"
            f"┣ 🏷 Статус: _{get_status(row['reputation'])}_\n"
            f"┣ ⏳ Время: `{hours} ч.`\n"
            f"┣ 💎 Репутация: `{row['reputation']}`\n"
            f"┗ 💬 Чатов: `{row['chats_count']}`\n"
            f"{'—' * 15}\n"
        )
    await message.answer(res, parse_mode="Markdown")

# --- ПРОФИЛЬ ---
@dp.message(F.text.in_(["👤 Мой профиль", "👤 Мій профіль"]))
async def view_profile(message: types.Message):
    u = await get_user_data(message.from_user.id)
    hours = int((time.time() - u["start_time"]) // 3600)
    text = (
        f"👤 **ЛИЧНЫЙ ПРОФИЛЬ**\n\n"
        f"┣ **Имя:** `{u['name']}`\n"
        f"┣ **Статус:** _{get_status(u['reputation'])}_\n"
        f"┣ **Репутация:** `{u['reputation']}`\n"
        f"┣ **Время в боте:** `{hours} ч.`\n"
        f"┗ **Всего чатов:** `{u['chats_count']}`\n"
    )
    await message.answer(text, parse_mode="Markdown")

# --- НАСТРОЙКИ ---
@dp.message(F.text.in_(["⚙️ Настройки", "⚙️ Налаштування"]))
async def settings(message: types.Message):
    u = await get_user_data(message.from_user.id)
    builder = InlineKeyboardBuilder()
    text_btn = "🌐 Зміна мови (UA/RU)" if u['lang'] == "ukr" else "🌐 Смена языка (RU/UA)"
    builder.add(types.InlineKeyboardButton(text=text_btn, callback_data="change_lang"))
    await message.answer("⚙️ **Настройки бота:**", reply_markup=builder.as_markup(), parse_mode="Markdown")

@dp.callback_query(F.data == "change_lang")
async def change_lang(callback: types.CallbackQuery):
    u = await get_user_data(callback.from_user.id)
    new_lang = "ukr" if u["lang"] == "rus" else "rus"
    await update_user(callback.from_user.id, lang=new_lang)
    msg = "Мову змінено! 🇺🇦" if new_lang == "ukr" else "Язык изменен! 🇷🇺"
    await callback.message.edit_text(msg)
    await callback.message.answer("Клавиатура обновлена 👇", reply_markup=get_main_kb(new_lang))
    await callback.answer()

# --- БОНУС ---
@dp.message(F.text.in_(["🎁 Бонус"]))
async def get_bonus(message: types.Message):
    u = await get_user_data(message.from_user.id)
    now = datetime.now()
    last = datetime.fromisoformat(u["last_bonus"]) if u["last_bonus"] else None
    
    if last and (now - last) < timedelta(hours=24):
        await message.answer("❌ Заходи за бонусом завтра!")
    else:
        new_rep = u["reputation"] + 250
        await update_user(message.from_user.id, reputation=new_rep, last_bonus=now.isoformat())
        await message.answer(f"✅ Тебе начислено 250 репутации!\nТвой статус: {get_status(new_rep)}")

# --- ЛОГИКА ЧАТА ---
@dp.message(F.text.in_(["🔍 Найти собеседника", "🔍 Знайти співрозмовника"]))
async def search_partner(message: types.Message):
    user_id = message.from_user.id
    if user_id in active_chats: return await message.answer("Вы уже в чате! Напишите /stop")
    if user_id not in queue:
        if queue:
            p_id = queue.pop(0)
            now = time.time()
            active_chats[user_id] = {"partner": p_id, "start_time": now}
            active_chats[p_id] = {"partner": user_id, "start_time": now}
            
            u_data = await get_user_data(user_id)
            p_data = await get_user_data(p_id)
            await update_user(user_id, chats_count=u_data['chats_count'] + 1)
            await update_user(p_id, chats_count=p_data['chats_count'] + 1)
            
            await bot.send_message(user_id, "🤝 Собеседник найден! Можно общаться. Для выхода напиши /stop")
            await bot.send_message(p_id, "🤝 Собеседник найден! Можно общаться. Для выхода напиши /stop")
        else:
            queue.append(user_id)
            builder = InlineKeyboardBuilder()
            builder.add(types.InlineKeyboardButton(text="Отменить поиск ❌", callback_data="cancel_search"))
            await message.answer("🔎 Ищем собеседника из Николаева...", reply_markup=builder.as_markup())

@dp.callback_query(F.data == "cancel_search")
async def cancel_search(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if user_id in queue:
        queue.remove(user_id)
        await callback.message.edit_text("❌ Поиск отменен.")
    else:
        await callback.answer("Поиск уже не активен.")

@dp.message(F.text == "/stop")
async def stop_chat(message: types.Message):
    uid = message.from_user.id
    if uid in active_chats:
        info = active_chats.pop(uid)
        pid = info["partner"]
        active_chats.pop(pid, None)
        mins = max(1, math.ceil((time.time() - info["start_time"]) / 60))
        gain = mins * 25
        for i in [uid, pid]:
            u = await get_user_data(i)
            await update_user(i, reputation=u["reputation"] + gain)
            await bot.send_message(i, f"❌ Чат завершен.\n**Получено репутации:** {gain} (за {mins} мин.)", parse_mode="Markdown")
    else: await message.answer("Вы не в чате.")

async def main():
    await init_db()
    print(f"Бот запущен на БД! Админ: {ADMIN_ID}")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

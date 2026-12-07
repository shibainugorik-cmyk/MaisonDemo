"""
Демо-магазин одежды в Telegram (Maison Démo).
Каталог -> карточка товара -> выбор размера -> корзина -> оформление -> оплата (тест) -> уведомление продавцу.

Запуск:
    pip install -r requirements.txt
    python bot.py

Настройки берутся из файла .env рядом с bot.py (см. .env.example).
"""
import asyncio
import html
import json
import logging
import os
import random
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    WebAppInfo,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

BASE = Path(__file__).resolve().parent


# ---------- настройки ----------
def load_env(path: Path) -> None:
    """Простой загрузчик .env без лишних зависимостей."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env(BASE / ".env")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)          # ваш Telegram ID — сюда приходят заказы
PAYMENT_TOKEN = os.getenv("PAYMENT_TOKEN", "")            # тестовый токен оплаты (необязательно)
CONTACT_URL = os.getenv("CONTACT_URL", "https://instagram.com/ios_nasty")
WEBAPP_URL = os.getenv("WEBAPP_URL", "")                  # https-адрес витрины (папка webapp)

if not BOT_TOKEN:
    raise SystemExit("Не найден BOT_TOKEN. Создайте файл .env по образцу .env.example")

CATALOG = json.loads((BASE / "catalog.json").read_text(encoding="utf-8"))
SHOP = CATALOG["shop_name"]
CATS: dict = CATALOG["categories"]
SIZES: list = CATALOG["sizes"]
PRODUCTS = {p["id"]: p for p in CATALOG["products"]}

PITCH = (
    "✨ Это демо-магазин от <b>@f1website</b>.\n\n"
    "Хотите такой же для своего бренда?\n\n"
    "• витрина с фото, ценами и размерами\n"
    "• корзина и оформление заказа с ФИО и адресом\n"
    "• онлайн-оплата\n"
    "• каждый заказ приходит вам сообщением в Telegram — как это сообщение\n"
    "• за доп. плату — подключение к 1С, МойСклад или вашей CRM: остатки и цены обновляются сами\n\n"
    "<b>Магазин в Telegram — от 65 000 ₽</b>"
)

# корзины в памяти: user_id -> список {"id":..., "size":...}
CARTS: dict[int, list[dict]] = {}

router = Router()


# ---------- помощники ----------
def rub(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " ₽"


def cart_total(uid: int) -> int:
    return sum(PRODUCTS[i["id"]]["price"] for i in CARTS.get(uid, []))


def main_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="🛍 Открыть каталог", callback_data="catalog")
    kb.button(text="🧺 Корзина", callback_data="cart")
    kb.button(text="✨ Хочу такой магазин", callback_data="pitch")
    kb.adjust(1)
    return kb.as_markup()


def categories_kb():
    kb = InlineKeyboardBuilder()
    for key, title in CATS.items():
        kb.button(text=title, callback_data=f"cat:{key}")
    kb.button(text="🧺 Корзина", callback_data="cart")
    kb.adjust(2)
    return kb.as_markup()


def product_kb(pid: str):
    p = PRODUCTS[pid]
    kb = InlineKeyboardBuilder()
    for s in SIZES:
        kb.button(text=s, callback_data=f"add:{pid}:{s}")
    pair = PRODUCTS.get(p.get("pair", ""))
    if pair:
        kb.button(text=f"С этим носят: {pair['name']}", callback_data=f"item:{pair['id']}")
    kb.button(text="← Назад", callback_data=f"cat:{p['category']}")
    kb.button(text="🧺 Корзина", callback_data="cart")
    kb.adjust(len(SIZES), 1, 2)
    return kb.as_markup()


def product_caption(p: dict) -> str:
    return (
        f"<b>{p['name']}</b>\n\n"
        f"{p['description']}\n\n"
        f"<b>{rub(p['price'])}</b>\n"
        f"Состав: {p['composition']}\n\n"
        f"Выберите размер, чтобы добавить в корзину:"
    )


# ---------- старт ----------
@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    if WEBAPP_URL:
        kb = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="🛍 Открыть магазин", web_app=WebAppInfo(url=WEBAPP_URL))]],
            resize_keyboard=True,
            is_persistent=True,
            input_field_placeholder="Нажмите «🛍 Открыть магазин» ↓",
        )
        await message.answer_photo(
            FSInputFile(BASE / "images" / "paris.png"),
            caption=f"Добро пожаловать в <b>{SHOP}</b> 🤍\n<i>Демо-магазин от @f1website</i>\n\n"
            "Новая коллекция уже в магазине. Нажмите «🛍 Открыть магазин» внизу — "
            "выбирайте, добавляйте в корзину и оформляйте заказ прямо в Telegram.",
            reply_markup=kb,
        )
        return
    await message.answer(
        f"Добро пожаловать в <b>{SHOP}</b> 🤍\n<i>Демо-магазин от @f1website</i>\n\n"
        "Новая коллекция уже в каталоге — выбирайте, добавляйте в корзину "
        "и оформляйте заказ прямо здесь, в Telegram.",
        reply_markup=main_menu(),
    )


@router.message(F.web_app_data)
async def webapp_order(message: Message, bot: Bot):
    try:
        data = json.loads(message.web_app_data.data)
        items = [i for i in data.get("items", []) if i.get("id") in PRODUCTS]
    except Exception:
        await message.answer("Не получилось прочитать заказ, попробуйте ещё раз.")
        return
    if not items:
        await message.answer("Корзина пустая.")
        return
    total = sum(PRODUCTS[i["id"]]["price"] for i in items)
    order_no = random.randint(1000, 9999)
    lines = "\n".join(f"• {PRODUCTS[i['id']]['name']}, {i.get('size', '—')} — {rub(PRODUCTS[i['id']]['price'])}" for i in items)
    name = html.escape(str(data.get("name", "—"))[:80])
    phone = html.escape(str(data.get("phone", "—"))[:30])
    delivery = html.escape(str(data.get("delivery", "—"))[:20])
    address = html.escape(str(data.get("address", "—"))[:200])
    await message.answer(
        f"Спасибо! Заказ №{order_no} принят 🤍\n\n{lines}\n\nИтого: <b>{rub(total)}</b>\n\n"
        f"Получатель: {name}\nТелефон: {phone}\nДоставка: {delivery}\nАдрес: {address}\n\n"
        "Мы напишем, когда заказ будет передан в доставку."
    )
    if ADMIN_ID:
        u = message.from_user
        who = f"@{u.username}" if u.username else str(u.id)
        await bot.send_message(
            ADMIN_ID,
            f"🛍 <b>Новый заказ №{order_no}</b>\n\n{lines}\n\nИтого: <b>{rub(total)}</b>\n"
            f"ФИО: {name}\nТелефон: {phone} ({who})\nДоставка: {delivery}\nАдрес: {address}",
        )
    kb = InlineKeyboardBuilder()
    kb.button(text="Написать →", url=CONTACT_URL)
    await message.answer(PITCH, reply_markup=kb.as_markup())


@router.callback_query(F.data == "menu")
async def menu(cb: CallbackQuery):
    await cb.message.answer(f"<b>{SHOP}</b> 🤍", reply_markup=main_menu())
    await cb.answer()


# ---------- каталог ----------
@router.callback_query(F.data == "catalog")
async def catalog(cb: CallbackQuery):
    await cb.message.answer("Выберите категорию:", reply_markup=categories_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("cat:"))
async def category(cb: CallbackQuery):
    key = cb.data.split(":", 1)[1]
    kb = InlineKeyboardBuilder()
    for p in PRODUCTS.values():
        if p["category"] == key:
            kb.button(text=f"{p['name']} — {rub(p['price'])}", callback_data=f"item:{p['id']}")
    kb.button(text="← Категории", callback_data="catalog")
    kb.adjust(1)
    await cb.message.answer(f"<b>{CATS.get(key, 'Каталог')}</b>", reply_markup=kb.as_markup())
    await cb.answer()


@router.callback_query(F.data.startswith("item:"))
async def item(cb: CallbackQuery):
    pid = cb.data.split(":", 1)[1]
    p = PRODUCTS.get(pid)
    if not p:
        await cb.answer("Товар не найден", show_alert=True)
        return
    await cb.message.answer_photo(
        FSInputFile(BASE / p["photo"]),
        caption=product_caption(p),
        reply_markup=product_kb(pid),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("add:"))
async def add_to_cart(cb: CallbackQuery):
    _, pid, size = cb.data.split(":", 2)
    p = PRODUCTS[pid]
    CARTS.setdefault(cb.from_user.id, []).append({"id": pid, "size": size})
    kb = InlineKeyboardBuilder()
    pair = PRODUCTS.get(p.get("pair", ""))
    if pair:
        kb.button(text=f"Посмотреть {pair['name']}", callback_data=f"item:{pair['id']}")
    kb.button(text="🧺 Перейти в корзину", callback_data="cart")
    kb.button(text="Продолжить покупки", callback_data="catalog")
    kb.adjust(1)
    text = f"✅ {p['name']}, размер {size} — в корзине."
    if pair:
        text += f"\n\nОтличный выбор! С этой вещью часто берут <b>{pair['name']}</b>."
    await cb.message.answer(text, reply_markup=kb.as_markup())
    await cb.answer("Добавлено в корзину")


# ---------- корзина ----------
@router.callback_query(F.data == "cart")
async def cart(cb: CallbackQuery):
    uid = cb.from_user.id
    items = CARTS.get(uid, [])
    kb = InlineKeyboardBuilder()
    if not items:
        kb.button(text="🛍 Открыть каталог", callback_data="catalog")
        await cb.message.answer("Корзина пока пустая.", reply_markup=kb.as_markup())
        await cb.answer()
        return
    lines = [f"• {PRODUCTS[i['id']]['name']}, {i['size']} — {rub(PRODUCTS[i['id']]['price'])}" for i in items]
    kb.button(text="Оформить заказ", callback_data="checkout")
    kb.button(text="Очистить корзину", callback_data="clear")
    kb.button(text="Продолжить покупки", callback_data="catalog")
    kb.adjust(1)
    await cb.message.answer(
        "<b>Ваша корзина</b>\n\n" + "\n".join(lines) + f"\n\nИтого: <b>{rub(cart_total(uid))}</b>",
        reply_markup=kb.as_markup(),
    )
    await cb.answer()


@router.callback_query(F.data == "clear")
async def clear(cb: CallbackQuery):
    CARTS.pop(cb.from_user.id, None)
    await cb.message.answer("Корзина очищена.", reply_markup=main_menu())
    await cb.answer()


# ---------- оформление ----------
class Order(StatesGroup):
    name = State()
    phone = State()
    delivery = State()


@router.callback_query(F.data == "checkout")
async def checkout(cb: CallbackQuery, state: FSMContext):
    if not CARTS.get(cb.from_user.id):
        await cb.answer("Корзина пустая", show_alert=True)
        return
    await state.set_state(Order.name)
    await cb.message.answer("Как вас зовут?")
    await cb.answer()


@router.message(Order.name, F.text)
async def order_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip()[:60])
    await state.set_state(Order.phone)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Отправить номер", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await message.answer("Ваш номер телефона? Можно нажать кнопку ниже или написать вручную.", reply_markup=kb)


@router.message(Order.phone)
async def order_phone(message: Message, state: FSMContext):
    phone = message.contact.phone_number if message.contact else (message.text or "").strip()
    if not phone:
        await message.answer("Пожалуйста, отправьте номер телефона.")
        return
    await state.update_data(phone=phone[:30])
    await state.set_state(Order.delivery)
    kb = InlineKeyboardBuilder()
    for d in ("СДЭК", "Курьер", "Самовывоз"):
        kb.button(text=d, callback_data=f"dlv:{d}")
    kb.adjust(3)
    await message.answer("Спасибо!", reply_markup=ReplyKeyboardRemove())
    await message.answer("Выберите способ доставки:", reply_markup=kb.as_markup())


@router.callback_query(Order.delivery, F.data.startswith("dlv:"))
async def order_delivery(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await state.update_data(delivery=cb.data.split(":", 1)[1])
    uid = cb.from_user.id
    total = cart_total(uid)
    order_no = random.randint(1000, 9999)
    await state.update_data(order_no=order_no)

    if PAYMENT_TOKEN:
        items = CARTS.get(uid, [])
        await bot.send_invoice(
            chat_id=uid,
            title=f"Заказ №{order_no} — {SHOP}",
            description=", ".join(f"{PRODUCTS[i['id']]['name']} ({i['size']})" for i in items)[:255],
            payload=f"order-{order_no}",
            provider_token=PAYMENT_TOKEN,
            currency="RUB",
            prices=[LabeledPrice(label=f"{PRODUCTS[i['id']]['name']}, {i['size']}", amount=PRODUCTS[i["id"]]["price"] * 100) for i in items],
        )
        await cb.message.answer("Это демо: оплата работает в тестовом режиме, деньги не списываются.")
    else:
        kb = InlineKeyboardBuilder()
        kb.button(text=f"Подтвердить заказ на {rub(total)}", callback_data="confirm")
        await cb.message.answer(
            "Проверьте заказ и подтвердите. В демо оплата не подключена — "
            "в настоящем магазине здесь будет онлайн-оплата.",
            reply_markup=kb.as_markup(),
        )
    await cb.answer()


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await q.answer(ok=True)


@router.message(F.successful_payment)
async def paid(message: Message, state: FSMContext, bot: Bot):
    await finish_order(message.from_user.id, message.from_user.username, state, bot, paid=True)


@router.callback_query(Order.delivery, F.data == "confirm")
async def confirm(cb: CallbackQuery, state: FSMContext, bot: Bot):
    await finish_order(cb.from_user.id, cb.from_user.username, state, bot, paid=False)
    await cb.answer()


async def finish_order(uid: int, username: str | None, state: FSMContext, bot: Bot, paid: bool):
    data = await state.get_data()
    items = CARTS.get(uid, [])
    total = cart_total(uid)
    order_no = data.get("order_no", random.randint(1000, 9999))
    lines = "\n".join(f"• {PRODUCTS[i['id']]['name']}, {i['size']} — {rub(PRODUCTS[i['id']]['price'])}" for i in items)

    await bot.send_message(
        uid,
        f"Спасибо! Заказ №{order_no} принят 🤍\n\n{lines}\n\nИтого: <b>{rub(total)}</b>\n"
        f"Доставка: {data.get('delivery', '—')}\n\nМы напишем, когда заказ будет передан в доставку.",
    )

    if ADMIN_ID:
        who = f"@{username}" if username else str(uid)
        await bot.send_message(
            ADMIN_ID,
            f"🛍 <b>Новый заказ №{order_no}</b> ({'оплачен' if paid else 'без оплаты'})\n\n{lines}\n\n"
            f"Итого: <b>{rub(total)}</b>\nКлиент: {data.get('name', '—')}, {data.get('phone', '—')} ({who})\n"
            f"Доставка: {data.get('delivery', '—')}",
        )

    CARTS.pop(uid, None)
    await state.clear()

    kb = InlineKeyboardBuilder()
    kb.button(text="Написать →", url=CONTACT_URL)
    kb.button(text="🛍 Вернуться в каталог", callback_data="catalog")
    kb.adjust(1)
    await bot.send_message(
        uid,
        PITCH,
        reply_markup=kb.as_markup(),
    )


@router.callback_query(F.data == "pitch")
async def pitch(cb: CallbackQuery):
    kb = InlineKeyboardBuilder()
    kb.button(text="Написать →", url=CONTACT_URL)
    kb.button(text="🛍 Сначала посмотрю каталог", callback_data="catalog")
    kb.adjust(1)
    await cb.message.answer(
        PITCH,
        reply_markup=kb.as_markup(),
    )
    await cb.answer()


@router.message(Command("myid"))
async def my_id(message: Message):
    await message.answer(f"Ваш Telegram ID: <code>{message.from_user.id}</code>\nВпишите его в .env как ADMIN_ID.")


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

import logging
log = logging.getLogger(__name__)
import json
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from database.db import (
    get_user, create_order, get_order, get_customer_orders,
    get_responses_for_order, accept_response, update_order
)
from bot.constants import OrderStates
from keyboards.kb import (
    single_category_kb, subcategory_kb, price_type_kb,
    city_kb, district_kb, photos_kb, order_confirm_kb,
    my_order_kb, response_card_kb, main_menu_kb
)
from services.notifications import notify_executors

router = Router()

STATUS_LABELS = {
    "new": "🆕 Новый",
    "active": "🔄 В работе",
    "done": "✅ Выполнен",
    "cancelled": "❌ Отменён",
}


# ─── CREATE ORDER ─────────────────────────────────────────────

@router.message(F.text == "📋 Создать заказ", StateFilter("*"))
async def start_create_order(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    if not user or not user.get("is_customer"):
        await message.answer("⚠️ Эта функция доступна только заказчикам.\n"
                             "Перейдите в Настройки → Добавить роль заказчика.")
        return
    await state.clear()
    await message.answer(
        "📂 <b>Новый заказ — шаг 1/5</b>\n\nВыберите категорию услуги:",
        reply_markup=single_category_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.choosing_category)


@router.callback_query(OrderStates.choosing_category, F.data.startswith("ocat:"))
async def on_order_category(call: CallbackQuery, state: FSMContext):
    cat = call.data.split(":", 1)[1]
    await state.update_data(category=cat)
    await call.message.edit_text(
        f"✅ Категория: <b>{cat}</b>\n\n"
        "📋 Выберите подкатегорию:",
        reply_markup=subcategory_kb(cat),
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.choosing_subcategory)


@router.callback_query(OrderStates.choosing_subcategory, F.data.startswith("sub:"))
async def on_order_subcategory(call: CallbackQuery, state: FSMContext):
    sub = call.data.split(":", 1)[1]
    if sub == "back":
        await call.message.edit_text(
            "📂 Выберите категорию:", reply_markup=single_category_kb()
        )
        await state.set_state(OrderStates.choosing_category)
        return
    await state.update_data(subcategory=sub)
    await call.message.edit_text(
        f"<b>Шаг 2/5</b> — Опишите задачу\n\n"
        "Что конкретно нужно сделать? Чем подробнее — тем лучше отклики:",
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.entering_description)


@router.message(OrderStates.entering_description, F.text)
async def on_order_description(message: Message, state: FSMContext):
    desc = message.text.strip()
    if len(desc) < 10:
        await message.answer("⚠️ Слишком короткое описание. Напишите подробнее (минимум 10 символов):")
        return
    await state.update_data(description=desc)

    # Если нет координат — просим геолокацию прямо здесь
    user = await get_user(message.from_user.id)
    if not user.get("latitude") or not user.get("longitude"):
        from keyboards.kb import geo_request_kb
        await message.answer(
            "📍 <b>Где нужно выполнить работу?</b>\n\n"
            "Поделитесь геолокацией — мастера рядом с вами увидят заказ первыми!\n"
            "<i>Или нажмите «Пропустить»</i>",
            reply_markup=geo_request_kb(),
            parse_mode="HTML"
        )
        await state.set_state(OrderStates.choosing_district)
        return

    # Координаты уже есть — сразу к цене
    await state.update_data(latitude=user["latitude"], longitude=user["longitude"])
    await message.answer(
        "<b>Шаг 3/5</b> — Бюджет\n\nУкажите ожидаемую стоимость:",
        reply_markup=price_type_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.entering_price)



@router.message(OrderStates.choosing_district, F.location)
async def on_order_geo_received(message: Message, state: FSMContext):
    """Геолокация получена во время создания заказа."""
    lat = message.location.latitude
    lon = message.location.longitude
    await state.update_data(latitude=lat, longitude=lon)
    # Save to user profile too
    await update_user(message.from_user.id, latitude=lat, longitude=lon)
    await message.answer(
        "✅ Отлично! Мастера рядом с вами увидят заказ первыми.\n\n"
        "<b>Шаг 3/5</b> — Бюджет. Укажите ожидаемую стоимость:",
        reply_markup=price_type_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.entering_price)


@router.message(OrderStates.choosing_district, F.text == "⏭ Пропустить (выбрать город)")
async def on_order_geo_skipped(message: Message, state: FSMContext):
    """Пропустил гео — предлагаем выбрать район."""
    from keyboards.kb import district_feed_kb
    from bot.constants import MINSK_DISTRICTS
    from aiogram.utils.keyboard import ReplyKeyboardBuilder
    from aiogram.types import KeyboardButton

    builder = ReplyKeyboardBuilder()
    for d in MINSK_DISTRICTS:
        builder.row(KeyboardButton(text=d))
    await message.answer(
        "📍 Выберите район Минска — мастера из вашего района увидят заказ первыми:",
        reply_markup=builder.as_markup(resize_keyboard=True, one_time_keyboard=True)
    )
    await state.set_state(OrderStates.choosing_district)
    await state.update_data(awaiting_district=True)


@router.message(OrderStates.choosing_district, F.text)
async def on_order_district_selected(message: Message, state: FSMContext):
    """Пользователь выбрал район."""
    data = await state.get_data()
    if not data.get("awaiting_district"):
        return
    from bot.constants import MINSK_DISTRICTS
    district = message.text.strip()
    if district in MINSK_DISTRICTS:
        await state.update_data(district=district, awaiting_district=False)
    await message.answer(
        "<b>Шаг 3/5</b> — Бюджет. Укажите ожидаемую стоимость:",
        reply_markup=price_type_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.entering_price)


@router.callback_query(OrderStates.entering_price, F.data == "price:negotiable")
async def on_price_negotiable(call: CallbackQuery, state: FSMContext):
    await state.update_data(is_negotiable=1, price_from=0, price_to=0)
    from bot.constants import CITIES
    if len(CITIES) == 1:
        await state.update_data(city=CITIES[0])
        user = await get_user(call.from_user.id)
        if user and user.get("latitude") and user.get("longitude"):
            await state.update_data(latitude=user["latitude"], longitude=user["longitude"])
        await ask_photos(call.message, state)
    else:
        await call.message.edit_text(
            "<b>Шаг 4/5</b> — Город\n\nГде нужно выполнить работу?",
            reply_markup=city_kb(),
            parse_mode="HTML"
        )
        await state.set_state(OrderStates.choosing_city)


@router.callback_query(OrderStates.entering_price, F.data == "price:set")
async def on_price_set(call: CallbackQuery, state: FSMContext):
    await call.message.edit_text(
        "Введите бюджет — одно число (например: <b>150</b>) "
        "или диапазон через тире (например: <b>100-200</b>):",
        parse_mode="HTML"
    )


@router.message(OrderStates.entering_price, F.text)
async def on_price_entered(message: Message, state: FSMContext):
    text = message.text.strip().replace(" ", "")
    try:
        if "-" in text:
            parts = text.split("-")
            price_from = int(parts[0])
            price_to = int(parts[1])
        else:
            price_from = int(text)
            price_to = price_from
    except ValueError:
        await message.answer("⚠️ Введите число или диапазон. Например: 150 или 100-200")
        return

    await state.update_data(price_from=price_from, price_to=price_to, is_negotiable=0)
    from bot.constants import CITIES
    if len(CITIES) == 1:
        await state.update_data(city=CITIES[0])
        user = await get_user(message.from_user.id)
        if user and user.get("latitude") and user.get("longitude"):
            await state.update_data(latitude=user["latitude"], longitude=user["longitude"])
        await ask_photos_direct(message, state)
    else:
        await message.answer(
            "<b>Шаг 4/5</b> — Город\n\nГде нужно выполнить работу?",
            reply_markup=city_kb(),
            parse_mode="HTML"
        )
        await state.set_state(OrderStates.choosing_city)


@router.callback_query(OrderStates.choosing_city, F.data.startswith("city:"))
async def on_order_city(call: CallbackQuery, state: FSMContext):
    city = call.data.split(":", 1)[1]
    await state.update_data(city=city)

    # Если у пользователя уже есть геолокация — район не спрашиваем
    user = await get_user(call.from_user.id)
    if user and user.get("latitude") and user.get("longitude"):
        # Сохраняем координаты пользователя в заказ
        await state.update_data(
            latitude=user["latitude"],
            longitude=user["longitude"]
        )
        await ask_photos(call.message, state)
        return

    # Только для Минска без гео — спрашиваем район
    if city == "Минск":
        await call.message.edit_text(
            "📍 Укажите район Минска:",
            reply_markup=district_kb()
        )
        await state.set_state(OrderStates.choosing_district)
    else:
        await ask_photos(call.message, state)


@router.callback_query(OrderStates.choosing_district, F.data.startswith("district:"))
async def on_order_district(call: CallbackQuery, state: FSMContext):
    district = call.data.split(":", 1)[1]
    await state.update_data(district=district)
    await ask_photos(call.message, state)


async def ask_photos(message: Message, state: FSMContext):
    await message.edit_text(
        "<b>Шаг 5/5</b> — Фото (необязательно)\n\n"
        "Отправьте до 5 фотографий, которые помогут исполнителю понять задачу.\n"
        "Или нажмите «Пропустить».",
        reply_markup=photos_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OrderStates.uploading_photos)


@router.message(OrderStates.uploading_photos, F.photo)
async def on_photo_uploaded(message: Message, state: FSMContext):
    data = await state.get_data()
    photos = data.get("photos", [])
    if len(photos) >= 5:
        await message.answer("⚠️ Максимум 5 фото. Нажмите «Готово».", reply_markup=photos_kb())
        return
    photo_id = message.photo[-1].file_id
    photos.append(photo_id)
    await state.update_data(photos=photos)
    await message.answer(
        f"📸 Фото добавлено ({len(photos)}/5). Отправьте ещё или нажмите «Готово».",
        reply_markup=photos_kb()
    )


@router.callback_query(OrderStates.uploading_photos, F.data.in_({"photos:skip", "photos:done"}))
async def on_photos_done(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await show_order_preview(call.message, data, state)


async def show_order_preview(message: Message, data: dict, state: FSMContext):
    cat = data.get("category", "")
    sub = data.get("subcategory", "")
    desc = data.get("description", "")
    city = data.get("city", "")
    district = data.get("district", "")
    photos_count = len(data.get("photos", []))

    if data.get("is_negotiable"):
        price_text = "🤝 Договорная"
    else:
        pf, pt = data.get("price_from", 0), data.get("price_to", 0)
        price_text = f"💰 {pf} BYN" if pf == pt else f"💰 {pf}–{pt} BYN"

    location = f"{city}, {district}" if district else city

    preview = (
        f"📋 <b>Предварительный просмотр заказа</b>\n\n"
        f"🗂 <b>Категория:</b> {cat} → {sub}\n"
        f"📝 <b>Описание:</b> {desc}\n"
        f"💵 <b>Бюджет:</b> {price_text}\n"
        f"📍 <b>Местоположение:</b> {location}\n"
        f"📸 <b>Фото:</b> {photos_count} шт.\n\n"
        "Опубликовать заказ?"
    )
    await message.edit_text(preview, reply_markup=order_confirm_kb(), parse_mode="HTML")
    await state.set_state(OrderStates.confirming)


@router.callback_query(OrderStates.confirming, F.data == "order:confirm")
async def on_order_confirmed(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user = await get_user(call.from_user.id)

    order_id = await create_order(
        customer_id=user["id"],
        category=data.get("category", ""),
        subcategory=data.get("subcategory", ""),
        description=data.get("description", ""),
        price_from=data.get("price_from", 0),
        price_to=data.get("price_to", 0),
        is_negotiable=data.get("is_negotiable", 0),
        city=data.get("city", ""),
        district=data.get("district", ""),
        photos=json.dumps(data.get("photos", [])),
        latitude=data.get("latitude"),
        longitude=data.get("longitude"),
    )

    await state.clear()
    await call.message.edit_text(
        f"🎉 <b>Заказ #{order_id} опубликован!</b>\n\n"
        "Исполнители уже видят его в ленте. "
        "Мы уведомим вас, когда появятся отклики. 📩",
        parse_mode="HTML"
    )

    # send AI notifications to matching executors
    order = await get_order(order_id)
    await notify_executors(call.bot, order)

    await call.message.answer(
        "Что дальше?",
        reply_markup=main_menu_kb(
            is_executor=bool(user.get("is_executor")),
            is_customer=bool(user.get("is_customer")),
        )
    )


@router.callback_query(OrderStates.confirming, F.data == "order:cancel")
async def on_order_cancelled(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("❌ Создание заказа отменено.")


# ─── MY ORDERS ───────────────────────────────────────────────

@router.message(F.text == "📂 Мои заказы", StateFilter("*"))
async def show_my_orders(message: Message):
    user = await get_user(message.from_user.id)
    if not user:
        return
    orders = await get_customer_orders(user["id"])
    if not orders:
        await message.answer(
            "У вас пока нет заказов.\n\nНажмите «📋 Создать заказ» чтобы разместить первый!"
        )
        return

    await message.answer(f"📂 <b>Ваши заказы ({len(orders)})</b>", parse_mode="HTML")
    for order in orders[:10]:
        price = "Договорная" if order.get("is_negotiable") else f"{order['price_from']}–{order['price_to']} BYN"
        status = STATUS_LABELS.get(order["status"], order["status"])
        text = (
            f"<b>#{order['id']} {order['category']}</b>\n"
            f"📝 {order['description'][:80]}{'…' if len(order['description']) > 80 else ''}\n"
            f"💰 {price}  •  📍 {order['city']}\n"
            f"Статус: {status}"
        )
        await message.answer(
            text,
            reply_markup=my_order_kb(order["id"], order["status"]),
            parse_mode="HTML"
        )


# ─── VIEW RESPONSES ──────────────────────────────────────────

@router.callback_query(F.data.startswith("responses:"))
async def show_responses(call: CallbackQuery):
    order_id = int(call.data.split(":")[1])
    order = await get_order(order_id)
    responses = await get_responses_for_order(order_id)

    if not responses:
        await call.answer("Откликов пока нет. Ждём исполнителей!", show_alert=True)
        return

    await call.message.answer(
        f"👥 <b>Отклики на заказ #{order_id} ({len(responses)} шт.)</b>\n"
        f"<i>{order['description'][:60]}…</i>",
        parse_mode="HTML"
    )

    for resp in responses:
        stars = "⭐" * round(resp.get("rating") or 0)
        price_text = f"{resp['price']} BYN" if resp.get("price") else "Договорная"
        text = (
            f"👤 <b>{resp['name']}</b>  {stars}\n"
            f"📊 {resp['reviews_cnt']} отзывов\n"
            f"💬 {resp['message']}\n"
            f"💰 Предложил: {price_text}"
        )
        await call.message.answer(
            text,
            reply_markup=response_card_kb(resp["id"], order_id, resp["executor_id"]),
            parse_mode="HTML"
        )


# ─── ACCEPT RESPONSE ─────────────────────────────────────────

@router.callback_query(F.data.startswith("accept:"))
async def on_accept_response(call: CallbackQuery):
    _, response_id, order_id, executor_id = call.data.split(":")
    response_id, order_id, executor_id = int(response_id), int(order_id), int(executor_id)

    await accept_response(response_id, order_id, executor_id)
    order = await get_order(order_id)

    from database.db import get_user_by_id
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    executor_full = await get_user_by_id(executor_id)
    customer = await get_user(call.from_user.id)

    # ── Уведомляем исполнителя + кнопка написать заказчику ──
    if executor_full and customer:
        kb_exec = InlineKeyboardBuilder()
        kb_exec.row(InlineKeyboardButton(
            text="💬 Написать заказчику",
            url=f"tg://user?id={call.from_user.id}"
        ))
        await call.bot.send_message(
            executor_full["tg_id"],
            f"🎉 <b>Вас выбрали исполнителем!</b>\n\n"
            f"📋 Заказ: <b>{order['category']}</b>\n"
            f"📝 {order['description'][:150]}\n\n"
            f"Напишите заказчику <b>{customer['name']}</b> чтобы обсудить детали 👇",
            reply_markup=kb_exec.as_markup(),
            parse_mode="HTML"
        )

    # ── Уведомляем заказчика + кнопка написать исполнителю ──
    if executor_full:
        kb_cust = InlineKeyboardBuilder()
        kb_cust.row(InlineKeyboardButton(
            text="💬 Написать исполнителю",
            url=f"tg://user?id={executor_full['tg_id']}"
        ))
        await call.message.answer(
            f"✅ <b>Вы выбрали исполнителя!</b>\n\n"
            f"👤 <b>{executor_full['name']}</b> уже получил уведомление.\n"
            f"Нажмите кнопку ниже чтобы начать общение в Telegram 👇",
            reply_markup=kb_cust.as_markup(),
            parse_mode="HTML"
        )


# ─── DONE ORDER ──────────────────────────────────────────────

@router.callback_query(F.data.startswith("done_order:"))
async def on_done_order(call: CallbackQuery):
    order_id = int(call.data.split(":")[1])
    await update_order(order_id, status="done")
    order = await get_order(order_id)

    # Update executor's total_orders count
    if order.get("executor_id"):
        from database.db import update_executor_total_orders
        await update_executor_total_orders(order["executor_id"])

    # Ask executor for photo after
    if order.get("executor_id"):
        from database.db import get_user_by_id as _gubi
        exec_user = await _gubi(order["executor_id"])
        if exec_user:
            from aiogram.utils.keyboard import InlineKeyboardBuilder as _IKB
            from aiogram.types import InlineKeyboardButton as _IKBtn
            kb_after = _IKB()
            kb_after.row(_IKBtn(text="📸 Добавить фото результата", callback_data=f"photo_after:{order_id}"))
            kb_after.row(_IKBtn(text="⏭ Пропустить", callback_data="photo_after:skip"))
            try:
                await call.bot.send_message(
                    exec_user["tg_id"],
                    "📸 <b>Заказ закрыт!</b>\n\nДобавьте фото результата работы — "
                    "оно автоматически попадёт в ваше портфолио и повысит рейтинг!",
                    reply_markup=kb_after.as_markup(),
                    parse_mode="HTML"
                )
            except Exception as _e:
                log.warning(f"Suppressed error: {_e}")

    await call.message.answer(
        "✅ <b>Заказ помечен как выполненный!</b>\n\n"
        "Теперь оставьте отзыв об исполнителе — это важно для сообщества 🙏",
        parse_mode="HTML"
    )

    # trigger review flow — заказчик оценивает исполнителя
    if order.get("executor_id"):
        from keyboards.kb import rating_kb
        executor = await get_user_by_id(order["executor_id"])
        if executor:
            await call.message.answer(
                f"⭐ Оцените работу <b>{executor['name']}</b>:",
                reply_markup=rating_kb(order_id, order["executor_id"]),
                parse_mode="HTML"
            )

    # исполнитель оценивает заказчика
    if order.get("executor_id"):
        executor_full = await get_user_by_id(order["executor_id"])
        customer = await get_user(call.from_user.id)
        if executor_full and customer:
            from keyboards.kb import rating_kb
            try:
                await call.bot.send_message(
                    executor_full["tg_id"],
                    f"✅ <b>Заказ закрыт!</b>\n\n"
                    f"Оцените заказчика <b>{customer['name']}</b>:",
                    reply_markup=rating_kb(order_id, customer["id"]),
                    parse_mode="HTML"
                )
            except Exception as _e:
                log.warning(f"Could not send review request to executor: {_e}")


@router.callback_query(F.data.startswith("cancel_order:"))
async def on_cancel_order(call: CallbackQuery):
    order_id = int(call.data.split(":")[1])
    await update_order(order_id, status="cancelled")
    await call.message.edit_text("❌ Заказ отменён.")

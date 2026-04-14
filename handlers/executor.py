import logging
log = logging.getLogger(__name__)
import json
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from database.db import (
    get_user, update_user, get_executor_profile, get_orders_for_executor,
    create_response, get_executor_responses, has_active_subscription,
    toggle_favorite, get_favorites, get_reviews_for_user, get_user_by_id
)
from bot.constants import ResponseStates
from keyboards.kb import (
    order_card_kb, subscription_kb, executor_profile_kb,
    main_menu_kb, back_kb, geo_feed_kb, geo_request_kb
)

router = Router()


# ─── ORDER FEED ──────────────────────────────────────────────

@router.message(F.text == "🔍 Найти заказы", StateFilter("*"))
async def show_order_feed(message: Message):
    user = await get_user(message.from_user.id)
    if not user or not user.get("is_executor"):
        await message.answer("⚠️ Эта функция доступна только исполнителям.")
        return

    profile = await get_executor_profile(user["id"])
    if not profile:
        await message.answer("⚠️ Сначала заполните профиль исполнителя.")
        return

    categories = json.loads(profile.get("categories") or "[]")
    if not categories:
        await message.answer(
            "⚠️ Укажите категории услуг в профиле.\n"
            "Перейдите в 👤 Профиль → ✏️ Категории"
        )
        return

    # Offer geo or city search
    has_geo = user.get("latitude") and user.get("longitude")
    await message.answer(
        "🔍 <b>Как искать заказы?</b>",
        reply_markup=geo_feed_kb(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "feed:geo")
async def feed_by_geo(call: CallbackQuery):
    user = await get_user(call.from_user.id)
    profile = await get_executor_profile(user["id"])
    categories = json.loads(profile.get("categories") or "[]")

    if not user.get("latitude") or not user.get("longitude"):
        # Ask for location
        await call.message.answer(
            "📍 Отправьте геолокацию чтобы найти заказы рядом:",
            reply_markup=geo_request_kb()
        )
        return

    from database.db import get_orders_near_location
    orders = await get_orders_near_location(
        user["id"], user["latitude"], user["longitude"], categories, radius_km=15
    )
    has_sub = await has_active_subscription(user["id"])

    await _send_free_sub_notice(call.message)

    if not orders:
        await call.message.answer(
            "📭 Рядом с вами (15 км) пока нет заказов по вашим категориям.\n\n"
            "Попробуйте поиск по городу 👇",
            reply_markup=geo_feed_kb()
        )
        return

    await call.message.answer(
        f"📍 <b>Заказы рядом с вами ({len(orders)} шт.) — отсортированы по расстоянию</b>",
        parse_mode="HTML"
    )
    await _send_order_cards(call.message, orders[:10], has_sub)


@router.callback_query(F.data == "feed:city")
async def feed_by_city(call: CallbackQuery):
    user = await get_user(call.from_user.id)
    city = user.get("city", "Минск")

    # Предлагаем выбрать район
    from bot.constants import MINSK_DISTRICTS
    from keyboards.kb import district_feed_kb
    districts = MINSK_DISTRICTS if city == "Минск" else []

    if districts:
        await call.message.edit_text(
            "📍 <b>Выберите район " + city + "</b>\n\nЗаказы из вашего района покажем первыми.\nИли выберите «Весь город» чтобы видеть все.",
            reply_markup=district_feed_kb(districts),
            parse_mode="HTML"
        )
    else:
        await _show_city_orders(call.message, user)


@router.callback_query(F.data.startswith("feed_district:"))
async def feed_by_district(call: CallbackQuery):
    user = await get_user(call.from_user.id)
    district = call.data.split(":", 1)[1]

    profile = await get_executor_profile(user["id"])
    categories = json.loads(profile.get("categories") or "[]")
    city = user.get("city", "Минск")
    has_sub = await has_active_subscription(user["id"])

    await _send_free_sub_notice(call.message)

    if district == "all":
        orders = await get_orders_for_executor(user["id"], city, categories)
        title = f"🏙 <b>Все заказы в {city} ({len(orders)} шт.)</b>"
    else:
        from database.db import get_orders_by_district
        orders = await get_orders_by_district(user["id"], city, district, categories)
        title = f"📍 <b>Заказы в районе «{district}» ({len(orders)} шт.)</b>"

    if not orders:
        area = f"районе «{district}»" if district != "all" else city
        await call.message.answer(
            "📭 В " + area + " пока нет новых заказов по вашим категориям.\n\nМы пришлём уведомление как только появится подходящий! 🔔",
            parse_mode="HTML"
        )
        return

    await call.message.answer(title, parse_mode="HTML")
    await _send_order_cards(call.message, orders[:10], has_sub)


async def _show_city_orders(message, user: dict):
    profile = await get_executor_profile(user["id"])
    categories = json.loads(profile.get("categories") or "[]")
    city = user.get("city", "")
    orders = await get_orders_for_executor(user["id"], city, categories)
    has_sub = await has_active_subscription(user["id"])
    await _send_free_sub_notice(message)
    if not orders:
        await message.answer(
            f"📭 В <b>{city}</b> пока нет заказов по вашим категориям.",
            parse_mode="HTML"
        )
        return
    await message.answer(f"🏙 <b>Заказы в {city} ({len(orders)} шт.)</b>", parse_mode="HTML")
    await _send_order_cards(message, orders[:10], has_sub)


@router.message(F.location)
async def on_geo_received_feed(message: Message):
    """Получаем геолокацию прямо в ленте."""
    user = await get_user(message.from_user.id)
    if not user:
        return

    lat = message.location.latitude
    lon = message.location.longitude

    # Save geo to user profile
    await update_user(message.from_user.id, latitude=lat, longitude=lon)

    profile = await get_executor_profile(user["id"])
    if not profile:
        return

    from database.db import get_orders_near_location
    categories = json.loads(profile.get("categories") or "[]")
    orders = await get_orders_near_location(user["id"], lat, lon, categories, radius_km=15)
    has_sub = await has_active_subscription(user["id"])

    await _send_free_sub_notice(message)

    if not orders:
        await message.answer(
            "📭 Рядом с вами (15 км) пока нет заказов по вашим категориям."
        )
        return

    await message.answer(
        f"📍 <b>Заказы рядом ({len(orders)} шт.)</b>",
        parse_mode="HTML"
    )
    await _send_order_cards(message, orders[:10], has_sub)


async def _send_free_sub_notice(message):
    """Уведомление о бесплатном периоде подписки."""
    await message.answer(
        "🎁 <b>Сейчас подписка бесплатная!</b>\n"
        "Вы можете откликаться на любые заказы без ограничений.\n"
        "<i>В будущем подписка будет стоить 15 BYN/месяц — мы предупредим заранее.</i>",
        parse_mode="HTML"
    )


async def _send_order_cards(message, orders: list, has_sub: bool):
    """Отправляет карточки заказов."""
    for order in orders:
        price = "Договорная" if order.get("is_negotiable") else f"{order['price_from']}–{order['price_to']} BYN"
        location = order.get("district") or order.get("city", "")
        dist = f"  •  📍 {order['distance_str']}" if order.get("distance_str") else ""
        text = (
            f"🆕 <b>{order['category']}</b>\n"
            f"📝 {order['description'][:120]}{'…' if len(order['description']) > 120 else ''}\n"
            f"💰 {price}  •  📍 {location}{dist}\n"
            f"⭐ Заказчик: {round(order.get('customer_rating') or 0, 1)}"
        )
        await message.answer(
            text,
            reply_markup=order_card_kb(order["id"], has_sub),
            parse_mode="HTML"
        )



@router.callback_query(F.data.startswith("respond:"))
async def start_respond(call: CallbackQuery, state: FSMContext):
    order_id = int(call.data.split(":")[1])
    user = await get_user(call.from_user.id)

    has_sub = await has_active_subscription(user["id"])
    if not has_sub:
        await call.answer("🔒 Нужна подписка для отклика!", show_alert=True)
        await call.message.answer(
            "Оформите подписку, чтобы откликаться на заказы:",
            reply_markup=subscription_kb()
        )
        return

    await state.update_data(order_id=order_id)
    await call.message.answer(
        "✍️ Напишите сообщение заказчику — расскажите о себе и почему вы подходите для этой задачи:"
    )
    await state.set_state(ResponseStates.entering_message)


@router.message(ResponseStates.entering_message, F.text)
async def on_response_message(message: Message, state: FSMContext):
    msg = message.text.strip()
    if len(msg) < 10:
        await message.answer("⚠️ Слишком коротко. Напишите хотя бы пару предложений:")
        return
    await state.update_data(resp_message=msg)
    await message.answer(
        "💰 Укажите вашу цену за эту работу (в BYN).\n"
        "Или напишите <b>0</b> если хотите договориться лично:",
        parse_mode="HTML"
    )
    await state.set_state(ResponseStates.entering_price)


@router.message(ResponseStates.entering_price, F.text)
async def on_response_price(message: Message, state: FSMContext):
    try:
        price = int(message.text.strip())
    except ValueError:
        await message.answer("⚠️ Введите число (например: 150 или 0):")
        return

    data = await state.get_data()
    order_id = data["order_id"]
    user = await get_user(message.from_user.id)

    resp_id = await create_response(
        order_id=order_id,
        executor_id=user["id"],
        message=data["resp_message"],
        price=price
    )

    if resp_id is None:
        await message.answer("⚠️ Вы уже откликались на этот заказ!")
        await state.clear()
        return

    await state.clear()

    # notify customer
    from database.db import get_order, get_user_by_id
    order = await get_order(order_id)
    customer = await get_user_by_id(order["customer_id"])
    if customer:
        price_text = f"{price} BYN" if price > 0 else "Договорная"
        await message.bot.send_message(
            customer["tg_id"],
            f"📩 <b>Новый отклик на заказ #{order_id}!</b>\n\n"
            f"👤 <b>{user['name']}</b>  ⭐ {round(user.get('rating') or 0, 1)}\n"
            f"💰 {price_text}\n"
            f"💬 {data['resp_message'][:200]}\n\n"
            f"Перейдите в «📂 Мои заказы» чтобы просмотреть все отклики.",
            parse_mode="HTML"
        )

    await message.answer(
        "✅ <b>Отклик отправлен!</b>\n\n"
        "Заказчик получил уведомление. Если он выберет вас — вы получите контакт. 🤝",
        parse_mode="HTML"
    )


# ─── MY RESPONSES ────────────────────────────────────────────

@router.message(F.text == "📨 Мои отклики", StateFilter("*"))
async def show_my_responses(message: Message):
    user = await get_user(message.from_user.id)
    if not user:
        return

    responses = await get_executor_responses(user["id"])
    if not responses:
        await message.answer(
            "У вас пока нет откликов.\n\nПерейдите в «🔍 Найти заказы» и откликнитесь!"
        )
        return

    STATUS = {
        "pending": "⏳ Ожидает",
        "accepted": "✅ Выбран",
        "rejected": "❌ Отклонён",
    }

    await message.answer(f"📨 <b>Ваши отклики ({len(responses)})</b>", parse_mode="HTML")
    for resp in responses[:10]:
        status = STATUS.get(resp["status"], resp["status"])
        order_status = resp.get("order_status", "")
        text = (
            f"<b>#{resp['order_id']} {resp['category']}</b>\n"
            f"📍 {resp['city']}\n"
            f"💬 {resp['message'][:80]}…\n"
            f"Статус отклика: {status}"
        )
        await message.answer(text, parse_mode="HTML")


# ─── VIEW EXECUTOR PROFILE (public) ──────────────────────────

@router.callback_query(F.data.startswith("view_profile:"))
async def view_executor_profile(call: CallbackQuery):
    executor_db_id = int(call.data.split(":")[1])
    executor = await get_user_by_id(executor_db_id)
    if not executor:
        await call.answer("Профиль не найден", show_alert=True)
        return

    profile = await get_executor_profile(executor_db_id)
    reviews = await get_reviews_for_user(executor_db_id, limit=3)

    cats = json.loads(profile.get("categories") or "[]") if profile else []
    cats_text = ", ".join(cats) if cats else "Не указано"
    rating = round(executor.get("rating") or 0, 1)
    stars = "⭐" * round(rating) if rating else "Нет оценок"

    total_orders = profile.get("total_orders", 0) if profile else 0
    verified = "✅ " if executor.get("is_verified") else ""
    pro = "⭐ PRO  " if executor.get("is_pro") else ""

    text = (
        f"👤 <b>{verified}{executor['name']}</b>  {pro}\n"
        f"{stars}  {rating}/5  •  {executor.get('reviews_cnt', 0)} отзывов\n"
        f"✅ Выполнено заказов: <b>{total_orders}</b>\n"
        f"📍 {executor.get('city', 'Не указан')}\n"
        f"🛠 {cats_text}\n"
    )

    if profile and profile.get("description"):
        text += f"\n📝 {profile['description']}\n"

    if reviews:
        text += "\n<b>Последние отзывы:</b>\n"
        for r in reviews:
            stars_r = "⭐" * r["rating"]
            text += f"{stars_r} {r['author_name']}: {r.get('comment', '')[:80]}\n"

    # check if in favorites
    viewer = await get_user(call.from_user.id)
    is_fav = False
    if viewer:
        from database.db import get_favorites
        favs = await get_favorites(viewer["id"])
        is_fav = any(f["id"] == executor_db_id for f in favs)

    # Add portfolio button if photos exist
    portfolio = json.loads(profile.get("portfolio") or "[]") if profile else []

    from aiogram.utils.keyboard import InlineKeyboardBuilder as _IKB
    from aiogram.types import InlineKeyboardButton as _IKBtn
    kb = _IKB()
    fav_text = "❤️ В избранном" if is_fav else "🤍 В избранное"
    kb.row(_IKBtn(text=fav_text, callback_data=f"fav:{executor['tg_id']}"))
    kb.row(_IKBtn(text="💬 Написать", url=f"tg://user?id={executor['tg_id']}"))
    if portfolio:
        kb.row(_IKBtn(
            text=f"📸 Портфолио ({len(portfolio)} фото)",
            callback_data=f"portfolio:{executor_db_id}"
        ))

    await call.message.answer(
        text,
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )



@router.callback_query(F.data.startswith("portfolio:"))
async def show_portfolio(call: CallbackQuery):
    executor_db_id = int(call.data.split(":")[1])
    profile = await get_executor_profile(executor_db_id)
    executor = await get_user_by_id(executor_db_id)

    if not profile:
        await call.answer("Портфолио пусто", show_alert=True)
        return

    portfolio = json.loads(profile.get("portfolio") or "[]")
    if not portfolio:
        await call.answer("У мастера пока нет фото работ", show_alert=True)
        return

    await call.message.answer(
        "📸 <b>Портфолио — " + executor['name'] + "</b>\n" + str(len(portfolio)) + " фото работ:",
        parse_mode="HTML"
    )

    # Send photos as media group (max 10)
    from aiogram.types import InputMediaPhoto
    photos = portfolio[:10]

    if len(photos) == 1:
        await call.message.answer_photo(
            photo=photos[0],
            caption=f"Работа мастера {executor['name']}"
        )
    else:
        media = [InputMediaPhoto(media=p) for p in photos]
        # Send in groups of max 10
        await call.bot.send_media_group(
            chat_id=call.from_user.id,
            media=media
        )


# ─── FAVORITES ───────────────────────────────────────────────

@router.callback_query(F.data.startswith("fav:"))
async def on_toggle_favorite(call: CallbackQuery):
    executor_tg_id = int(call.data.split(":")[1])

    # find executor by tg_id
    executor = await get_user(executor_tg_id)
    viewer = await get_user(call.from_user.id)
    if not executor or not viewer:
        await call.answer("Ошибка", show_alert=True)
        return

    added = await toggle_favorite(viewer["id"], executor["id"])
    await call.answer(
        "❤️ Добавлен в избранное!" if added else "💔 Удалён из избранного"
    )
    # update button
    await call.message.edit_reply_markup(
        reply_markup=executor_profile_kb(executor_tg_id, added)
    )


@router.message(F.text == "❤️ Избранное", StateFilter("*"))
async def show_favorites(message: Message):
    user = await get_user(message.from_user.id)
    if not user:
        return
    favs = await get_favorites(user["id"])
    if not favs:
        await message.answer(
            "💔 Список избранных пуст.\n\n"
            "Найдите хорошего мастера и добавьте его в избранное через его профиль!"
        )
        return

    await message.answer(f"❤️ <b>Избранные мастера ({len(favs)})</b>", parse_mode="HTML")
    for fav in favs:
        cats = json.loads(fav.get("categories") or "[]")
        rating = round(fav.get("rating") or 0, 1)
        text = (
            f"👤 <b>{fav['name']}</b>  ⭐ {rating}\n"
            f"📍 {fav.get('city', '')}  •  {', '.join(cats[:2])}"
        )
        await message.answer(
            text,
            reply_markup=executor_profile_kb(fav["tg_id"], True),
            parse_mode="HTML"
        )

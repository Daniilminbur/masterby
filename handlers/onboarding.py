import json
from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from database.db import get_user, create_user, update_user, upsert_executor_profile
from bot.constants import OnboardingStates
from keyboards.kb import (
    role_selection_kb, city_kb, categories_kb, main_menu_kb, skip_kb, geo_request_kb
)

router = Router()


# ─── /start ──────────────────────────────────────────────────

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user = await get_user(message.from_user.id)

    if user and user.get("name"):
        # returning user
        await message.answer(
            f"👋 С возвращением, <b>{user['name']}</b>!\n\n"
            "Чем займёмся сегодня?",
            reply_markup=main_menu_kb(
                is_executor=bool(user.get("is_executor")),
                is_customer=bool(user.get("is_customer")),
            ),
            parse_mode="HTML"
        )
        return

    # new user
    await create_user(message.from_user.id, message.from_user.username)
    await message.answer(
        "👋 Добро пожаловать в <b>MasterBy</b>!\n\n"
        "Биржа услуг по всей Беларуси — соединяем заказчиков и мастеров.\n\n"
        "Кем вы хотите быть? Можно совмещать обе роли 👇",
        reply_markup=role_selection_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OnboardingStates.choosing_role)


# ─── ROLE SELECTION ──────────────────────────────────────────

@router.callback_query(OnboardingStates.choosing_role, F.data.startswith("role:"))
async def on_role_selected(call: CallbackQuery, state: FSMContext):
    role = call.data.split(":")[1]
    is_executor = role in ("executor", "both")
    is_customer = role in ("customer", "both")

    await state.update_data(is_executor=is_executor, is_customer=is_customer)
    await call.message.edit_text(
        "Отлично! Теперь введите ваше имя (как вас будут видеть другие):"
    )
    await state.set_state(OnboardingStates.entering_name)


# ─── NAME ────────────────────────────────────────────────────

@router.message(OnboardingStates.entering_name, F.text)
async def on_name_entered(message: Message, state: FSMContext):
    name = message.text.strip()
    if len(name) < 2 or len(name) > 64:
        await message.answer("⚠️ Имя должно быть от 2 до 64 символов. Попробуйте ещё раз:")
        return

    await state.update_data(name=name)
    await message.answer(
        f"Приятно познакомиться, <b>{name}</b>! 🤝\n\n"
        "Укажите ваш номер телефона (или /skip чтобы пропустить):",
        reply_markup=skip_kb("skip_phone"),
        parse_mode="HTML"
    )
    await state.set_state(OnboardingStates.entering_phone)


# ─── PHONE ───────────────────────────────────────────────────

@router.message(OnboardingStates.entering_phone, F.text)
async def on_phone_entered(message: Message, state: FSMContext):
    phone = message.text.strip()
    # basic validation: allow +375 or 80 format
    digits = "".join(c for c in phone if c.isdigit())
    if len(digits) < 9:
        await message.answer("⚠️ Неверный формат телефона. Пример: +375291234567")
        return
    await state.update_data(phone=phone)
    await ask_city(message, state)


@router.callback_query(OnboardingStates.entering_phone, F.data == "skip_phone")
async def on_phone_skipped(call: CallbackQuery, state: FSMContext):
    await call.message.edit_text("Телефон пропущен. Перейдём к городу.")
    await ask_city(call.message, state)


def _guess_city(lat: float, lon: float) -> str:
    """Определяет белорусский город по координатам."""
    cities = {
        "Минск":    (53.9045, 27.5615),
        "Брест":    (52.0976, 23.7341),
        "Гродно":   (53.6884, 23.8258),
        "Витебск":  (55.1904, 30.2049),
        "Гомель":   (52.4412, 30.9878),
        "Могилёв":  (53.9168, 30.3449),
    }
    import math
    closest = "Другой город"
    min_dist = 9999
    for city, (clat, clon) in cities.items():
        dist = math.sqrt((lat - clat)**2 + (lon - clon)**2)
        if dist < min_dist:
            min_dist = dist
            closest = city
    return closest if min_dist < 1.5 else "Другой город"



async def ask_city(message: Message, state: FSMContext):
    from bot.constants import CITIES
    # Если один город — проставляем автоматически, но GPS всё равно просим
    if len(CITIES) == 1:
        await state.update_data(city=CITIES[0])
        await message.answer(
            "📍 <b>Поделитесь геолокацией</b>\n\n"
            "Это нужно чтобы показывать заказы рядом с вами — "
            "исполнители найдут вас быстрее.\n\n"
            "<i>Или нажмите «Пропустить» — заказы покажем по всему Минску.</i>",
            reply_markup=geo_request_kb(),
            parse_mode="HTML"
        )
        await state.set_state(OnboardingStates.choosing_city)
        return

    await message.answer(
        "📍 <b>Укажите ваше местоположение</b>\n\n"
        "Нажмите кнопку ниже чтобы поделиться геолокацией — "
        "так исполнители смогут находить заказы рядом с вами.\n\n"
        "<i>Или пропустите и выберите город вручную.</i>",
        reply_markup=geo_request_kb(),
        parse_mode="HTML"
    )
    await state.set_state(OnboardingStates.choosing_city)


@router.message(OnboardingStates.choosing_city, F.location)
async def on_geo_received_onboarding(message: Message, state: FSMContext):
    lat = message.location.latitude
    lon = message.location.longitude
    await state.update_data(latitude=lat, longitude=lon)
    # Determine city by rough coordinates (Belarus cities)
    city = _guess_city(lat, lon)
    await state.update_data(city=city)
    await message.answer(
        f"✅ Геолокация получена! Определён город: <b>{city}</b>",
        parse_mode="HTML"
    )
    data = await state.get_data()
    if data.get("is_executor"):
        await message.answer(
            "🛠 Выберите категории услуг, которые вы оказываете:",
            reply_markup=categories_kb([])
        )
        await state.set_state(OnboardingStates.choosing_categories)
    else:
        await finish_onboarding(message, state)


@router.message(OnboardingStates.choosing_city, F.text == "⏭ Пропустить (выбрать город)")
async def on_geo_skipped_onboarding(message: Message, state: FSMContext):
    from bot.constants import CITIES
    if len(CITIES) == 1:
        # Один город — пропускаем выбор, идём дальше
        data = await state.get_data()
        if data.get("is_executor"):
            await message.answer(
                "🛠 Выберите категории услуг:",
                reply_markup=categories_kb([])
            )
            await state.set_state(OnboardingStates.choosing_categories)
        else:
            await finish_onboarding(message, state)
    else:
        await message.answer("📍 Выберите ваш город:", reply_markup=city_kb())


# ─── CITY ────────────────────────────────────────────────────

@router.callback_query(OnboardingStates.choosing_city, F.data.startswith("city:"))
async def on_city_selected(call: CallbackQuery, state: FSMContext):
    city = call.data.split(":", 1)[1]
    await state.update_data(city=city)
    data = await state.get_data()

    if data.get("is_executor"):
        await call.message.edit_text(
            "🛠 Выберите категории услуг, которые вы оказываете:\n"
            "<i>(можно выбрать несколько)</i>",
            reply_markup=categories_kb([]),
            parse_mode="HTML"
        )
        await state.set_state(OnboardingStates.choosing_categories)
    else:
        await finish_onboarding(call.message, state)


# ─── CATEGORIES (executor) ───────────────────────────────────

@router.callback_query(OnboardingStates.choosing_categories, F.data.startswith("cat:"))
async def on_category_toggled(call: CallbackQuery, state: FSMContext):
    cat = call.data.split(":", 1)[1]

    if cat == "done":
        data = await state.get_data()
        selected = data.get("selected_categories", [])
        if not selected:
            await call.answer("⚠️ Выберите хотя бы одну категорию!", show_alert=True)
            return
        await call.message.edit_text(
            "📝 Напишите короткое описание о себе — что умеете, опыт, особенности.\n"
            "<i>Или нажмите «Пропустить»</i>",
            reply_markup=skip_kb("skip_desc"),
            parse_mode="HTML"
        )
        await state.set_state(OnboardingStates.entering_description)
        return

    data = await state.get_data()
    selected = data.get("selected_categories", [])
    if cat in selected:
        selected.remove(cat)
    else:
        selected.append(cat)
    await state.update_data(selected_categories=selected)

    await call.message.edit_reply_markup(reply_markup=categories_kb(selected))
    await call.answer()


@router.message(OnboardingStates.entering_description, F.text)
async def on_desc_entered(message: Message, state: FSMContext):
    await state.update_data(description=message.text.strip())
    await finish_onboarding(message, state)


@router.callback_query(OnboardingStates.entering_description, F.data == "skip_desc")
async def on_desc_skipped(call: CallbackQuery, state: FSMContext):
    await finish_onboarding(call.message, state)


# ─── FINISH ──────────────────────────────────────────────────

async def finish_onboarding(message: Message, state: FSMContext):
    data = await state.get_data()
    tg_id = message.chat.id

    # save user
    await update_user(
        tg_id,
        name=data.get("name"),
        phone=data.get("phone"),
        city=data.get("city"),
        is_executor=int(data.get("is_executor", False)),
        is_customer=int(data.get("is_customer", False)),
    )

    # save executor profile
    if data.get("is_executor"):
        user = await get_user(tg_id)
        await upsert_executor_profile(
            user["id"],
            categories=json.dumps(data.get("selected_categories", []), ensure_ascii=False),
            description=data.get("description", ""),
        )

    await state.clear()
    user = await get_user(tg_id)

    role_text = []
    if user.get("is_customer"):
        role_text.append("📋 Заказчик")
    if user.get("is_executor"):
        role_text.append("🔨 Исполнитель")

    await message.answer(
        f"🎉 <b>Профиль создан!</b>\n\n"
        f"👤 {user['name']}\n"
        f"📍 {user['city']}\n"
        f"🎭 {' + '.join(role_text)}\n\n"
        f"Добро пожаловать в MasterBy! 🚀",
        reply_markup=main_menu_kb(
            is_executor=bool(user.get("is_executor")),
            is_customer=bool(user.get("is_customer")),
        ),
        parse_mode="HTML"
    )

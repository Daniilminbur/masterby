import logging
log = logging.getLogger(__name__)
import json
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from database.db import (
    get_user, update_user, get_executor_profile, upsert_executor_profile,
    get_reviews_for_user, create_review, has_review, has_active_subscription,
    activate_subscription, get_stats
)
from bot.constants import ProfileStates, ReviewStates
from keyboards.kb import (
    my_profile_kb, categories_kb, city_kb, rating_kb,
    subscription_kb, main_menu_kb, skip_kb
)
import os

router = Router()
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "0").split(",") if x.strip().isdigit()]


# ─── PROFILE ─────────────────────────────────────────────────

@router.message(F.text == "👤 Профиль", StateFilter("*"))
async def show_profile(message: Message, state: FSMContext):
    await state.clear()  # сброс любого активного состояния
    user = await get_user(message.from_user.id)
    if not user or not user.get("name"):
        await message.answer("⚠️ Профиль не заполнен. Введите /start")
        return

    profile = await get_executor_profile(user["id"]) if user.get("is_executor") else None
    reviews = await get_reviews_for_user(user["id"], limit=3)
    has_sub = await has_active_subscription(user["id"])

    rating = round(user.get("rating") or 0, 1)
    stars = ("⭐" * round(rating)) if rating else "Нет оценок"

    roles = []
    if user.get("is_customer"):
        roles.append("📋 Заказчик")
    if user.get("is_executor"):
        roles.append("🔨 Исполнитель")

    sub_text = ""
    if user.get("is_executor"):
        if has_sub:
            sub_until = (user.get("sub_until") or "")[:10]
            sub_text = f"\n💳 Подписка активна до {sub_until}"
        else:
            sub_text = "\n⚠️ Подписка не активна"

    # Get total orders done
    total_done = 0
    if user.get("is_executor"):
        profile_data = await get_executor_profile(user["id"]) if user.get("is_executor") else None
        total_done = profile_data.get("total_orders", 0) if profile_data else 0

    text = (
        f"👤 <b>{user['name']}</b>\n"
        f"{stars}  {rating}/5  •  {user.get('reviews_cnt', 0)} отзывов\n"
        f"✅ Выполнено заказов: <b>{total_done}</b>\n"
        f"📍 {user.get('city', 'Не указан')}\n"
        f"🎭 {' + '.join(roles)}"
        f"{sub_text}\n"
    )

    if profile:
        cats = json.loads(profile.get("categories") or "[]")
        if cats:
            text += f"\n🛠 <b>Категории:</b> {', '.join(cats)}\n"
        if profile.get("description"):
            text += f"📝 {profile['description']}\n"

    if reviews:
        text += "\n<b>Последние отзывы:</b>\n"
        for r in reviews:
            s = "⭐" * r["rating"]
            text += f"{s} {r['author_name']}: {(r.get('comment') or '')[:80]}\n"

    await message.answer(text, reply_markup=my_profile_kb(), parse_mode="HTML")


@router.callback_query(F.data == "edit:name")
async def edit_name(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Введите новое имя:")
    await state.set_state(ProfileStates.editing_name)


@router.message(ProfileStates.editing_name, F.text)
async def on_name_edit(message: Message, state: FSMContext):
    name = message.text.strip()
    if 2 <= len(name) <= 64:
        await update_user(message.from_user.id, name=name)
        await state.clear()
        await message.answer(f"✅ Имя изменено на <b>{name}</b>", parse_mode="HTML")
    else:
        await message.answer("⚠️ Имя должно быть от 2 до 64 символов:")


@router.callback_query(F.data == "edit:desc")
async def edit_desc(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Введите описание о себе (опыт, специализация, преимущества):")
    await state.set_state(ProfileStates.editing_description)


@router.message(ProfileStates.editing_description, F.text)
async def on_desc_edit(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    await upsert_executor_profile(user["id"], description=message.text.strip())
    await state.clear()
    await message.answer("✅ Описание обновлено!")


@router.callback_query(F.data == "edit:city")
async def edit_city(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Выберите новый город:", reply_markup=city_kb())
    # reuse onboarding city flow but return to profile
    await state.set_state(ProfileStates.editing_name)  # dummy - handled below


@router.callback_query(F.data == "edit:categories")
async def edit_categories(call: CallbackQuery, state: FSMContext):
    user = await get_user(call.from_user.id)
    profile = await get_executor_profile(user["id"])
    current = json.loads(profile.get("categories") or "[]") if profile else []
    await state.update_data(selected_categories=current)
    await call.message.answer(
        "Выберите категории услуг:",
        reply_markup=categories_kb(current)
    )
    from bot.constants import OnboardingStates
    await state.set_state(OnboardingStates.choosing_categories)


@router.callback_query(F.data == "edit:portfolio")
async def edit_portfolio(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "📸 Отправьте фото ваших работ (до 10 штук).\n"
        "Они будут видны заказчикам в вашем профиле.",
        reply_markup=skip_kb("portfolio:done")
    )
    await state.set_state(ProfileStates.uploading_portfolio)


@router.message(ProfileStates.uploading_portfolio, F.photo)
async def on_portfolio_photo(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    profile = await get_executor_profile(user["id"])
    portfolio = json.loads(profile.get("portfolio") or "[]") if profile else []
    if len(portfolio) >= 10:
        await message.answer("⚠️ Максимум 10 фото. Нажмите «Готово».")
        return
    portfolio.append(message.photo[-1].file_id)
    await upsert_executor_profile(user["id"], portfolio=json.dumps(portfolio))
    await message.answer(
        f"📸 Добавлено ({len(portfolio)}/10). Ещё или /done",
        reply_markup=skip_kb("portfolio:done")
    )


@router.callback_query(ProfileStates.uploading_portfolio, F.data == "portfolio:done")
async def on_portfolio_done(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("✅ Портфолио обновлено!")


# ─── REVIEWS ─────────────────────────────────────────────────

@router.callback_query(F.data.startswith("rate:"))
async def on_rating_selected(call: CallbackQuery, state: FSMContext):
    _, order_id, to_user_id, rating = call.data.split(":")
    order_id, to_user_id, rating = int(order_id), int(to_user_id), int(rating)

    await state.update_data(
        review_order_id=order_id,
        review_to_user=to_user_id,
        review_rating=rating
    )
    stars = "⭐" * rating
    await call.message.edit_text(
        f"Оценка: {stars}\n\nНапишите комментарий (или /skip):",
        reply_markup=skip_kb("review:skip")
    )
    await state.set_state(ReviewStates.entering_comment)


@router.message(ReviewStates.entering_comment, F.text)
async def on_review_comment(message: Message, state: FSMContext):
    data = await state.get_data()
    user = await get_user(message.from_user.id)
    await save_review(message, state, data, user, message.text.strip())


@router.callback_query(ReviewStates.entering_comment, F.data == "review:skip")
async def on_review_skip(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user = await get_user(call.from_user.id)
    await save_review(call.message, state, data, user, "")


async def save_review(message, state, data, user, comment):
    from database.db import get_user_by_id as _gubi
    success = await create_review(
        order_id=data["review_order_id"],
        from_user_id=user["id"],
        to_user_id=data["review_to_user"],
        rating=data["review_rating"],
        comment=comment
    )
    await state.clear()
    if success:
        stars = "⭐" * data["review_rating"]
        await message.answer(
            f"✅ <b>Отзыв сохранён!</b>\n\n"
            f"{stars} ({data['review_rating']}/5)\n"
            f"{comment if comment else 'Без комментария'}\n\n"
            "Спасибо — отзывы помогают мастерам получать больше заказов! 🙏",
            parse_mode="HTML"
        )
        # Notify the reviewed person
        reviewed = await _gubi(data["review_to_user"])
        if reviewed:
            try:
                updated = await get_user(reviewed["tg_id"])
                new_rating = round(updated.get("rating") or 0, 1) if updated else 0
                await message.bot.send_message(
                    reviewed["tg_id"],
                    f"⭐ <b>Новый отзыв!</b>\n\n"
                    f"{stars} от {user.get('name', 'пользователя')}\n"
                    f"{comment if comment else ''}\n\n"
                    f"Ваш рейтинг теперь: <b>{new_rating}/5</b>",
                    parse_mode="HTML"
                )
            except Exception as _e:
                log.warning(f"Could not notify reviewed user: {_e}")
    else:
        await message.answer("⚠️ Вы уже оставляли отзыв по этому заказу.")


# ─── SUBSCRIPTION ────────────────────────────────────────────

@router.message(F.text == "💳 Подписка", StateFilter("*"))
async def show_subscription(message: Message, state: FSMContext = None):
    user = await get_user(message.from_user.id)
    if not user:
        return

    await message.answer(
        "🎁 <b>Подписка сейчас БЕСПЛАТНАЯ!</b>\n\n"
        "Мы запустились недавно и дарим всем исполнителям "
        "бесплатный период — откликайтесь на любые заказы без ограничений.\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⚠️ <b>Важно знать:</b>\n"
        "В будущем подписка будет стоить <b>15 BYN/месяц</b>.\n"
        "Мы предупредим вас минимум за <b>7 дней</b> до начала оплаты.\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "✅ <b>Что входит в подписку:</b>\n"
        "• Неограниченные отклики на заказы\n"
        "• AI подбирает заказы и пишет первым\n"
        "• Приоритет в показе откликов\n"
        "• Поиск заказов по геолокации\n\n"
        "💡 Пригласи друга — получи +1 месяц когда подписка станет платной!",
        reply_markup=subscription_kb(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "sub:buy")
async def on_sub_buy(call: CallbackQuery):
    await call.message.answer(
        "💳 Оформление подписки:\n\n"
        "Переведите <b>15 BYN</b> на карту:\n"
        "<code>0000 0000 0000 0000</code>\n\n"
        "В комментарии укажите ваш Telegram ID:\n"
        f"<code>{call.from_user.id}</code>\n\n"
        "После оплаты нажмите «Я оплатил» — администратор активирует подписку в течение нескольких минут.",
        parse_mode="HTML"
    )
    # TODO: integrate real payment (YooKassa/QIWI/Stars)


@router.callback_query(F.data == "sub:pay")
async def on_sub_pay(call: CallbackQuery):
    await on_sub_buy(call)


@router.callback_query(F.data == "sub:referral")
async def on_sub_referral(call: CallbackQuery):
    bot_info = await call.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{call.from_user.id}"
    await call.message.answer(
        "🎁 <b>Реферальная программа</b>\n\n"
        "Поделитесь ссылкой с коллегами-мастерами:\n\n"
        f"<code>{ref_link}</code>\n\n"
        "За каждого зарегистрировавшегося исполнителя вы получаете <b>+1 месяц</b> подписки бесплатно!",
        parse_mode="HTML"
    )


# ─── SETTINGS ────────────────────────────────────────────────

@router.message(F.text == "⚙️ Настройки", StateFilter("*"))
async def show_settings(message: Message):
    from keyboards.kb import InlineKeyboardBuilder, InlineKeyboardButton
    from aiogram.utils.keyboard import InlineKeyboardBuilder as IKB
    builder = IKB()
    builder.row(InlineKeyboardButton(text="➕ Добавить роль заказчика", callback_data="add_role:customer"))
    builder.row(InlineKeyboardButton(text="🔨 Добавить роль исполнителя", callback_data="add_role:executor"))
    await message.answer(
        "⚙️ <b>Настройки</b>",
        reply_markup=builder.as_markup(),
        parse_mode="HTML"
    )


@router.callback_query(F.data.startswith("add_role:"))
async def on_add_role(call: CallbackQuery, state: FSMContext):
    role = call.data.split(":")[1]
    user = await get_user(call.from_user.id)
    if role == "customer":
        await update_user(call.from_user.id, is_customer=1)
        await call.answer("✅ Роль заказчика добавлена!", show_alert=True)
    elif role == "executor":
        if user.get("is_executor"):
            await call.answer("У вас уже есть роль исполнителя.", show_alert=True)
            return
        await update_user(call.from_user.id, is_executor=1)
        await upsert_executor_profile(user["id"])
        await call.answer("✅ Роль исполнителя добавлена!", show_alert=True)

    user = await get_user(call.from_user.id)
    await call.message.answer(
        "Меню обновлено:",
        reply_markup=main_menu_kb(
            is_executor=bool(user.get("is_executor")),
            is_customer=bool(user.get("is_customer")),
        )
    )


# ─── ADMIN ───────────────────────────────────────────────────

@router.message(F.text.startswith("/stats"))
async def admin_stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    stats = await get_stats()
    text = (
        "📊 <b>Статистика MasterBy</b>\n\n"
        f"👥 Всего пользователей: <b>{stats['users']}</b>\n"
        f"📋 Заказчиков: <b>{stats['customers']}</b>\n"
        f"🔨 Исполнителей: <b>{stats['executors']}</b>\n\n"
        f"📦 Всего заказов: <b>{stats['orders']}</b>\n"
        f"🆕 Активных: <b>{stats['active_orders']}</b>\n"
        f"✅ Выполнено: <b>{stats['done_orders']}</b>\n\n"
        f"💳 Активных подписок: <b>{stats['active_subs']}</b>\n"
        f"💰 Выручка: <b>{stats['revenue']} BYN</b>"
    )
    await message.answer(text, parse_mode="HTML")


@router.message(F.text.startswith("/activate "))
async def admin_activate_sub(message: Message):
    """Admin manually activates subscription: /activate USER_TG_ID"""
    if message.from_user.id not in ADMIN_IDS:
        return
    try:
        target_tg_id = int(message.text.split()[1])
        user = await get_user(target_tg_id)
        if not user:
            await message.answer("❌ Пользователь не найден")
            return
        await activate_subscription(user["id"])
        await message.answer(f"✅ Подписка активирована для {user['name']} (#{target_tg_id})")
        await message.bot.send_message(
            target_tg_id,
            "🎉 <b>Ваша подписка активирована!</b>\n\n"
            "Теперь вы можете откликаться на любые заказы. Удачи! 💪",
            parse_mode="HTML"
        )
    except (ValueError, IndexError):
        await message.answer("Использование: /activate USER_TG_ID")

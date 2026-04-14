import logging
log = logging.getLogger(__name__)
"""
Новые фичи MasterBy:
- Верификация мастера ✅
- Поднятие профиля/заказа (boost)
- Аналитика мастера
- Срочные заказы
- Фото до/после
- Реферальная программа
- PRO подписка
- Напоминания
- Антиспам откликов
"""
import json
import os
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton

from database.db import (
    get_user, get_user_by_id, update_user,
    submit_verification, approve_verification, get_pending_verifications,
    create_boost, is_boosted,
    get_executor_analytics, track_event,
    create_referral, get_referral_count,
    activate_pro, is_pro,
    get_urgent_orders, get_executor_profile,
    get_order, update_order,
)
from bot.constants import ProfileStates, OnboardingStates

router = Router()
ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "0").split(",") if x.strip().isdigit()]


# ═══════════════════════════════════════════════════════════
# ВЕРИФИКАЦИЯ МАСТЕРА
# ═══════════════════════════════════════════════════════════

@router.message(F.text == "✅ Верификация", StateFilter("*"))
@router.message(Command("verify"))
async def start_verification(message: Message, state: FSMContext):
    user = await get_user(message.from_user.id)
    if not user or not user.get("is_executor"):
        await message.answer("⚠️ Верификация доступна только исполнителям.")
        return

    if user.get("is_verified"):
        await message.answer(
            "✅ <b>Вы уже верифицированы!</b>\n\n"
            "Значок ✅ отображается в вашем профиле и повышает доверие заказчиков.",
            parse_mode="HTML"
        )
        return

    await message.answer(
        "🛡 <b>Верификация мастера</b>\n\n"
        "Отправьте фото документа, подтверждающего вашу квалификацию:\n\n"
        "• Паспорт или ID-карта\n"
        "• Диплом / сертификат\n"
        "• Удостоверение специалиста\n\n"
        "После проверки вы получите значок <b>✅ Проверен</b> в профиле.\n"
        "Срок проверки: до 24 часов.\n\n"
        "<i>Документ виден только администрации платформы.</i>",
        parse_mode="HTML"
    )
    from bot.constants import OnboardingStates
    await state.set_state(OnboardingStates.entering_description)  # temp state for verify
    await state.update_data(verify_mode=True)


@router.message(OnboardingStates.entering_description, F.photo)
async def on_verify_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    if not data.get("verify_mode"):
        return

    user = await get_user(message.from_user.id)
    photo_id = message.photo[-1].file_id
    await submit_verification(user["id"], photo_id)
    await state.clear()

    # Notify admins
    for admin_id in ADMIN_IDS:
        try:
            kb = InlineKeyboardBuilder()
            kb.row(
                InlineKeyboardButton(text="✅ Одобрить", callback_data=f"verify_ok:{user['id']}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"verify_no:{user['id']}"),
            )
            await message.bot.send_photo(
                admin_id,
                photo=photo_id,
                caption=f"🛡 Заявка на верификацию\n\n"
                        f"👤 {user['name']}\n"
                        f"🆔 tg_id: {message.from_user.id}",
                reply_markup=kb.as_markup()
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")

    await message.answer(
        "📨 <b>Заявка отправлена!</b>\n\n"
        "Мы проверим документ в течение 24 часов и уведомим вас о результате.",
        parse_mode="HTML"
    )


@router.callback_query(F.data.startswith("verify_ok:"))
async def admin_verify_ok(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    user_id = int(call.data.split(":")[1])
    await approve_verification(user_id)
    user = await get_user_by_id(user_id)
    if user:
        await call.bot.send_message(
            user["tg_id"],
            "🎉 <b>Верификация одобрена!</b>\n\n"
            "Значок ✅ теперь отображается в вашем профиле.\n"
            "Заказчики видят что вы проверенный мастер!",
            parse_mode="HTML"
        )
    await call.message.edit_caption(caption=call.message.caption + "\n\n✅ ОДОБРЕНО")


@router.callback_query(F.data.startswith("verify_no:"))
async def admin_verify_no(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    user_id = int(call.data.split(":")[1])
    user = await get_user_by_id(user_id)
    if user:
        await call.bot.send_message(
            user["tg_id"],
            "❌ <b>Верификация отклонена</b>\n\n"
            "Документ не принят. Попробуйте загрузить другой документ (/verify).",
            parse_mode="HTML"
        )
    await call.message.edit_caption(caption=call.message.caption + "\n\n❌ ОТКЛОНЕНО")


# ═══════════════════════════════════════════════════════════
# BOOST — ПОДНЯТИЕ ПРОФИЛЯ И ЗАКАЗА
# ═══════════════════════════════════════════════════════════

@router.message(F.text == "🚀 Продвижение", StateFilter("*"))
@router.message(Command("boost"))
async def show_boost_menu(message: Message):
    user = await get_user(message.from_user.id)
    profile_boosted = await is_boosted(user["id"], "profile") if user else False

    kb = InlineKeyboardBuilder()
    if not profile_boosted:
        kb.row(InlineKeyboardButton(
            text="👤 Поднять профиль — 5 BYN / 48ч",
            callback_data="boost:profile"
        ))
    else:
        kb.row(InlineKeyboardButton(
            text="✅ Профиль уже поднят", callback_data="boost:already"
        ))
    kb.row(InlineKeyboardButton(
        text="📋 Поднять заказ — 3 BYN / 48ч",
        callback_data="boost:pick_order"
    ))

    await message.answer(
        "🚀 <b>Продвижение</b>\n\n"
        "Поднятие профиля — вы первый в списке при поиске "
        "в вашей категории на 48 часов.\n\n"
        "Поднятие заказа — заказ стоит первым в ленте исполнителей на 48 часов.\n\n"
        "<i>Сейчас оплата — перевод администратору. "
        "Напишите @masterby_support после оплаты.</i>",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "boost:profile")
async def boost_profile(call: CallbackQuery):
    user = await get_user(call.from_user.id)
    await call.message.answer(
        "💳 Для поднятия профиля переведите <b>5 BYN</b>\n\n"
        f"Ваш ID для комментария: <code>{call.from_user.id}</code>\n\n"
        "После оплаты напишите @masterby_support — активируем в течение часа.",
        parse_mode="HTML"
    )
    # Admin notification
    for admin_id in ADMIN_IDS:
        try:
            kb = InlineKeyboardBuilder()
            kb.row(InlineKeyboardButton(
                text="✅ Активировать буст профиля",
                callback_data=f"do_boost:profile:{user['id']}"
            ))
            await call.bot.send_message(
                admin_id,
                f"🚀 Запрос буста профиля\n👤 {user['name']} | tg: {call.from_user.id}",
                reply_markup=kb.as_markup()
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")


@router.callback_query(F.data.startswith("do_boost:"))
async def admin_activate_boost(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, boost_type, user_id = call.data.split(":")
    user_id = int(user_id)
    user = await get_user_by_id(user_id)
    await create_boost(user_id=user_id, boost_type=boost_type, hours=48)
    if user:
        await call.bot.send_message(
            user["tg_id"],
            f"🚀 <b>Буст активирован на 48 часов!</b>\n\n"
            f"Ваш профиль теперь стоит первым в выдаче по вашей категории.",
            parse_mode="HTML"
        )
    await call.message.edit_text(call.message.text + f"\n\n✅ Буст активирован для user_id={user_id}")


# ═══════════════════════════════════════════════════════════
# АНАЛИТИКА МАСТЕРА
# ═══════════════════════════════════════════════════════════

@router.message(F.text == "📊 Аналитика", StateFilter("*"))
@router.message(Command("analytics"))
async def show_analytics(message: Message):
    user = await get_user(message.from_user.id)
    if not user or not user.get("is_executor"):
        await message.answer("⚠️ Аналитика доступна только исполнителям.")
        return

    stats = await get_executor_analytics(user["id"])
    ref_count = await get_referral_count(user["id"])
    user_is_pro = await is_pro(user["id"])

    pro_badge = "⭐ PRO" if user_is_pro else ""
    verified = "✅ Верифицирован" if user.get("is_verified") else "❌ Не верифицирован"

    # Rating trend hint
    rating = round(user.get("rating") or 0, 1)
    if rating >= 4.8:
        rating_hint = "🔥 Отличный рейтинг — вы в топе!"
    elif rating >= 4.0:
        rating_hint = "👍 Хороший рейтинг. Ещё несколько отзывов — и в топ!"
    elif rating > 0:
        rating_hint = "⚠️ Рейтинг можно улучшить. Попросите клиентов оставить отзыв."
    else:
        rating_hint = "💡 Выполните первый заказ чтобы получить рейтинг."

    # Conversion hint
    conv = stats["conversion"]
    if conv >= 30:
        conv_hint = "🔥 Высокая конверсия — отклики работают отлично!"
    elif conv >= 10:
        conv_hint = "💡 Улучшите текст отклика — опишите опыт конкретнее."
    else:
        conv_hint = "⚠️ Низкая конверсия. Добавьте портфолио и пройдите верификацию."

    text = (
        f"📊 <b>Ваша аналитика</b> {pro_badge}\n\n"
        f"👤 {user['name']}  |  {verified}\n"
        f"⭐ Рейтинг: <b>{rating}/5</b>  ({user.get('reviews_cnt', 0)} отзывов)\n"
        f"{rating_hint}\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👁 Просмотров профиля: <b>{stats['profile_views']}</b>\n"
        f"📨 Всего откликов: <b>{stats['total_responses']}</b>\n"
        f"✅ Выполнено заказов: <b>{stats['done_orders']}</b>\n"
        f"🎯 Конверсия: <b>{conv}%</b>\n"
        f"{conv_hint}\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Приглашено мастеров: <b>{ref_count}</b>\n\n"
    )

    if not user_is_pro:
        text += (
            "💡 <b>PRO подписка (35 BYN/мес):</b>\n"
            "• Топ в выдаче по категории\n"
            "• Расширенная аналитика\n"
            "• Приоритет AI-уведомлений\n"
        )

    kb = InlineKeyboardBuilder()
    if not user_is_pro:
        kb.row(InlineKeyboardButton(text="⭐ Получить PRO", callback_data="pro:buy"))
    kb.row(InlineKeyboardButton(text="🚀 Продвинуть профиль", callback_data="boost:profile"))

    await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")


# ═══════════════════════════════════════════════════════════
# PRO ПОДПИСКА
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "pro:buy")
async def buy_pro(call: CallbackQuery):
    user = await get_user(call.from_user.id)
    await call.message.answer(
        "⭐ <b>PRO подписка — 35 BYN/месяц</b>\n\n"
        "Что входит:\n"
        "• Первое место в выдаче по вашей категории\n"
        "• Приоритет в AI-уведомлениях о заказах\n"
        "• Расширенная аналитика профиля\n"
        "• Значок PRO в профиле\n"
        "• Безлимитные отклики навсегда\n\n"
        f"Переведите <b>35 BYN</b>, укажите в комментарии: <code>PRO {call.from_user.id}</code>\n\n"
        "После оплаты напишите @masterby_support — активируем в течение часа.",
        parse_mode="HTML"
    )
    for admin_id in ADMIN_IDS:
        try:
            kb = InlineKeyboardBuilder()
            kb.row(InlineKeyboardButton(
                text="⭐ Активировать PRO",
                callback_data=f"admin_pro:{user['id']}"
            ))
            await call.bot.send_message(
                admin_id,
                f"⭐ Запрос PRO\n👤 {user['name']} | tg: {call.from_user.id}",
                reply_markup=kb.as_markup()
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")


@router.callback_query(F.data.startswith("admin_pro:"))
async def admin_activate_pro(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    user_id = int(call.data.split(":")[1])
    await activate_pro(user_id)
    user = await get_user_by_id(user_id)
    if user:
        await call.bot.send_message(
            user["tg_id"],
            "⭐ <b>PRO подписка активирована на 30 дней!</b>\n\n"
            "Вы теперь в топе выдачи. Удачи в работе! 🚀",
            parse_mode="HTML"
        )
    await call.message.edit_text(call.message.text + f"\n\n✅ PRO активирован")


# ═══════════════════════════════════════════════════════════
# СРОЧНЫЕ ЗАКАЗЫ
# ═══════════════════════════════════════════════════════════

@router.message(F.text == "⚡ Срочные заказы", StateFilter("*"))
@router.message(Command("urgent"))
async def show_urgent_orders(message: Message):
    user = await get_user(message.from_user.id)
    if not user or not user.get("is_executor"):
        await message.answer("⚠️ Доступно только исполнителям.")
        return

    profile = await get_executor_profile(user["id"])
    if not profile:
        return

    categories = json.loads(profile.get("categories") or "[]")
    city = user.get("city", "")
    orders = await get_urgent_orders(user["id"], city, categories)

    if not orders:
        await message.answer(
            "⚡ <b>Срочных заказов нет</b>\n\n"
            "Как только появится срочный заказ по вашей категории — "
            "вы получите уведомление немедленно! 🔔",
            parse_mode="HTML"
        )
        return

    await message.answer(
        f"⚡ <b>Срочные заказы в {city} ({len(orders)} шт.)</b>\n\n"
        "Заказчики готовы платить больше за быстрое выполнение!",
        parse_mode="HTML"
    )

    from keyboards.kb import order_card_kb
    from database.db import has_active_subscription
    has_sub = await has_active_subscription(user["id"])

    for order in orders:
        price = "Договорная" if order.get("is_negotiable") else \
            f"{order['price_from']}–{order['price_to']} BYN"
        text = (
            f"⚡ <b>СРОЧНО — {order['category']}</b>\n"
            f"📝 {order['description'][:120]}\n"
            f"💰 {price}  •  📍 {order.get('district') or order['city']}"
        )
        await message.answer(
            text,
            reply_markup=order_card_kb(order["id"], has_sub),
            parse_mode="HTML"
        )


# ═══════════════════════════════════════════════════════════
# ФОТО ДО/ПОСЛЕ — при закрытии заказа
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("photo_after:"))
async def request_photo_after(call: CallbackQuery, state: FSMContext):
    order_id = int(call.data.split(":")[1])
    await state.update_data(photo_after_order=order_id, photos_after=[])
    await call.message.answer(
        "📸 <b>Отправьте фото результата работы</b>\n\n"
        "Это повысит ваш рейтинг и пополнит портфолио!\n"
        "Можно до 5 фото. Когда готово — нажмите «Готово».",
        reply_markup=_photo_after_kb(),
        parse_mode="HTML"
    )
    from bot.constants import ProfileStates, OnboardingStates
    await state.set_state(ProfileStates.uploading_portfolio)
    await state.update_data(photo_after_mode=True)


def _photo_after_kb():
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="✅ Готово", callback_data="photo_after:done"))
    kb.row(InlineKeyboardButton(text="⏭ Пропустить", callback_data="photo_after:skip"))
    return kb.as_markup()


@router.callback_query(F.data == "photo_after:done")
@router.callback_query(F.data == "photo_after:skip")
async def finish_photo_after(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    order_id = data.get("photo_after_order")
    photos = data.get("photos_after", [])
    await state.clear()

    if order_id and photos:
        import json as _json
        await update_order(order_id, photo_after=_json.dumps(photos))
        # Also add to portfolio
        user = await get_user(call.from_user.id)
        from database.db import get_executor_profile, upsert_executor_profile
        profile = await get_executor_profile(user["id"])
        portfolio = json.loads(profile.get("portfolio") or "[]") if profile else []
        portfolio.extend(photos[:3])  # add max 3 to portfolio
        await upsert_executor_profile(user["id"], portfolio=json.dumps(portfolio[:10]))
        await call.message.answer(
            "✅ Фото добавлено в портфолио!\n"
            "Заказчик увидит результат вашей работы."
        )
    elif call.data == "photo_after:skip":
        await call.message.answer("Хорошо, пропустили. Фото всегда можно добавить позже.")


# ═══════════════════════════════════════════════════════════
# РЕФЕРАЛЬНАЯ ПРОГРАММА
# ═══════════════════════════════════════════════════════════

@router.message(F.text == "👥 Пригласить", StateFilter("*"))
@router.message(Command("referral"))
async def show_referral(message: Message):
    user = await get_user(message.from_user.id)
    if not user:
        return

    ref_count = await get_referral_count(user["id"])
    bot_info = await message.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{message.from_user.id}"

    # Bonus calculation
    bonus_months = ref_count  # 1 month per referral

    await message.answer(
        f"👥 <b>Реферальная программа</b>\n\n"
        f"Приведи друга-мастера — получи <b>+1 месяц</b> подписки бесплатно!\n\n"
        f"Ваша ссылка:\n"
        f"<code>{ref_link}</code>\n\n"
        f"📊 Приглашено мастеров: <b>{ref_count}</b>\n"
        f"🎁 Заработано месяцев: <b>{bonus_months}</b>\n\n"
        f"💡 Поделитесь ссылкой в чатах мастеров, "
        f"группах по ремонту, красоте, доставке — "
        f"это ваша аудитория!",
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════
# ОБРАБОТКА РЕФЕРАЛА при /start ref_XXX
# ═══════════════════════════════════════════════════════════

async def process_referral(bot, new_user_id: int, referrer_tg_id: int):
    """Вызывается из onboarding при /start ref_XXX."""
    from database.db import get_user as gu
    referrer = await gu(referrer_tg_id)
    new_user = await gu(new_user_id)
    if not referrer or not new_user:
        return
    if referrer["id"] == new_user["id"]:
        return
    created = await create_referral(referrer["id"], new_user["id"])
    if created:
        count = await get_referral_count(referrer["id"])
        try:
            await bot.send_message(
                referrer_tg_id,
                f"🎉 По вашей ссылке зарегистрировался новый мастер!\n\n"
                f"Всего приглашено: <b>{count}</b>\n"
                f"Бонус: +{count} месяц(а) подписки когда она станет платной.",
                parse_mode="HTML"
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")


# ═══════════════════════════════════════════════════════════
# АНТИСПАМ ОТКЛИКОВ — проверка при отклике
# ═══════════════════════════════════════════════════════════

SPAM_PHRASES = [
    "сделаю", "помогу", "готов", "звоните", "пишите", "обращайтесь",
    "качественно", "недорого", "быстро", "профессионально"
]

def is_spam_response(text: str) -> bool:
    """Шаблонный отклик — слишком короткий или из стоп-слов."""
    text = text.lower().strip()
    if len(text) < 30:
        return True
    spam_count = sum(1 for p in SPAM_PHRASES if p in text)
    # If >4 spam words and text is short — likely template
    if spam_count >= 4 and len(text) < 80:
        return True
    return False


# ═══════════════════════════════════════════════════════════
# ТРЕКИНГ ПРОСМОТРА ПРОФИЛЯ
# ═══════════════════════════════════════════════════════════

async def track_profile_view(viewer_id: int, executor_db_id: int):
    """Вызывается при просмотре профиля исполнителя."""
    await track_event(executor_db_id, "profile_view", {"viewer": viewer_id})


# ═══════════════════════════════════════════════════════════
# НАПОМИНАНИЯ — вызываются из scheduler
# ═══════════════════════════════════════════════════════════

async def send_stale_order_reminders(bot):
    """Напоминание заказчику если нет откликов 2 часа."""
    from database.db import get_stale_orders
    stale = await get_stale_orders(hours=2)
    for order in stale:
        try:
            kb = InlineKeyboardBuilder()
            kb.row(InlineKeyboardButton(
                text="🔝 Поднять заказ", callback_data=f"boost_order:{order['id']}"
            ))
            kb.row(InlineKeyboardButton(
                text="✏️ Снизить цену", callback_data=f"edit_price:{order['id']}"
            ))
            await bot.send_message(
                order["customer_tg_id"],
                f"📭 <b>По заказу «{order['category']}» ещё нет откликов</b>\n\n"
                f"Попробуйте:\n"
                f"• Снизить цену\n"
                f"• Поднять заказ вверх ленты (3 BYN)\n"
                f"• Добавить фото к описанию\n\n"
                f"<i>Или подождите — мастера появляются в разное время.</i>",
                reply_markup=kb.as_markup(),
                parse_mode="HTML"
            )
            await update_order(order["id"], reminded=1)
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")


@router.callback_query(F.data.startswith("boost_order:"))
async def boost_order_from_reminder(call: CallbackQuery):
    order_id = int(call.data.split(":")[1])
    order = await get_order(order_id)
    user = await get_user(call.from_user.id)
    await call.message.answer(
        f"🔝 Поднятие заказа <b>#{order_id}</b> — <b>3 BYN</b>\n\n"
        f"Заказ будет первым в ленте 48 часов.\n\n"
        f"Переведите 3 BYN, укажите: <code>BOOST {call.from_user.id}</code>\n"
        f"После оплаты напишите @masterby_support.",
        parse_mode="HTML"
    )
    for admin_id in ADMIN_IDS:
        try:
            kb = InlineKeyboardBuilder()
            kb.row(InlineKeyboardButton(
                text="✅ Поднять заказ",
                callback_data=f"do_boost_order:{order_id}:{user['id']}"
            ))
            await call.bot.send_message(
                admin_id,
                f"🔝 Буст заказа #{order_id}\n👤 {user['name']}",
                reply_markup=kb.as_markup()
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")


@router.callback_query(F.data.startswith("do_boost_order:"))
async def admin_boost_order(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, order_id, user_id = call.data.split(":")
    order_id, user_id = int(order_id), int(user_id)
    await create_boost(order_id=order_id, boost_type="order", hours=48, amount=3)
    user = await get_user_by_id(user_id)
    if user:
        await call.bot.send_message(
            user["tg_id"],
            f"🔝 <b>Заказ #{order_id} поднят на 48 часов!</b>\n\n"
            f"Он стоит первым в ленте исполнителей.",
            parse_mode="HTML"
        )
    await call.message.edit_text(call.message.text + "\n\n✅ Активировано")


# ═══════════════════════════════════════════════════════════
# ADMIN — СПИСОК ВЕРИФИКАЦИЙ
# ═══════════════════════════════════════════════════════════

@router.message(Command("verifications"))
async def admin_verifications(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    pending = await get_pending_verifications()
    if not pending:
        await message.answer("✅ Нет ожидающих верификаций.")
        return
    await message.answer(f"🛡 Ожидают верификации: {len(pending)}")
    for v in pending:
        kb = InlineKeyboardBuilder()
        kb.row(
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"verify_ok:{v['user_id']}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"verify_no:{v['user_id']}"),
        )
        await message.bot.send_photo(
            message.chat.id,
            photo=v["doc_photo"],
            caption=f"👤 {v['name']} | tg: {v['tg_id']}",
            reply_markup=kb.as_markup()
        )

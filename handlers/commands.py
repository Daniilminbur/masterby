from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.fsm.context import FSMContext

from database.db import get_user
from keyboards.kb import main_menu_kb

router = Router()


# ── /start уже в onboarding.py, здесь дополнительные команды ──

@router.message(Command("neworder"))
async def cmd_neworder(message: Message, state: FSMContext):
    """Быстрый старт создания заказа."""
    from handlers.orders import start_create_order
    await start_create_order(message, state)


@router.message(Command("myorders"))
async def cmd_myorders(message: Message):
    """Мои заказы (для заказчика)."""
    from handlers.orders import show_my_orders
    await show_my_orders(message)


@router.message(Command("feed"))
async def cmd_feed(message: Message):
    """Лента заказов (для исполнителя)."""
    from handlers.executor import show_order_feed
    await show_order_feed(message)


@router.message(Command("responses"))
async def cmd_responses(message: Message):
    """Мои отклики (для исполнителя)."""
    from handlers.executor import show_my_responses
    await show_my_responses(message)


@router.message(Command("profile"))
async def cmd_profile(message: Message, state: FSMContext):
    """Мой профиль."""
    from handlers.profile import show_profile
    await show_profile(message, state)


@router.message(Command("favorites"))
async def cmd_favorites(message: Message):
    """Избранные мастера."""
    from handlers.executor import show_favorites
    await show_favorites(message)


@router.message(Command("sub"))
async def cmd_sub(message: Message, state: FSMContext):
    """Подписка."""
    await state.clear()
    from handlers.profile import show_subscription
    await show_subscription(message)


@router.message(Command("help"))
async def cmd_help(message: Message):
    """Помощь — краткий гид по боту."""
    user = await get_user(message.from_user.id)
    is_ex = bool(user and user.get("is_executor"))
    is_cu = bool(user and user.get("is_customer"))

    text = (
        "❓ <b>Помощь по MasterBy</b>\n\n"
        "<b>Основные команды:</b>\n"
        "/start — главное меню\n"
        "/profile — мой профиль и рейтинг\n"
        "/sub — подписка исполнителя\n"
        "/help — эта справка\n\n"
    )

    if is_cu:
        text += (
            "<b>Для заказчиков:</b>\n"
            "/neworder — создать новый заказ\n"
            "/myorders — все мои заказы\n"
            "/favorites — избранные мастера\n\n"
        )

    if is_ex:
        text += (
            "<b>Для исполнителей:</b>\n"
            "/feed — лента актуальных заказов\n"
            "/responses — мои отклики\n\n"
        )

    text += (
        "<b>Как это работает:</b>\n"
        "1. Заказчик публикует заказ\n"
        "2. Исполнители откликаются\n"
        "3. Заказчик выбирает мастера\n"
        "4. После работы — взаимные отзывы\n\n"
        "💡 Исполнителям нужна подписка <b>15 BYN/мес</b> для откликов.\n\n"
        "По вопросам: @masterby_support"
    )

    await message.answer(text, reply_markup=main_menu_kb(is_ex, is_cu))


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    """Сброс любого активного состояния."""
    current = await state.get_state()
    await state.clear()
    if current:
        await message.answer(
            "✅ Действие отменено. Вы в главном меню.",
        )
    else:
        await message.answer("Вы уже в главном меню.")

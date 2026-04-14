import logging
log = logging.getLogger(__name__)
"""
AI-matching service: when a new order appears,
find the best executors and notify them with a personalized message.
"""
from aiogram import Bot
from database.db import get_matching_executors


async def notify_executors(bot: Bot, order: dict):
    """Send smart notifications to matching executors."""
    if not order:
        return

    matched = await get_matching_executors(order)

    for executor in matched[:20]:  # max 20 notifications per order
        try:
            msg = build_notification(order, executor)
            from aiogram.utils.keyboard import InlineKeyboardBuilder
            from aiogram.types import InlineKeyboardButton
            builder = InlineKeyboardBuilder()
            builder.row(
                InlineKeyboardButton(
                    text="⚡ Откликнуться",
                    callback_data=f"respond:{order['id']}"
                ),
            )
            await bot.send_message(
                executor["tg_id"],
                msg,
                reply_markup=builder.as_markup(),
                parse_mode="HTML"
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")  # user may have blocked the bot


def build_notification(order: dict, executor: dict) -> str:
    price_text = ""
    if order.get("is_negotiable"):
        price_text = "💰 Цена договорная"
    elif order.get("price_from"):
        pf = order["price_from"]
        pt = order.get("price_to", pf)
        price_text = f"💰 {pf}–{pt} BYN" if pf != pt else f"💰 {pf} BYN"

    location = order.get("district") or order.get("city", "")

    # Personalized hint based on executor's history
    hint = ""
    avg = executor.get("avg_price", 0)
    if avg and order.get("price_from", 0):
        if order["price_from"] <= avg <= (order.get("price_to") or 999999):
            hint = f"\n💡 <i>Ваша средняя цена за похожие работы: {avg} BYN — отлично подходит!</i>"

    return (
        f"🤖 <b>MasterBy — подходящий заказ!</b>\n\n"
        f"🗂 <b>{order['category']}</b>\n"
        f"📝 {order['description'][:150]}{'…' if len(order.get('description','')) > 150 else ''}\n"
        f"{price_text}\n"
        f"📍 {location}"
        f"{hint}\n\n"
        f"👆 Откликнитесь первым — заказ только что появился!"
    )

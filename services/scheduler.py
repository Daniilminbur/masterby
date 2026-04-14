"""
Фоновые задачи:
- Напоминания о зависших заказах (каждые 30 мин)
- Уведомление об окончании подписки (раз в день)
"""
import asyncio
import logging
from aiogram import Bot

log = logging.getLogger(__name__)


async def scheduler(bot: Bot):
    log.info("🕐 Планировщик запущен")
    tick = 0
    while True:
        try:
            await asyncio.sleep(60 * 30)
            tick += 1

            from handlers.features import send_stale_order_reminders
            await send_stale_order_reminders(bot)
            log.info("✅ Напоминания о заказах отправлены")

            if tick % 48 == 0:
                await notify_expiring_subscriptions(bot)
                log.info("✅ Уведомления о подписках отправлены")

        except asyncio.CancelledError:
            log.info("🛑 Планировщик остановлен")
            break
        except Exception as e:
            log.error(f"❌ Ошибка планировщика: {e}")


async def notify_expiring_subscriptions(bot: Bot):
    """Уведомляет исполнителей за 3 дня до конца подписки — PostgreSQL."""
    from database.db import get_pool
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT tg_id, name, sub_until FROM users
            WHERE is_executor = 1
              AND sub_until IS NOT NULL
              AND sub_until::date = (CURRENT_DATE + INTERVAL '3 days')::date
        """)
        users = [dict(r) for r in rows]

    for user in users:
        try:
            from aiogram.utils.keyboard import InlineKeyboardBuilder
            from aiogram.types import InlineKeyboardButton
            kb = InlineKeyboardBuilder()
            kb.row(InlineKeyboardButton(text="💳 Продлить подписку", callback_data="sub:pay"))
            await bot.send_message(
                user["tg_id"],
                f"⏰ <b>Подписка истекает через 3 дня!</b>\n\n"
                f"Продлите подписку чтобы продолжать откликаться на заказы.\n"
                f"<b>15 BYN/месяц</b> — неограниченные отклики + AI-подбор.",
                reply_markup=kb.as_markup(),
                parse_mode="HTML"
            )
        except Exception as _e:
            log.warning(f"Не удалось отправить уведомление {user['tg_id']}: {_e}")

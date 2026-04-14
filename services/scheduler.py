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
    """Главный планировщик фоновых задач."""
    log.info("🕐 Планировщик запущен")
    tick = 0
    while True:
        try:
            await asyncio.sleep(60 * 30)  # каждые 30 минут
            tick += 1

            # Напоминания о зависших заказах
            from handlers.features import send_stale_order_reminders
            await send_stale_order_reminders(bot)
            log.info("✅ Напоминания о заказах отправлены")

            # Раз в день (48 тиков по 30 мин = 24 часа)
            if tick % 48 == 0:
                await notify_expiring_subscriptions(bot)
                log.info("✅ Уведомления о подписках отправлены")

        except asyncio.CancelledError:
            log.info("🛑 Планировщик остановлен")
            break
        except Exception as e:
            log.error(f"❌ Ошибка планировщика: {e}")


async def notify_expiring_subscriptions(bot: Bot):
    """Уведомляет исполнителей за 3 дня до конца подписки."""
    import aiosqlite
    import os
    DB_PATH = os.getenv("DB_PATH", "masterby.db")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT tg_id, name, sub_until FROM users
            WHERE is_executor = 1
              AND sub_until IS NOT NULL
              AND date(sub_until) = date('now', '+3 days')
        """) as cur:
            rows = [dict(r) for r in await cur.fetchall()]

    for user in rows:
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
            log.warning(f"Suppressed error: {_e}")

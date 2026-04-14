import asyncio
import logging
import os
from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeDefault

from database.db import init_db
from handlers import onboarding, orders, executor, profile, commands, features, admin

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
log = logging.getLogger(__name__)


async def set_commands(bot: Bot):
    from aiogram.types import BotCommandScopeChat

    # Команды для всех пользователей (без /admin)
    user_commands = [
        BotCommand(command="start",       description="🏠 Главное меню"),
        BotCommand(command="neworder",    description="📋 Создать заказ"),
        BotCommand(command="myorders",    description="📂 Мои заказы"),
        BotCommand(command="feed",        description="🔍 Лента заказов"),
        BotCommand(command="urgent",      description="⚡ Срочные заказы"),
        BotCommand(command="responses",   description="📨 Мои отклики"),
        BotCommand(command="profile",     description="👤 Профиль"),
        BotCommand(command="analytics",   description="📊 Аналитика"),
        BotCommand(command="verify",      description="✅ Верификация"),
        BotCommand(command="boost",       description="🚀 Продвижение"),
        BotCommand(command="referral",    description="👥 Пригласить друга"),
        BotCommand(command="favorites",   description="❤️ Избранное"),
        BotCommand(command="sub",         description="💳 Подписка"),
        BotCommand(command="help",        description="❓ Помощь"),
        BotCommand(command="cancel",      description="❌ Отменить текущее действие"),
    ]

    # Команды только для тебя (с /admin и всеми служебными)
    admin_commands = user_commands + [
        BotCommand(command="admin",         description="🛠 Админ-панель"),
        BotCommand(command="find",          description="🔍 Найти пользователя"),
        BotCommand(command="ban",           description="🚫 Заблокировать"),
        BotCommand(command="unban",         description="✅ Разблокировать"),
        BotCommand(command="sub",           description="💳 Выдать подписку"),
        BotCommand(command="pro",           description="⭐ Выдать PRO"),
        BotCommand(command="verifications", description="🛡 Заявки верификаций"),
        BotCommand(command="stats",         description="📊 Статистика"),
        BotCommand(command="income",        description="💰 Финансы"),
    ]

    # Устанавливаем дефолтное меню для всех
    await bot.set_my_commands(user_commands, scope=BotCommandScopeDefault())

    # Персональное меню только для тебя
    try:
        await bot.set_my_commands(
            admin_commands,
            scope=BotCommandScopeChat(chat_id=int(os.getenv('ADMIN_IDS','0').split(',')[0]))
        )
    except Exception as e:
        log.warning(f"Не удалось установить команды для админа: {e}")

    log.info("✅ Меню команд установлено")


async def main():
    token = os.getenv("BOT_TOKEN")
    if not token or token == "your_token_here":
        raise ValueError("❌ Укажите BOT_TOKEN в файле .env")

    await init_db()
    log.info("✅ База данных инициализирована")

    bot = Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = Dispatcher(storage=MemoryStorage())

    # Ban middleware — runs before every handler
    from middlewares.ban_check import BanCheckMiddleware
    dp.message.middleware(BanCheckMiddleware())
    dp.callback_query.middleware(BanCheckMiddleware())

    dp.include_router(onboarding.router)
    dp.include_router(features.router)
    dp.include_router(orders.router)
    dp.include_router(executor.router)
    dp.include_router(profile.router)
    dp.include_router(admin.router)
    dp.include_router(commands.router)

    await set_commands(bot)

    from services.scheduler import scheduler
    scheduler_task = asyncio.create_task(scheduler(bot))

    log.info("🚀 MasterBy запускается...")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler_task.cancel()
        await bot.session.close()
        from database.db import close_pool
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery
from database.db import is_banned
import logging

log = logging.getLogger(__name__)

class BanCheckMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = None
        if isinstance(event, Message):
            user = event.from_user
        elif isinstance(event, CallbackQuery):
            user = event.from_user

        if user:
            try:
                if await is_banned(user.id):
                    if isinstance(event, Message):
                        await event.answer("🚫 Ваш аккаунт заблокирован. По вопросам: @masterby_support")
                    elif isinstance(event, CallbackQuery):
                        await event.answer("🚫 Аккаунт заблокирован.", show_alert=True)
                    return
            except Exception as e:
                log.error(f"BanCheck error: {e}")

        return await handler(event, data)

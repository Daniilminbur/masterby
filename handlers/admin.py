"""
Умная админ-панель MasterBy
Все команды работают только для ADMIN_IDS из .env

Команды:
/admin          — главное меню панели
/stats          — статистика платформы
/users          — список пользователей
/orders         — список заказов
/find TG_ID     — найти пользователя
/ban TG_ID      — заблокировать пользователя
/unban TG_ID    — разблокировать
/sub TG_ID      — выдать подписку
/pro TG_ID      — выдать PRO
/verify TG_ID   — верифицировать вручную
/broadcast      — рассылка всем пользователям
/verifications  — заявки на верификацию
/income         — финансовый отчёт
"""

import os
import logging
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton

from database.db import (
    get_user, get_user_by_id, update_user,
    activate_subscription, activate_pro, approve_verification,
    get_stats, get_pending_verifications,
    ban_user, unban_user,
)

log = logging.getLogger(__name__)
router = Router()

ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "0").split(",") if x.strip().isdigit()]


def admin_only(func):
    """Декоратор — только для админов."""
    async def wrapper(message: Message, *args, **kwargs):
        if message.from_user.id not in ADMIN_IDS:
            return
        return await func(message, *args, **kwargs)
    wrapper.__name__ = func.__name__
    return wrapper


class BroadcastState(StatesGroup):
    waiting_text = State()
    confirm = State()


# ═══════════════════════════════════════════════════════════
# ГЛАВНОЕ МЕНЮ АДМИНА
# ═══════════════════════════════════════════════════════════

@router.message(Command("admin"))
async def admin_menu(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    stats = await get_stats()
    pending_v = await get_pending_verifications()

    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="📊 Статистика", callback_data="adm:stats"),
        InlineKeyboardButton(text="💰 Финансы", callback_data="adm:income"),
    )
    kb.row(
        InlineKeyboardButton(text="👥 Пользователи", callback_data="adm:users"),
        InlineKeyboardButton(text="📋 Заказы", callback_data="adm:orders"),
    )
    kb.row(
        InlineKeyboardButton(
            text=f"🛡 Верификации ({len(pending_v)})",
            callback_data="adm:verifications"
        ),
        InlineKeyboardButton(text="📣 Рассылка", callback_data="adm:broadcast"),
    )
    kb.row(
        InlineKeyboardButton(text="🔍 Найти юзера", callback_data="adm:find"),
        InlineKeyboardButton(text="❓ Команды", callback_data="adm:help"),
    )

    active_today = stats.get("active_orders", 0)
    alert = "🔴" if len(pending_v) > 0 else "🟢"

    await message.answer(
        f"🛠 <b>Админ-панель MasterBy</b>\n\n"
        f"{alert} Система работает\n\n"
        f"👥 Пользователей: <b>{stats['users']}</b>\n"
        f"📋 Активных заказов: <b>{active_today}</b>\n"
        f"💳 Активных подписок: <b>{stats['active_subs']}</b>\n"
        f"🛡 Верификаций на проверке: <b>{len(pending_v)}</b>\n"
        f"💰 Выручка: <b>{stats['revenue']} BYN</b>",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════
# СТАТИСТИКА
# ═══════════════════════════════════════════════════════════

@router.message(Command("stats"))
@router.callback_query(F.data == "adm:stats")
async def admin_stats(event):
    message = event if isinstance(event, Message) else event.message
    if (isinstance(event, Message) and event.from_user.id not in ADMIN_IDS) or \
       (isinstance(event, CallbackQuery) and event.from_user.id not in ADMIN_IDS):
        return

    stats = await get_stats()

    # Conversion rate
    conv = round(stats['done_orders'] / max(stats['orders'], 1) * 100, 1)

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:menu"))

    text = (
        f"📊 <b>Статистика платформы</b>\n\n"
        f"━━━ Пользователи ━━━\n"
        f"👥 Всего: <b>{stats['users']}</b>\n"
        f"📋 Заказчиков: <b>{stats['customers']}</b>\n"
        f"🔨 Исполнителей: <b>{stats['executors']}</b>\n\n"
        f"━━━ Заказы ━━━\n"
        f"📦 Всего: <b>{stats['orders']}</b>\n"
        f"🆕 Активных: <b>{stats['active_orders']}</b>\n"
        f"✅ Выполнено: <b>{stats['done_orders']}</b>\n"
        f"🎯 Конверсия: <b>{conv}%</b>\n\n"
        f"━━━ Монетизация ━━━\n"
        f"💳 Активных подписок: <b>{stats['active_subs']}</b>\n"
        f"💰 Общая выручка: <b>{stats['revenue']} BYN</b>\n"
        f"📈 MRR: <b>{stats['active_subs'] * 15} BYN</b>"
    )
    if isinstance(event, CallbackQuery):
        await message.edit_text(text, reply_markup=kb.as_markup(), parse_mode="HTML")
    else:
        await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")


# ═══════════════════════════════════════════════════════════
# ФИНАНСЫ
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm:income")
async def admin_income(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return

    import aiosqlite, os as _os
    DB_PATH = _os.getenv("DB_PATH", "masterby.db")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row

        # Revenue by month
        async with db.execute("""
            SELECT strftime('%Y-%m', created_at) as month,
                   COUNT(*) as count, SUM(amount) as revenue
            FROM subscriptions
            GROUP BY month ORDER BY month DESC LIMIT 6
        """) as cur:
            monthly = [dict(r) for r in await cur.fetchall()]

        # Boost revenue
        async with db.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount),0) FROM boosts WHERE amount > 0"
        ) as cur:
            row = await cur.fetchone()
            boost_count, boost_rev = row[0], row[1]

        # PRO count
        async with db.execute(
            "SELECT COUNT(*) FROM users WHERE is_pro=1 AND pro_until > datetime('now')"
        ) as cur:
            pro_count = (await cur.fetchone())[0]

    monthly_text = ""
    for m in monthly:
        monthly_text += f"  {m['month']}: {m['count']} подписок — <b>{m['revenue']} BYN</b>\n"

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:menu"))

    await call.message.edit_text(
        f"💰 <b>Финансовый отчёт</b>\n\n"
        f"━━━ Подписки по месяцам ━━━\n"
        f"{monthly_text or '  Нет данных'}\n"
        f"━━━ Дополнительно ━━━\n"
        f"⭐ Активных PRO: <b>{pro_count}</b>  (+{pro_count * 35} BYN/мес)\n"
        f"🚀 Бустов продано: <b>{boost_count}</b>  ({boost_rev} BYN)\n\n"
        f"━━━ Прогноз ━━━\n"
        f"📈 При 100 подписчиках: <b>1 500 BYN/мес</b>\n"
        f"📈 При 500 подписчиках: <b>7 500 BYN/мес</b>",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════
# ПОЛЬЗОВАТЕЛИ
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm:users")
async def admin_users(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return

    import aiosqlite, os as _os
    DB_PATH = _os.getenv("DB_PATH", "masterby.db")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT u.*, ep.total_orders
            FROM users u
            LEFT JOIN executor_profiles ep ON ep.user_id = u.id
            ORDER BY u.created_at DESC LIMIT 15
        """) as cur:
            users = [dict(r) for r in await cur.fetchall()]

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:menu"))

    text = f"👥 <b>Последние пользователи ({len(users)})</b>\n\n"
    for u in users:
        roles = []
        if u.get("is_customer"): roles.append("З")
        if u.get("is_executor"): roles.append("И")
        verified = "✅" if u.get("is_verified") else ""
        pro = "⭐" if u.get("is_pro") else ""
        sub = "💳" if u.get("sub_until") else ""
        text += (
            f"{'|'.join(roles)} {verified}{pro}{sub} "
            f"<b>{u.get('name') or 'Нет имени'}</b> "
            f"<code>{u['tg_id']}</code>\n"
            f"   📍{u.get('city','')}  ⭐{round(u.get('rating') or 0,1)}\n"
        )

    await call.message.edit_text(
        text,
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════
# ЗАКАЗЫ
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm:orders")
async def admin_orders(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return

    import aiosqlite, os as _os
    DB_PATH = _os.getenv("DB_PATH", "masterby.db")

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("""
            SELECT o.*, u.name as cname
            FROM orders o JOIN users u ON u.id = o.customer_id
            ORDER BY o.created_at DESC LIMIT 10
        """) as cur:
            orders = [dict(r) for r in await cur.fetchall()]

    STATUS = {"new": "🆕", "active": "🔄", "done": "✅", "cancelled": "❌"}
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:menu"))

    text = f"📋 <b>Последние заказы</b>\n\n"
    for o in orders:
        urgent = "⚡" if o.get("is_urgent") else ""
        text += (
            f"{STATUS.get(o['status'],'?')}{urgent} "
            f"<b>#{o['id']} {o['category']}</b>\n"
            f"   👤 {o['cname']}  📍{o['city']}\n"
        )

    await call.message.edit_text(text, reply_markup=kb.as_markup(), parse_mode="HTML")


# ═══════════════════════════════════════════════════════════
# НАЙТИ ПОЛЬЗОВАТЕЛЯ
# ═══════════════════════════════════════════════════════════

@router.message(Command("find"))
async def admin_find(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /find TG_ID\nПример: /find 123456789")
        return

    try:
        tg_id = int(parts[1])
    except ValueError:
        await message.answer("❌ Неверный TG_ID — должно быть число.")
        return

    user = await get_user(tg_id)
    if not user:
        await message.answer(f"❌ Пользователь {tg_id} не найден.")
        return

    await _send_user_card(message, user, tg_id)


async def _send_user_card(message: Message, user: dict, tg_id: int):
    import aiosqlite, os as _os, json
    DB_PATH = _os.getenv("DB_PATH", "masterby.db")

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM orders WHERE customer_id=?", (user['id'],)
        ) as cur:
            order_count = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COUNT(*) FROM responses WHERE executor_id=?", (user['id'],)
        ) as cur:
            resp_count = (await cur.fetchone())[0]

    from database.db import get_executor_profile
    profile = await get_executor_profile(user['id']) if user.get('is_executor') else None
    cats = json.loads(profile.get("categories") or "[]") if profile else []

    roles = []
    if user.get("is_customer"): roles.append("Заказчик")
    if user.get("is_executor"): roles.append("Исполнитель")

    sub_until = user.get("sub_until", "")
    sub_until = sub_until[:10] if sub_until else "Нет"
    pro_until = user.get("pro_until", "")
    pro_until = pro_until[:10] if pro_until else "Нет"

    text = (
        f"👤 <b>{user.get('name') or 'Без имени'}</b>\n"
        f"🆔 TG: <code>{tg_id}</code>  DB: <code>{user['id']}</code>\n"
        f"📍 Город: {user.get('city', 'Не указан')}\n"
        f"📞 Телефон: {user.get('phone', 'Не указан')}\n"
        f"🎭 Роли: {', '.join(roles) or 'Нет'}\n"
        f"✅ Верифицирован: {'Да' if user.get('is_verified') else 'Нет'}\n"
        f"⭐ Рейтинг: {round(user.get('rating') or 0, 1)} ({user.get('reviews_cnt', 0)} отз.)\n"
        f"💳 Подписка до: {sub_until}\n"
        f"⭐ PRO до: {pro_until}\n"
        f"📋 Заказов: {order_count}  📨 Откликов: {resp_count}\n"
        f"🛠 Категории: {', '.join(cats) or '—'}\n"
        f"📅 Зарегистрирован: {user.get('created_at', '')[:10]}"
    )

    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="💳 Подписка", callback_data=f"adm_sub:{user['id']}:{tg_id}"),
        InlineKeyboardButton(text="⭐ PRO", callback_data=f"adm_pro:{user['id']}:{tg_id}"),
    )
    kb.row(
        InlineKeyboardButton(text="✅ Верифиц.", callback_data=f"adm_verify:{user['id']}:{tg_id}"),
        InlineKeyboardButton(text="🚫 Бан", callback_data=f"adm_ban:{user['id']}:{tg_id}"),
    )
    kb.row(
        InlineKeyboardButton(text="💬 Написать", url=f"tg://user?id={tg_id}"),
    )

    await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")


# ═══════════════════════════════════════════════════════════
# БЫСТРЫЕ ДЕЙСТВИЯ ИЗ КАРТОЧКИ ЮЗЕРА
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("adm_sub:"))
async def adm_give_sub(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, db_id, tg_id = call.data.split(":")
    await activate_subscription(int(db_id))
    user = await get_user(int(tg_id))
    try:
        await call.bot.send_message(
            int(tg_id),
            "🎉 <b>Подписка активирована на 30 дней!</b>\n\n"
            "Вы можете откликаться на любые заказы. Удачи! 💪",
            parse_mode="HTML"
        )
    except Exception as _e:
        log.warning(f"Suppressed error: {_e}")
    await call.answer(f"✅ Подписка выдана {user.get('name', tg_id)}", show_alert=True)
    await call.message.edit_reply_markup(reply_markup=_done_kb())


@router.callback_query(F.data.startswith("adm_pro:"))
async def adm_give_pro(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, db_id, tg_id = call.data.split(":")
    await activate_pro(int(db_id))
    try:
        await call.bot.send_message(
            int(tg_id),
            "⭐ <b>PRO подписка активирована на 30 дней!</b>\n\n"
            "Вы в топе выдачи. Удачи! 🚀",
            parse_mode="HTML"
        )
    except Exception as _e:
        log.warning(f"Suppressed error: {_e}")
    await call.answer("✅ PRO выдан", show_alert=True)
    await call.message.edit_reply_markup(reply_markup=_done_kb())


@router.callback_query(F.data.startswith("adm_verify:"))
async def adm_verify_user(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, db_id, tg_id = call.data.split(":")
    await approve_verification(int(db_id))
    try:
        await call.bot.send_message(
            int(tg_id),
            "✅ <b>Верификация одобрена!</b>\n\n"
            "Значок ✅ теперь виден в вашем профиле.",
            parse_mode="HTML"
        )
    except Exception as _e:
        log.warning(f"Suppressed error: {_e}")
    await call.answer("✅ Верифицирован", show_alert=True)
    await call.message.edit_reply_markup(reply_markup=_done_kb())


@router.callback_query(F.data.startswith("adm_ban:"))
async def adm_ban_user(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, db_id, tg_id = call.data.split(":")

    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✅ Да, забанить", callback_data=f"adm_ban_confirm:{db_id}:{tg_id}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="adm_ban_cancel"),
    )
    await call.message.answer(
        f"⚠️ Вы уверены что хотите заблокировать пользователя {tg_id}?\n"
        "Он не сможет использовать бота.",
        reply_markup=kb.as_markup()
    )


@router.callback_query(F.data.startswith("adm_ban_confirm:"))
async def adm_ban_confirm(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    _, db_id, tg_id = call.data.split(":")
    # Mark as banned in DB
    import aiosqlite, os as _os
    DB_PATH = _os.getenv("DB_PATH", "masterby.db")
    async with aiosqlite.connect(DB_PATH) as db:
        # Add banned column if not exists, then set it
        try:
            await db.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER DEFAULT 0")
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")
        await db.execute("UPDATE users SET is_banned=1 WHERE id=?", (int(db_id),))
        await db.commit()
    try:
        await call.bot.send_message(
            int(tg_id),
            "🚫 Ваш аккаунт заблокирован за нарушение правил платформы.\n"
            "По вопросам: @masterby_support"
        )
    except Exception as _e:
        log.warning(f"Suppressed error: {_e}")
    await call.message.edit_text(f"🚫 Пользователь {tg_id} заблокирован.")


@router.callback_query(F.data == "adm_ban_cancel")
async def adm_ban_cancel(call: CallbackQuery):
    await call.message.delete()


# ═══════════════════════════════════════════════════════════
# БАН/РАЗБАН ЧЕРЕЗ КОМАНДУ
# ═══════════════════════════════════════════════════════════

@router.message(Command("ban"))
async def admin_ban_cmd(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /ban TG_ID")
        return
    try:
        tg_id = int(parts[1])
        user = await get_user(tg_id)
        if not user:
            await message.answer(f"❌ Пользователь {tg_id} не найден.")
            return
        import aiosqlite, os as _os
        DB_PATH = _os.getenv("DB_PATH", "masterby.db")
        async with aiosqlite.connect(DB_PATH) as db:
            try:
                await db.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER DEFAULT 0")
            except Exception as _e:
                log.warning(f"Suppressed error: {_e}")
            await db.execute("UPDATE users SET is_banned=1 WHERE tg_id=?", (tg_id,))
            await db.commit()
        await message.answer(f"🚫 Пользователь {user.get('name', tg_id)} [{tg_id}] заблокирован.")
        try:
            await message.bot.send_message(tg_id, "🚫 Ваш аккаунт заблокирован. По вопросам: @masterby_support")
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")
    except ValueError:
        await message.answer("❌ Неверный TG_ID.")


@router.message(Command("unban"))
async def admin_unban_cmd(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /unban TG_ID")
        return
    try:
        tg_id = int(parts[1])
        await unban_user(tg_id)
        await message.answer(f"✅ Пользователь {tg_id} разблокирован.")
        try:
            await message.bot.send_message(tg_id, "✅ Ваш аккаунт разблокирован. Добро пожаловать обратно!")
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")
    except ValueError:
        await message.answer("❌ Неверный TG_ID.")


@router.message(Command("sub"))
async def admin_sub_cmd(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /sub TG_ID [дней]\nПример: /sub 123456789 30")
        return
    try:
        tg_id = int(parts[1])
        days = int(parts[2]) if len(parts) > 2 else 30
        user = await get_user(tg_id)
        if not user:
            await message.answer(f"❌ Пользователь {tg_id} не найден.")
            return
        await activate_subscription(user["id"], days=days)
        await message.answer(f"✅ Подписка выдана {user.get('name', tg_id)} на {days} дней.")
        try:
            await message.bot.send_message(
                tg_id,
                f"🎉 <b>Подписка активирована на {days} дней!</b>\n\n"
                "Откликайтесь на заказы без ограничений. Удачи! 💪",
                parse_mode="HTML"
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")
    except ValueError:
        await message.answer("❌ Неверный формат. Пример: /sub 123456789 30")


@router.message(Command("pro"))
async def admin_pro_cmd(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = message.text.split()
    if len(parts) < 2:
        await message.answer("Использование: /pro TG_ID [дней]")
        return
    try:
        tg_id = int(parts[1])
        days = int(parts[2]) if len(parts) > 2 else 30
        user = await get_user(tg_id)
        if not user:
            await message.answer(f"❌ Пользователь {tg_id} не найден.")
            return
        from database.db import activate_pro
        await activate_pro(user["id"], days=days)
        await message.answer(f"⭐ PRO выдан {user.get('name', tg_id)} на {days} дней.")
        try:
            await message.bot.send_message(
                tg_id,
                f"⭐ <b>PRO подписка активирована на {days} дней!</b>\n\n"
                "Вы в топе выдачи. Удачи! 🚀",
                parse_mode="HTML"
            )
        except Exception as _e:
            log.warning(f"Suppressed error: {_e}")
    except ValueError:
        await message.answer("❌ Неверный формат.")


# ═══════════════════════════════════════════════════════════
# ВЕРИФИКАЦИИ
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm:verifications")
async def admin_verif_list(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    pending = await get_pending_verifications()
    if not pending:
        kb = InlineKeyboardBuilder()
        kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:menu"))
        await call.message.edit_text("✅ Нет ожидающих верификаций.", reply_markup=kb.as_markup())
        return
    await call.message.edit_text(f"🛡 Ожидают верификации: <b>{len(pending)}</b>", parse_mode="HTML")
    for v in pending:
        kb = InlineKeyboardBuilder()
        kb.row(
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"verify_ok:{v['user_id']}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"verify_no:{v['user_id']}"),
        )
        await call.bot.send_photo(
            call.from_user.id,
            photo=v["doc_photo"],
            caption=f"👤 <b>{v['name']}</b>\n🆔 {v['tg_id']}",
            reply_markup=kb.as_markup(),
            parse_mode="HTML"
        )


# ═══════════════════════════════════════════════════════════
# РАССЫЛКА
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm:broadcast")
async def admin_broadcast_start(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="👥 Всем", callback_data="bc:all"),
        InlineKeyboardButton(text="🔨 Исполнителям", callback_data="bc:executors"),
    )
    kb.row(
        InlineKeyboardButton(text="📋 Заказчикам", callback_data="bc:customers"),
        InlineKeyboardButton(text="💳 Без подписки", callback_data="bc:nosub"),
    )
    kb.row(InlineKeyboardButton(text="⬅️ Отмена", callback_data="adm:menu"))
    await call.message.edit_text(
        "📣 <b>Рассылка</b>\n\nКому отправить сообщение?",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


@router.callback_query(F.data.startswith("bc:"))
async def admin_broadcast_target(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    target = call.data.split(":")[1]
    target_labels = {
        "all": "всем пользователям",
        "executors": "исполнителям",
        "customers": "заказчикам",
        "nosub": "исполнителям без подписки",
    }
    await state.update_data(bc_target=target)
    await call.message.edit_text(
        f"📣 Рассылка → <b>{target_labels.get(target, target)}</b>\n\n"
        "Напишите текст сообщения.\n"
        "<i>Поддерживается HTML: <b>жирный</b>, <i>курсив</i>, <code>код</code></i>",
        parse_mode="HTML"
    )
    await state.set_state(BroadcastState.waiting_text)


@router.message(BroadcastState.waiting_text, F.text)
async def admin_broadcast_text(message: Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.update_data(bc_text=message.text)
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✅ Отправить", callback_data="bc_confirm:yes"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="bc_confirm:no"),
    )
    await message.answer(
        f"📋 <b>Предпросмотр рассылки:</b>\n\n"
        f"{message.text}\n\n"
        "Подтвердить отправку?",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )
    await state.set_state(BroadcastState.confirm)


@router.callback_query(BroadcastState.confirm, F.data.startswith("bc_confirm:"))
async def admin_broadcast_confirm(call: CallbackQuery, state: FSMContext):
    if call.from_user.id not in ADMIN_IDS:
        return
    answer = call.data.split(":")[1]
    if answer == "no":
        await state.clear()
        await call.message.edit_text("❌ Рассылка отменена.")
        return

    data = await state.get_data()
    target = data.get("bc_target", "all")
    text = data.get("bc_text", "")
    await state.clear()

    # Get target users
    import aiosqlite, os as _os
    DB_PATH = _os.getenv("DB_PATH", "masterby.db")

    queries = {
        "all":       "SELECT tg_id FROM users WHERE tg_id IS NOT NULL",
        "executors": "SELECT tg_id FROM users WHERE is_executor=1",
        "customers": "SELECT tg_id FROM users WHERE is_customer=1",
        "nosub":     "SELECT tg_id FROM users WHERE is_executor=1 AND (sub_until IS NULL OR sub_until < datetime('now'))",
    }

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(queries.get(target, queries["all"])) as cur:
            tg_ids = [r[0] for r in await cur.fetchall()]

    await call.message.edit_text(f"📣 Отправляю {len(tg_ids)} пользователям...")

    sent, failed = 0, 0
    for tg_id in tg_ids:
        try:
            await call.bot.send_message(tg_id, text, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1

    await call.message.answer(
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"📨 Отправлено: <b>{sent}</b>\n"
        f"❌ Не доставлено: <b>{failed}</b>",
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════
# ПОМОЩЬ ПО КОМАНДАМ
# ═══════════════════════════════════════════════════════════

@router.callback_query(F.data == "adm:help")
async def admin_help(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="adm:menu"))
    await call.message.edit_text(
        "❓ <b>Команды администратора</b>\n\n"
        "/admin — главное меню\n"
        "/stats — статистика\n"
        "/find TG_ID — найти юзера\n"
        "/ban TG_ID — заблокировать\n"
        "/unban TG_ID — разблокировать\n"
        "/sub TG_ID [дней] — выдать подписку\n"
        "/pro TG_ID [дней] — выдать PRO\n"
        "/verifications — заявки на верификацию\n\n"
        "Примеры:\n"
        "<code>/find 123456789</code>\n"
        "<code>/sub 123456789 30</code>\n"
        "<code>/pro 123456789 60</code>\n"
        "<code>/ban 123456789</code>",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


@router.callback_query(F.data == "adm:find")
async def admin_find_prompt(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    await call.message.edit_text(
        "🔍 Введите команду:\n<code>/find TG_ID</code>\n\nПример:\n<code>/find 123456789</code>",
        parse_mode="HTML"
    )


@router.callback_query(F.data == "adm:menu")
async def admin_menu_back(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        return
    # Rebuild menu
    stats = await get_stats()
    pending_v = await get_pending_verifications()

    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="📊 Статистика", callback_data="adm:stats"),
        InlineKeyboardButton(text="💰 Финансы", callback_data="adm:income"),
    )
    kb.row(
        InlineKeyboardButton(text="👥 Пользователи", callback_data="adm:users"),
        InlineKeyboardButton(text="📋 Заказы", callback_data="adm:orders"),
    )
    kb.row(
        InlineKeyboardButton(
            text=f"🛡 Верификации ({len(pending_v)})",
            callback_data="adm:verifications"
        ),
        InlineKeyboardButton(text="📣 Рассылка", callback_data="adm:broadcast"),
    )
    kb.row(
        InlineKeyboardButton(text="🔍 Найти юзера", callback_data="adm:find"),
        InlineKeyboardButton(text="❓ Команды", callback_data="adm:help"),
    )
    await call.message.edit_text(
        f"🛠 <b>Админ-панель MasterBy</b>\n\n"
        f"👥 {stats['users']} пользователей  |  "
        f"📋 {stats['active_orders']} активных  |  "
        f"💰 {stats['revenue']} BYN",
        reply_markup=kb.as_markup(),
        parse_mode="HTML"
    )


def _done_kb():
    """Клавиатура после выполненного действия."""
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ Меню", callback_data="adm:menu"))
    return kb.as_markup()

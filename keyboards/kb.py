from aiogram.types import (
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from bot.constants import CATEGORIES, CATEGORY_NAMES, CITIES, MINSK_DISTRICTS


def geo_request_kb() -> ReplyKeyboardMarkup:
    """Кнопка запроса геолокации."""
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text="📍 Отправить геолокацию", request_location=True))
    builder.row(KeyboardButton(text="⏭ Пропустить (выбрать город)"))
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)


def district_feed_kb(districts: list) -> InlineKeyboardMarkup:
    """Выбор района для поиска заказов."""
    builder = InlineKeyboardBuilder()
    for d in districts:
        builder.row(InlineKeyboardButton(
            text=f"📍 {d}",
            callback_data=f"feed_district:{d}"
        ))
    builder.row(InlineKeyboardButton(text="🗺 Весь город", callback_data="feed_district:all"))
    return builder.as_markup()


def geo_feed_kb() -> InlineKeyboardMarkup:
    """Переключение между лентой по городу и по геолокации."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📍 Рядом со мной", callback_data="feed:geo"),
        InlineKeyboardButton(text="🏙 По городу", callback_data="feed:city"),
    )
    return builder.as_markup()


# ─── MAIN MENUS ──────────────────────────────────────────────

def main_menu_kb(is_executor: bool = False, is_customer: bool = False) -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    if is_customer:
        builder.row(
            KeyboardButton(text="📋 Создать заказ"),
            KeyboardButton(text="📂 Мои заказы"),
        )
    if is_executor:
        builder.row(
            KeyboardButton(text="🔍 Найти заказы"),
            KeyboardButton(text="📨 Мои отклики"),
        )
    builder.row(
        KeyboardButton(text="❤️ Избранное"),
        KeyboardButton(text="👤 Профиль"),
    )
    builder.row(
        KeyboardButton(text="💳 Подписка"),
        KeyboardButton(text="⚙️ Настройки"),
    )
    return builder.as_markup(resize_keyboard=True)


def role_selection_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📋 Я заказчик", callback_data="role:customer"),
        InlineKeyboardButton(text="🔨 Я исполнитель", callback_data="role:executor"),
    )
    builder.row(
        InlineKeyboardButton(text="👥 Обе роли", callback_data="role:both"),
    )
    return builder.as_markup()


def city_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for i in range(0, len(CITIES) - 1, 2):
        row = [InlineKeyboardButton(text=CITIES[i], callback_data=f"city:{CITIES[i]}")]
        if i + 1 < len(CITIES):
            row.append(InlineKeyboardButton(text=CITIES[i+1], callback_data=f"city:{CITIES[i+1]}"))
        builder.row(*row)
    builder.row(InlineKeyboardButton(text=CITIES[-1], callback_data=f"city:{CITIES[-1]}"))
    return builder.as_markup()


def district_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for d in MINSK_DISTRICTS:
        builder.row(InlineKeyboardButton(text=d, callback_data=f"district:{d}"))
    return builder.as_markup()


# ─── CATEGORIES ──────────────────────────────────────────────

def categories_kb(selected: list = None) -> InlineKeyboardMarkup:
    selected = selected or []
    builder = InlineKeyboardBuilder()
    for cat in CATEGORY_NAMES:
        mark = "✅ " if cat in selected else ""
        builder.row(InlineKeyboardButton(
            text=f"{mark}{cat}",
            callback_data=f"cat:{cat}"
        ))
    if selected:
        builder.row(InlineKeyboardButton(text="✔️ Готово", callback_data="cat:done"))
    return builder.as_markup()


def subcategory_kb(category: str) -> InlineKeyboardMarkup:
    subs = CATEGORIES.get(category, [])
    builder = InlineKeyboardBuilder()
    for sub in subs:
        builder.row(InlineKeyboardButton(text=sub, callback_data=f"sub:{sub}"))
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="sub:back"))
    return builder.as_markup()


def single_category_kb() -> InlineKeyboardMarkup:
    """For order creation - single select."""
    builder = InlineKeyboardBuilder()
    for cat in CATEGORY_NAMES:
        builder.row(InlineKeyboardButton(text=cat, callback_data=f"ocat:{cat}"))
    return builder.as_markup()


# ─── ORDERS ──────────────────────────────────────────────────

def price_type_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="💰 Указать сумму", callback_data="price:set"),
        InlineKeyboardButton(text="🤝 Договорная", callback_data="price:negotiable"),
    )
    return builder.as_markup()


def photos_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📸 Пропустить фото", callback_data="photos:skip"),
        InlineKeyboardButton(text="✅ Готово", callback_data="photos:done"),
    )
    return builder.as_markup()


def order_confirm_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Опубликовать", callback_data="order:confirm"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="order:cancel"),
    )
    return builder.as_markup()


def order_card_kb(order_id: int, has_sub: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_sub:
        builder.row(InlineKeyboardButton(
            text="⚡ Откликнуться",
            callback_data=f"respond:{order_id}"
        ))
    else:
        builder.row(InlineKeyboardButton(
            text="🔒 Нужна подписка",
            callback_data="sub:buy"
        ))
    return builder.as_markup()


def my_order_kb(order_id: int, status: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if status == "new":
        builder.row(InlineKeyboardButton(
            text="👥 Отклики",
            callback_data=f"responses:{order_id}"
        ))
        builder.row(InlineKeyboardButton(
            text="❌ Отменить заказ",
            callback_data=f"cancel_order:{order_id}"
        ))
    elif status == "active":
        builder.row(InlineKeyboardButton(
            text="✅ Заказ выполнен",
            callback_data=f"done_order:{order_id}"
        ))
    return builder.as_markup()


def response_card_kb(response_id: int, order_id: int, executor_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Выбрать",
            callback_data=f"accept:{response_id}:{order_id}:{executor_id}"
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="👤 Профиль",
            callback_data=f"view_profile:{executor_id}"
        ),
    )
    return builder.as_markup()


# ─── PROFILE ─────────────────────────────────────────────────

def executor_profile_kb(executor_id: int, is_favorite: bool = False) -> InlineKeyboardMarkup:
    fav_text = "❤️ В избранном" if is_favorite else "🤍 В избранное"
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text=fav_text, callback_data=f"fav:{executor_id}"),
    )
    builder.row(
        InlineKeyboardButton(text="💬 Написать", url=f"tg://user?id={executor_id}"),
    )
    return builder.as_markup()


def my_profile_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✏️ Изменить имя", callback_data="edit:name"),
        InlineKeyboardButton(text="📝 Описание", callback_data="edit:desc"),
    )
    builder.row(
        InlineKeyboardButton(text="📸 Портфолио", callback_data="edit:portfolio"),
        InlineKeyboardButton(text="🏙 Город", callback_data="edit:city"),
    )
    builder.row(
        InlineKeyboardButton(text="🗂 Категории", callback_data="edit:categories"),
    )
    return builder.as_markup()


# ─── REVIEWS ─────────────────────────────────────────────────

def rating_kb(order_id: int, to_user_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(*[
        InlineKeyboardButton(
            text="⭐" * i,
            callback_data=f"rate:{order_id}:{to_user_id}:{i}"
        )
        for i in range(1, 6)
    ])
    return builder.as_markup()


# ─── SUBSCRIPTION ────────────────────────────────────────────

def subscription_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(
        text="💳 Оплатить 15 BYN/мес",
        callback_data="sub:pay"
    ))
    builder.row(InlineKeyboardButton(
        text="🎁 Пригласить друга (1 мес. бесплатно)",
        callback_data="sub:referral"
    ))
    return builder.as_markup()


def skip_kb(callback_data: str = "skip") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⏭ Пропустить", callback_data=callback_data))
    return builder.as_markup()


def back_kb(callback_data: str = "back") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data=callback_data))
    return builder.as_markup()

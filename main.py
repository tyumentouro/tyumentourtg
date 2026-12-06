from os import getenv
import asyncio
import logging
import re
import aiohttp
from aiogram import Bot, Dispatcher, Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    InputMediaPhoto,
    URLInputFile,
)
from dotenv import load_dotenv

load_dotenv()
TOKEN = getenv("BOT_TOKEN")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("tyumen-tour-bot")

dp = Dispatcher()
router = Router()
dp.include_router(router)

APK_URL = "https://app.tyumen-lab.ru/ttap.apk"
SITE_URL = "https://xn--e1anemgdh4eo.xn--p1ai"
API_URL = "https://tyumen-lab.ru/api.php"

# Реальная картинка-заглушка (прямой URL на изображение)
FALLBACK_PHOTO = "https://tyumen-lab.ru/static/fallback.jpg"

CACHE_TTL = 300  # секунд
places_cache: dict[str, tuple[float, list[dict]]] = {}


def clean_text(text: str) -> str:
    """Убирает лишние переносы строк внутри предложений, сохраняя абзацы."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\\r\\n", "\n").replace("\\n", "\n")
    paragraphs = [re.sub(r"\s*\n\s*", " ", p).strip() for p in text.split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


def is_valid_url(url: str) -> bool:
    return isinstance(url, str) and url.startswith(("http://", "https://"))


async def fetch_places_for_city(city: str, force_refresh: bool = False) -> list[dict]:
    """Получает места из MySQL через https://tyumen-lab.ru с TTL-кэшем."""
    now = asyncio.get_event_loop().time()
    cached = places_cache.get(city)
    if not force_refresh and cached and now - cached[0] < CACHE_TTL and cached[1]:
        return cached[1]

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; TyumenTourBot/1.0)",
        "Accept": "application/json",
    }

    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(API_URL, params={"city": city}, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    all_places = data.get("places", []) or []
                    city_places = [
                        p for p in all_places
                        if str(p.get("city", "")).strip().lower() == city.strip().lower()
                    ]
                    if city_places:
                        places_cache[city] = (now, city_places)
                        return city_places
                    log.warning("Для города %s API вернул пустой список", city)
                else:
                    log.warning("API вернул статус %s для города %s", resp.status, city)
    except Exception as e:
        log.exception("Ошибка запроса к %s: %s", API_URL, e)

    if cached:
        return cached[1]
    return []


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Места", callback_data="places")],
            [InlineKeyboardButton(text="Скачать наше мобильное приложение", url=APK_URL)],
            [
                InlineKeyboardButton(text="О нас", callback_data="about"),
                InlineKeyboardButton(text="Перейти на сайт", url=SITE_URL),
            ],
        ]
    )


def cities_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Тюмень", callback_data="city:Тюмень")],
            [InlineKeyboardButton(text="Тобольск", callback_data="city:Тобольск")],
            [InlineKeyboardButton(text="Ялуторовск", callback_data="city:Ялуторовск")],
            [InlineKeyboardButton(text="← Вернуться в главное меню", callback_data="main")],
        ]
    )


def place_navigation_keyboard(city: str, index: int, total: int) -> InlineKeyboardMarkup:
    prev_index = (index - 1) % total
    next_index = (index + 1) % total

    keyboard = []
    if total > 1:
        keyboard.append([
            InlineKeyboardButton(text="⬅️ Предыдущее", callback_data=f"place:{city}:{prev_index}"),
            InlineKeyboardButton(text="Следующее ➡️", callback_data=f"place:{city}:{next_index}"),
        ])

    keyboard.append([InlineKeyboardButton(text="🏙 Выбрать другой город", callback_data="places")])
    keyboard.append([InlineKeyboardButton(text="🏠 В главное меню", callback_data="main")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def format_place_caption(city: str, place: dict, index: int, total: int) -> str:
    """Формирует текст карточки с учётом лимита Telegram в 1024 символа."""
    title = clean_text(place.get("title", "Без названия"))
    desc = clean_text(place.get("description", ""))
    addr = clean_text(place.get("address", "Не указан"))

    header = f"📍 <b>{title}</b> ({city} • {index + 1}/{total})\n\n"
    footer = f"\n\n🗺 <b>Адрес:</b> {addr}"

    max_desc_len = 1000 - len(header) - len(footer)
    if max_desc_len <= 0:
        # Экстремальный случай — обрезаем описание полностью
        desc = ""
    elif len(desc) > max_desc_len:
        desc = desc[: max_desc_len - 3].rsplit(" ", 1)[0] + "..."

    return f"{header}{desc}{footer}"


def pick_photo(place: dict) -> str:
    url = (place.get("image_url") or "").strip()
    if is_valid_url(url):
        return url
    return FALLBACK_PHOTO


async def safe_answer(callback: CallbackQuery, *args, **kwargs):
    """callback.answer() в finally — чтобы кнопка не зависла при любой ошибке."""
    try:
        await callback.answer(*args, **kwargs)
    except TelegramBadRequest as e:
        log.debug("callback.answer: %s", e)


# ---------------------------------------------------------------------------
# Меню
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "places")
async def choose_city_handler(callback: CallbackQuery):
    try:
        await callback.message.edit_text(
            "Выберите город, чтобы посмотреть места из базы:",
            reply_markup=cities_keyboard(),
        )
    except TelegramBadRequest:
        # Старое сообщение нельзя отредактировать (например, это был документ)
        await callback.message.answer(
            "Выберите город, чтобы посмотреть места из базы:",
            reply_markup=cities_keyboard(),
        )
    await safe_answer(callback)


@router.callback_query(F.data == "main")
async def back_to_main(callback: CallbackQuery):
    text = "Добро пожаловать в бот ТюменьТур\n\nВыберите, что нужно, в меню ниже:"
    try:
        await callback.message.edit_text(text, reply_markup=main_keyboard())
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=main_keyboard())
    await safe_answer(callback)


@router.callback_query(F.data == "about")
async def about_handler(callback: CallbackQuery):
    text = "О нас:\n\n\nТекста нет"
    try:
        await callback.message.edit_text(text, reply_markup=main_keyboard())
    except TelegramBadRequest:
        await callback.message.answer(text, reply_markup=main_keyboard())
    await safe_answer(callback)


# ---------------------------------------------------------------------------
# Места
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("city:"))
async def show_first_place(callback: CallbackQuery):
    city = callback.data.split(":", 1)[1]
    places = await fetch_places_for_city(city, force_refresh=True)

    if not places:
        text = f"Не удалось получить места для города {city} с сервера. Попробуйте позже."
        try:
            await callback.message.edit_text(text, reply_markup=cities_keyboard())
        except TelegramBadRequest:
            await callback.message.answer(text, reply_markup=cities_keyboard())
        await safe_answer(callback)
        return

    place = places[0]
    photo_url = pick_photo(place)
    caption = format_place_caption(city, place, 0, len(places))
    kb = place_navigation_keyboard(city, 0, len(places))

    try:
        await callback.message.answer_photo(
            photo=photo_url,
            caption=caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
    except Exception as e:
        log.warning("Не удалось отправить фото %s: %s", photo_url, e)
        try:
            await callback.message.answer_photo(
                photo=FALLBACK_PHOTO,
                caption=caption,
                parse_mode="HTML",
                reply_markup=kb,
            )
        except Exception as e2:
            log.exception("Fallback-фото тоже не отправилось: %s", e2)
            # отправляем хотя бы текст
            await callback.message.answer(
                caption, parse_mode="HTML", reply_markup=kb
            )
    await safe_answer(callback)


@router.callback_query(F.data.startswith("place:"))
async def switch_place_handler(callback: CallbackQuery):
    # безопасный парсинг: "place:<city>:<index>"
    try:
        _, rest = callback.data.split(":", 1)
        city, index_str = rest.rsplit(":", 1)
        index = int(index_str)
    except (ValueError, IndexError):
        await safe_answer(callback, "Некорректные данные", show_alert=True)
        return

    places = await fetch_places_for_city(city, force_refresh=False)
    if not places:
        await safe_answer(callback, "Список мест пуст", show_alert=True)
        return

    index = index % len(places)
    place = places[index]
    photo_url = pick_photo(place)
    caption = format_place_caption(city, place, index, len(places))
    kb = place_navigation_keyboard(city, index, len(places))

    try:
        media = InputMediaPhoto(media=photo_url, caption=caption, parse_mode="HTML")
        await callback.message.edit_media(media=media, reply_markup=kb)
    except TelegramBadRequest as e:
        if "message is not modified" in str(e).lower():
            await safe_answer(callback)
            return
        log.warning("edit_media не удалось (%s), пробуем fallback", e)
        try:
            media = InputMediaPhoto(media=FALLBACK_PHOTO, caption=caption, parse_mode="HTML")
            await callback.message.edit_media(media=media, reply_markup=kb)
        except TelegramBadRequest as e2:
            if "message is not modified" not in str(e2).lower():
                log.exception("Fallback edit_media тоже не удался: %s", e2)
    except Exception as e:
        log.exception("Ошибка switch_place_handler: %s", e)

    await safe_answer(callback)


# ---------------------------------------------------------------------------
# Приложение
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "mobile")
async def mobile_handler(callback: CallbackQuery):
    file_to_send = URLInputFile(APK_URL, filename="ttap.apk")
    await callback.message.answer_document(
        document=file_to_send,
        caption="APK-файл нашего приложения",
        reply_markup=main_keyboard(),
    )
    await safe_answer(callback)


@router.message(Command("download"))
async def mob(message: Message):
    file_to_send = URLInputFile(APK_URL, filename="ttap.apk")
    await message.answer_document(document=file_to_send, caption="APK-файл нашего приложения")


# ---------------------------------------------------------------------------
# Старт
# ---------------------------------------------------------------------------

@router.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Добро пожаловать в бот ТюменьТур\n\nВыберите, что нужно, в меню ниже:",
        reply_markup=main_keyboard(),
    )


async def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN не задан в .env")
    bot = Bot(token=TOKEN)
    log.info("Запуск")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

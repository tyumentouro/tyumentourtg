from os import getenv
import asyncio
import re
import aiohttp
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
    BufferedInputFile,
    InputMediaPhoto,
)
from dotenv import load_dotenv
async def download_photo_file(url: str) -> BufferedInputFile | FSInputFile:
    """Скачивает фото по URL на стороне бота, обходя блокировку серверов Telegram."""
    if url:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://xn--e1anemgdh4eo.xn--p1ai",
        }
        try:
            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(url, timeout=10) as resp:
                    if resp.status == 200:
                        img_bytes = await resp.read()
                        if img_bytes:
                            return BufferedInputFile(img_bytes, filename="place.jpg")
        except Exception as e:
            print(f"Не удалось скачать фото {url}: {e}")

    # Если фото по ссылке всё же недоступно — берём локальную картинку-заглушку из проекта
    return FSInputFile("resources/placeholder.jpg")

load_dotenv()
TOKEN = getenv("BOT_TOKEN")

dp = Dispatcher()
router = Router()
dp.include_router(router)

file_path = "https://app.tyumen-lab.ru/ttap.apk"
API_URL = "https://tyumen-lab.ru/api.php"

FALLBACK_PHOTO = "https://bitrix24.ru"

places_cache: dict[str, list[dict]] = {}


def clean_text(text: str) -> str:
    """Убирает лишние переносы строк внутри предложений, сохраняя абзацы."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\\r\\n", "\n").replace("\\n", "\n")
    paragraphs = [re.sub(r"\s*\n\s*", " ", p).strip() for p in text.split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


async def fetch_places_for_city(city: str, force_refresh: bool = False) -> list[dict]:
    """Получает места из MySQL через https://tyumen-lab.ru."""
    if not force_refresh and city in places_cache and places_cache[city]:
        return places_cache[city]

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; TyumenTourBot/1.0)",
        "Accept": "application/json",
    }

    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(API_URL, params={"city": city}, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    all_places = data.get("places", [])
                    city_places = [
                        p for p in all_places
                        if str(p.get("city", "")).strip().lower() == city.strip().lower()
                    ]
                    if city_places:
                        places_cache[city] = city_places
                        return city_places
    except Exception as e:
        print(f"Ошибка запроса к {API_URL}: {e}")

    return places_cache.get(city, [])

def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Места", callback_data="places")],
            [InlineKeyboardButton(text="Скачать наше мобильное приложение", url="https://app.tyumen-lab.ru/ttap.apk")],
            [
                InlineKeyboardButton(text="О нас", callback_data="about"),
                InlineKeyboardButton(text="Перейти на сайт", url="https://xn--e1anemgdh4eo.xn--p1ai"),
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
    """Клавиатура навигации по карточкам мест."""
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


def mobile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Вернуться назад", callback_data="main")],
            [
                InlineKeyboardButton(text="О нас", callback_data="about"),
                InlineKeyboardButton(text="Перейти на сайт", url="https://xn--e1anemgdh4eo.xn--p1ai"),
            ],
        ]
    )


def format_place_caption(city: str, place: dict, index: int, total: int) -> str:
    """Формирует текст карточки (название, описание, адрес) с учетом лимита Telegram в 1024 символа."""
    title = clean_text(place.get("title", "Без названия"))
    desc = clean_text(place.get("description", ""))
    addr = clean_text(place.get("address", "Не указан"))

    header = f"📍 <b>{title}</b> ({city} • {index + 1}/{total})\n\n"
    footer = f"\n\n🗺 <b>Адрес:</b> {addr}"
    max_desc_len = 1000 - len(header) - len(footer)
    if len(desc) > max_desc_len:
        desc = desc[: max_desc_len - 3].rsplit(" ", 1)[0] + "..."

    return f"{header}{desc}{footer}"

@router.callback_query(F.data == "places")
async def choose_city_handler(callback: CallbackQuery):
    await callback.message.answer(
        "Выберите город, чтобы посмотреть места из базы:",
        reply_markup=cities_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("city:"))
async def show_first_place(callback: CallbackQuery):
    city = callback.data.split(":", 1)[1]
    places = await fetch_places_for_city(city, force_refresh=True)

    if not places:
        await callback.message.answer(
            f"Не удалось получить места для города {city} с сервера. Попробуйте позже.",
            reply_markup=cities_keyboard(),
        )
        await callback.answer()
        return

    place = places[0]
    photo_url = (place.get("image_url") or "").strip() or FALLBACK_PHOTO
    caption = format_place_caption(city, place, 0, len(places))
    kb = place_navigation_keyboard(city, 0, len(places))

    try:
        await callback.message.answer_photo(
            photo=photo_url,
            caption=caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
    except Exception:
        await callback.message.answer_photo(
            photo=FALLBACK_PHOTO,
            caption=caption,
            parse_mode="HTML",
            reply_markup=kb,
        )
    await callback.answer()


@router.callback_query(F.data.startswith("place:"))
async def switch_place_handler(callback: CallbackQuery):
    _, city, index_str = callback.data.split(":")
    index = int(index_str)

    places = await fetch_places_for_city(city, force_refresh=False)
    if not places:
        await callback.answer("Список мест пуст", show_alert=True)
        return

    index = index % len(places)
    place = places[index]
    photo_url = (place.get("image_url") or "").strip() or FALLBACK_PHOTO
    caption = format_place_caption(city, place, index, len(places))
    kb = place_navigation_keyboard(city, index, len(places))

    try:
        media = InputMediaPhoto(media=photo_url, caption=caption, parse_mode="HTML")
        await callback.message.edit_media(media=media, reply_markup=kb)
    except Exception:
        media = InputMediaPhoto(media=FALLBACK_PHOTO, caption=caption, parse_mode="HTML")
        await callback.message.edit_media(media=media, reply_markup=kb)

    await callback.answer()


@router.callback_query(F.data == "about")
async def about_handler(callback: CallbackQuery):
    await callback.message.answer("О нас:\n\n\nТекста нет")
    await callback.answer()


@router.callback_query(F.data == "mobile")
async def mobile_handler(callback: CallbackQuery):
    file_to_send = FSInputFile(file_path)
    await callback.message.answer_document(
        document=file_to_send,
        caption="APK-файл нашего приложения",
        reply_markup=mobile_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "main")
async def back_to_main(callback: CallbackQuery):
    await callback.message.answer(
        "Добро пожаловать в бот ТюменьТур\n\nВыберите, что нужно, в меню ниже:",
        reply_markup=main_keyboard(),
    )
    await callback.answer()


@router.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Добро пожаловать в бот ТюменьТур\n\nВыберите, что нужно, в меню ниже:",
        reply_markup=main_keyboard(),
    )


@router.message(Command("download"))
async def mob(message: Message):
    file_to_send = FSInputFile(file_path)
    await message.answer_document(document=file_to_send, caption="APK-файл нашего приложения")


async def main():
    bot = Bot(token=TOKEN)
    print("Запуск")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

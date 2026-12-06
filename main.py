from os import getenv
import asyncio
import html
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

load_dotenv()
TOKEN = getenv("BOT_TOKEN")

dp = Dispatcher()
router = Router()
dp.include_router(router)

# Пути к локальным файлам и точные URL-адреса
APK_FILE_PATH = "resources/ttap.apk"
PLACEHOLDER_IMAGE_PATH = "resources/placeholder.jpg"
API_URL = "https://tyumen-lab.ru/api.php"
FORM_URL = "https://tyumen-lab.ru/form.php"
SITE_URL = "https://xn--e1anemgdh4eo.xn--p1ai"

# Кэш мест по городам для быстрого переключения
places_cache: dict[str, list[dict]] = {}


def clean_text(text: str) -> str:
    """Убирает лишние разрывы строк внутри предложений, сохраняя абзацы."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\\r\\n", "\n").replace("\\n", "\n")
    paragraphs = [re.sub(r"\s*\n\s*", " ", p).strip() for p in text.split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


async def fetch_places_for_city(city: str, force_refresh: bool = False) -> list[dict]:
    """Загружает список мест из MySQL через https://tyumen-lab.ru."""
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


async def download_photo_file(url: str) -> BufferedInputFile | FSInputFile:
    """Скачивает картинку по ссылке на стороне бота и упаковывает для Telegram."""
    if url:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
            "Referer": SITE_URL,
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

    return FSInputFile(PLACEHOLDER_IMAGE_PATH)


# --- КЛАВИАТУРЫ ---

def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📍 Места", callback_data="places")],
            [InlineKeyboardButton(text="➕ Предложить место", url=FORM_URL)],
            [InlineKeyboardButton(text="📱 Скачать наше мобильное приложение", callback_data="mobile")],
            [
                InlineKeyboardButton(text="ℹ️ О нас", callback_data="about"),
                InlineKeyboardButton(text="🌐 Перейти на сайт", url=SITE_URL),
            ],
        ]
    )


def cities_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Тюмень", callback_data="city:Тюмень")],
            [InlineKeyboardButton(text="Тобольск", callback_data="city:Тобольск")],
            [InlineKeyboardButton(text="Ялуторовск", callback_data="city:Ялуторовск")],
            [InlineKeyboardButton(text="➕ Предложить место", url=FORM_URL)],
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

    keyboard.append([InlineKeyboardButton(text="➕ Предложить место", url=FORM_URL)])
    keyboard.append([InlineKeyboardButton(text="🏙 Выбрать другой город", callback_data="places")])
    keyboard.append([InlineKeyboardButton(text="🏠 В главное меню", callback_data="main")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def mobile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Вернуться назад", callback_data="main")],
            [
                InlineKeyboardButton(text="О нас", callback_data="about"),
                InlineKeyboardButton(text="Перейти на сайт", url=SITE_URL),
            ],
        ]
    )


def format_place_caption(city: str, place: dict, index: int, total: int) -> str:
    """Формирует подпись под фото: название, описание и адрес (в пределах 1024 символов)."""
    title = html.escape(clean_text(place.get("title", "Без названия")))
    desc = html.escape(clean_text(place.get("description", "")))
    addr = html.escape(clean_text(place.get("address", "Не указан")))

    header = f"📍 <b>{title}</b> ({city} • {index + 1}/{total})\n\n"
    footer = f"\n\n🗺 <b>Адрес:</b> {addr}"

    max_desc_len = 1000 - len(header) - len(footer)
    if len(desc) > max_desc_len:
        desc = desc[: max_desc_len - 3].rsplit(" ", 1)[0] + "..."

    return f"{header}{desc}{footer}"


# --- ОБРАБОТЧИКИ ---

@router.callback_query(F.data == "places")
async def choose_city_handler(callback: CallbackQuery):
    await callback.message.answer(
        "Выберите город, чтобы посмотреть интересные места:",
        reply_markup=cities_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("city:"))
async def show_first_place(callback: CallbackQuery):
    city = callback.data.split(":", 1)[1]
    await callback.answer("Загружаю места...")

    places = await fetch_places_for_city(city, force_refresh=True)

    if not places:
        await callback.message.answer(
            f"Не удалось получить места для города {city} с сервера. Попробуйте позже.",
            reply_markup=cities_keyboard(),
        )
        return

    place = places[0]
    photo_url = (place.get("image_url") or "").strip()
    photo_file = await download_photo_file(photo_url)
    caption = format_place_caption(city, place, 0, len(places))
    kb = place_navigation_keyboard(city, 0, len(places))

    await callback.message.answer_photo(
        photo=photo_file,
        caption=caption,
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("place:"))
async def switch_place_handler(callback: CallbackQuery):
    _, city, index_str = callback.data.split(":")
    index = int(index_str)

    places = await fetch_places_for_city(city, force_refresh=False)
    if not places:
        await callback.answer("Список мест пуст", show_alert=True)
        return

    await callback.answer()

    index = index % len(places)
    place = places[index]
    photo_url = (place.get("image_url") or "").strip()
    photo_file = await download_photo_file(photo_url)
    caption = format_place_caption(city, place, index, len(places))
    kb = place_navigation_keyboard(city, index, len(places))

    media = InputMediaPhoto(media=photo_file, caption=caption, parse_mode="HTML")
    await callback.message.edit_media(media=media, reply_markup=kb)


@router.callback_query(F.data == "about")
async def about_handler(callback: CallbackQuery):
    await callback.message.answer("О нас:\n\nТюменьТур — путеводитель по интересным местам Тюменской области.")
    await callback.answer()


@router.callback_query(F.data == "mobile")
async def mobile_handler(callback: CallbackQuery):
    file_to_send = FSInputFile(APK_FILE_PATH)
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
    file_to_send = FSInputFile(APK_FILE_PATH)
    await message.answer_document(document=file_to_send, caption="APK-файл нашего приложения")


async def main():
    bot = Bot(token=TOKEN)
    print("Бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
    

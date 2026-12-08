from os import getenv
import asyncio
import html
import io
import re
import aiohttp
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command
from aiogram.filters.command import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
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
OWNER_ID = getenv("OWNER_ID")

dp = Dispatcher()
router = Router()
dp.include_router(router)

APK_FILE_PATH = "resources/ttap.apk"
PLACEHOLDER_IMAGE_PATH = "resources/placeholder.jpg"
API_URL = "https://tyumen-lab.ru/api.php"
SITE_URL = "https://xn--e1anemgdh4eo.xn--p1ai"

places_cache: dict[str, list[dict]] = {}


class SuggestPlaceState(StatesGroup):
    choosing_city = State()
    entering_title = State()
    entering_description = State()
    entering_address = State()
    uploading_photo = State()


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\\r\\n", "\n").replace("\\n", "\n")
    paragraphs = [re.sub(r"\s*\n\s*", " ", p).strip() for p in text.split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


async def fetch_places_for_city(city: str, force_refresh: bool = False) -> list[dict]:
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


async def download_image_bytes(url: str) -> bytes | None:
    if not url:
        return None
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        "Referer": SITE_URL,
    }
    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    return await resp.read()
    except Exception as e:
        print(f"Не удалось скачать фото {url}: {e}")
    return None


async def send_place_to_owner(bot: Bot, data: dict, photo_bytes: bytes | None = None) -> tuple[bool, str]:
    title = html.escape(clean_text(data.get("title", "Без названия")))
    desc = html.escape(clean_text(data.get("description", "")))
    addr = html.escape(clean_text(data.get("address", "Не указан")))
    city = html.escape(data.get("city", "Не указан"))
    image_url = data.get("image_url", "")
    username = data.get("from_username", "неизвестен")

    text = (
        "📝 <b>Новое предложение места</b>\n\n"
        f"<b>От:</b> @{username}\n"
        f"<b>Город:</b> {city}\n"
        f"<b>Название:</b> {title}\n"
        f"<b>Адрес:</b> {addr}\n\n"
        f"<b>Описание:</b>\n{desc}"
    )
    if image_url:
        text += f"\n\n🔗 Ссылка на фото: {image_url}"
    if len(text) > 1024:
        text = text[:1021] + "..."

    try:
        if photo_bytes:
            await bot.send_photo(
                chat_id=OWNER_ID,
                photo=BufferedInputFile(photo_bytes, filename="place.jpg"),
                caption=text,
                parse_mode="HTML",
            )
            return True, "Место отправлено на модерацию владельцу бота!"

        img = await download_image_bytes(image_url)
        if img:
            await bot.send_photo(
                chat_id=OWNER_ID,
                photo=BufferedInputFile(img, filename="place.jpg"),
                caption=text,
                parse_mode="HTML",
            )
            return True, "Место отправлено на модерацию владельцу бота!"

        await bot.send_message(chat_id=OWNER_ID, text=text, parse_mode="HTML")
        return True, "Место отправлено на модерацию владельцу бота!"
    except Exception as e:
        return False, f"Не удалось отправить заявку владельцу: {e}"


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📍 Места", callback_data="places")],
            [InlineKeyboardButton(text="➕ Предложить место", callback_data="suggest_start")],
            [InlineKeyboardButton(text="📱 Скачать наше мобильное приложение", style=ButtonStyle.PRIMARY, url="app.tyumen-lab.ru/ttap.apk")],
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
            [InlineKeyboardButton(text="➕ Предложить место", callback_data="suggest_start")],
            [InlineKeyboardButton(text="← Вернуться в главное меню", callback_data="main")],
        ]
    )


def suggest_city_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Тюмень", callback_data="suggest_city:Тюмень")],
            [InlineKeyboardButton(text="Тобольск", callback_data="suggest_city:Тобольск")],
            [InlineKeyboardButton(text="Ялуторовск", callback_data="suggest_city:Ялуторовск")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="suggest_cancel")],
        ]
    )


def cancel_suggest_keyboard(allow_skip_photo: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    if allow_skip_photo:
        buttons.append([InlineKeyboardButton(text="⏭ Отправить без фото", callback_data="suggest_skip_photo")])
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="suggest_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def place_navigation_keyboard(city: str, index: int, total: int) -> InlineKeyboardMarkup:
    prev_index = (index - 1) % total
    next_index = (index + 1) % total

    keyboard = []
    if total > 1:
        keyboard.append([
            InlineKeyboardButton(text="⬅️ Предыдущее", callback_data=f"place:{city}:{prev_index}"),
            InlineKeyboardButton(text="Следующее ➡️", callback_data=f"place:{city}:{next_index}"),
        ])

    keyboard.append([InlineKeyboardButton(text="➕ Предложить место", callback_data="suggest_start")])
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
    title = html.escape(clean_text(place.get("title", "Без названия")))
    desc = html.escape(clean_text(place.get("description", "")))
    addr = html.escape(clean_text(place.get("address", "Не указан")))

    header = f"📍 <b>{title}</b> ({city} • {index + 1}/{total})\n\n"
    footer = f"\n\n🗺 <b>Адрес:</b> {addr}"

    max_desc_len = 1000 - len(header) - len(footer)
    if len(desc) > max_desc_len:
        desc = desc[: max_desc_len - 3].rsplit(" ", 1)[0] + "..."

    return f"{header}{desc}{footer}"


# --- ОБРАБОТЧИКИ ПРОСМОТРА МЕСТ ---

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


# --- ОБРАБОТЧИКИ ПРЕДЛОЖЕНИЯ НОВОГО МЕСТА (FSM) ---

@router.callback_query(F.data == "suggest_start")
async def suggest_start_handler(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(SuggestPlaceState.choosing_city)
    await callback.message.answer(
        "Шаг 1 из 5. Выберите город, в котором находится место:",
        parse_mode="HTML",
        reply_markup=suggest_city_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "suggest_cancel")
async def suggest_cancel_handler(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer(
        "Добавление места отменено. Вы вернулись в главное меню:",
        reply_markup=main_keyboard(),
    )
    await callback.answer()


@router.callback_query(SuggestPlaceState.choosing_city, F.data.startswith("suggest_city:"))
async def suggest_city_chosen(callback: CallbackQuery, state: FSMContext):
    city = callback.data.split(":", 1)[1]
    await state.update_data(city=city)
    await state.set_state(SuggestPlaceState.entering_title)
    await callback.message.answer(
        f"Выбран город: {city}\n\nШаг 2 из 5. Введите название места (например, Сквер Сибирских кошек):",
        parse_mode="HTML",
        reply_markup=cancel_suggest_keyboard(),
    )
    await callback.answer()


@router.message(SuggestPlaceState.entering_title)
async def suggest_title_entered(message: Message, state: FSMContext):
    if not message.text:
        await message.answer(
            "Пожалуйста, отправьте название текстом.",
            reply_markup=cancel_suggest_keyboard(),
        )
        return
    await state.update_data(title=message.text.strip())
    await state.set_state(SuggestPlaceState.entering_description)
    await message.answer(
        "Шаг 3 из 5. Напишите описание этого места (что там интересного, когда открыто и т.д.):",
        parse_mode="HTML",
        reply_markup=cancel_suggest_keyboard(),
    )


@router.message(SuggestPlaceState.entering_description)
async def suggest_description_entered(message: Message, state: FSMContext):
    if not message.text:
        await message.answer(
            "Пожалуйста, отправьте описание текстом.",
            reply_markup=cancel_suggest_keyboard(),
        )
        return
    await state.update_data(description=message.text.strip())
    await state.set_state(SuggestPlaceState.entering_address)
    await message.answer(
        "Шаг 4 из 5. Укажите точный адрес места (улица, дом или координаты):",
        parse_mode="HTML",
        reply_markup=cancel_suggest_keyboard(),
    )


@router.message(SuggestPlaceState.entering_address)
async def suggest_address_entered(message: Message, state: FSMContext):
    if not message.text:
        await message.answer(
            "Пожалуйста, отправьте адрес текстом.",
            reply_markup=cancel_suggest_keyboard(),
        )
        return
    await state.update_data(address=message.text.strip())
    await state.set_state(SuggestPlaceState.uploading_photo)
    await message.answer(
        "Шаг 5 из 5. Отправьте фотографию этого места (как картинку из галереи или ссылкой на изображение), либо нажмите «Отправить без фото»:",
        parse_mode="HTML",
        reply_markup=cancel_suggest_keyboard(allow_skip_photo=True),
    )


@router.callback_query(SuggestPlaceState.uploading_photo, F.data == "suggest_skip_photo")
async def suggest_skip_photo_handler(callback: CallbackQuery, state: FSMContext):
    await callback.answer("Отправляю данные владельцу...")
    data = await state.get_data()
    data["from_username"] = callback.from_user.username or str(callback.from_user.id)
    success, status_msg = await send_place_to_owner(callback.bot, data, photo_bytes=None)
    await state.clear()
    if success:
        await callback.message.answer(f"✅ {status_msg}", reply_markup=main_keyboard())
    else:
        await callback.message.answer(f"❌ {status_msg}", reply_markup=main_keyboard())


@router.message(SuggestPlaceState.uploading_photo)
async def suggest_photo_received(message: Message, state: FSMContext, bot: Bot):
    photo_bytes = None
    image_url = ""
    if message.photo:
        largest_photo = message.photo[-1]
        buffer = io.BytesIO()
        await bot.download(largest_photo, destination=buffer)
        photo_bytes = buffer.getvalue()
    elif message.text and message.text.strip().startswith(("http://", "https://")):
        image_url = message.text.strip()
    else:
        await message.answer(
            "Пожалуйста, прикрепите фотографию как картинку, вставьте прямую ссылку (http/https) или нажмите «Отправить без фото».",
            reply_markup=cancel_suggest_keyboard(allow_skip_photo=True),
        )
        return

    wait_msg = await message.answer("⏳ Отправляю заявку владельцу бота...")
    await state.update_data(image_url=image_url)
    data = await state.get_data()
    data["from_username"] = message.from_user.username or str(message.from_user.id)
    success, status_msg = await send_place_to_owner(bot, data, photo_bytes=photo_bytes)
    await state.clear()
    await wait_msg.delete()

    if success:
        await message.answer(f"✅ {status_msg}", reply_markup=main_keyboard())
    else:
        await message.answer(f"❌ {status_msg}", reply_markup=main_keyboard())


# --- ОСТАЛЬНЫЕ ОБРАБОТЧИКИ ---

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
async def back_to_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer(
        "Добро пожаловать в бот ТюменьТур\n\nВыберите, что нужно, в меню ниже:",
        reply_markup=main_keyboard(),
    )
    await callback.answer()


@router.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()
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

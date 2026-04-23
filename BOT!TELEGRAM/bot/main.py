"""
main.py — точка входа Telegram-бота

Команды:
  /start  — приветствие и инструкция
  /stats  — статистика скачиваний пользователя
  /help   — справка

"""

import asyncio
import logging
import os

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import FSInputFile, Message

from db import get_user_stats, init_db, log_download
from downloader import find_and_download


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
API_URL   = os.getenv("API_INTERNAL_URL", "http://api:8000")
TG_LIMIT  = int(os.getenv("TG_SIZE_LIMIT", 52_428_800))   # 50 МБ по умолчанию

bot = Bot(token=BOT_TOKEN)
dp  = Dispatcher()


def _fmt_size(size_bytes: int) -> str:

    if size_bytes < 1024:
        return f"{size_bytes} Б"
    if size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} КБ"
    return f"{size_bytes / 1024 ** 2:.1f} МБ"


async def _upload_to_cloud(filepath: str, filename: str) -> str:

    async with httpx.AsyncClient(timeout=300) as client:
        with open(filepath, "rb") as f:
            resp = await client.post(
                f"{API_URL}/upload",
                files={"file": (filename, f, "application/octet-stream")},
            )
        resp.raise_for_status()
        return resp.json()["download_url"]




@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    name = message.from_user.first_name or "друг"
    await message.answer(
        f"👋 Привет, <b>{name}</b>!\n\n"
        "Я умею находить и скачивать файлы по ссылкам.\n\n"
        "<b>Как пользоваться:</b>\n"
        "Просто отправь мне ссылку на страницу с файлом "
        "(или прямую ссылку на файл) — остальное сделаю сам.\n\n"
        f"📦 <b>До {_fmt_size(TG_LIMIT)}</b> — пришлю прямо в чат\n"
        f"☁️ <b>Больше {_fmt_size(TG_LIMIT)}</b> — загружу в облако и дам ссылку\n\n"
        "➡️ <code>/help</code> — справка  |  <code>/stats</code> — твоя статистика",
        parse_mode="HTML",
    )


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>📖 Справка</b>\n\n"
        "Отправь ссылку — я найду файл одним из способов:\n"
        "• Прямая ссылка на файл (https://site.com/file.pdf)\n"
        "• Страница с кнопкой скачивания (ищу тег &lt;a download&gt;)\n"
        "• Страница, где есть ссылки с файловыми расширениями\n\n"
        "<b>⚠️ Ограничения:</b>\n"
        "• Некоторые сайты блокируют автоматическое скачивание\n"
        "• Страницы за авторизацией недоступны\n"
        "• Максимальный размер в облаке ограничен диском сервера",
        parse_mode="HTML",
    )


@dp.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    stats = await get_user_stats(message.from_user.id)
    await message.answer(
        f"📊 <b>Твоя статистика</b>\n\n"
        f"Скачано файлов: <b>{stats['total']}</b>\n"
        f"Суммарный объём: <b>{_fmt_size(stats['total_bytes'])}</b>",
        parse_mode="HTML",
    )




@dp.message(F.text.regexp(r"https?://\S+"))
async def handle_url(message: Message) -> None:

    import re
    match = re.search(r"https?://\S+", message.text)
    url = match.group(0).rstrip(".,;!?)")
    status_msg = await message.answer("🔍 Открываю страницу, ищу файл...")

    filepath = None
    try:

        result = await find_and_download(url)

        if result is None:
            await status_msg.edit_text(
                "❌ Не удалось найти файл для скачивания.\n\n"
                "Убедись, что на странице есть прямая ссылка на файл, "
                "или попробуй скопировать прямую ссылку на скачивание."
            )
            return

        filepath, filename, size = result

        await status_msg.edit_text(
            f"⬇️ Файл найден: <b>{filename}</b> ({_fmt_size(size)})\nОтправляю...",
            parse_mode="HTML",
        )


        if size <= TG_LIMIT:

            await message.answer_document(
                FSInputFile(filepath, filename=filename),
                caption=f"✅ <b>{filename}</b>\n📦 {_fmt_size(size)}",
                parse_mode="HTML",
            )
            await log_download(
                user_id=message.from_user.id,
                username=message.from_user.username,
                source_url=url,
                filename=filename,
                file_size=size,
                delivered="telegram",
            )
            await status_msg.delete()

        else:

            await status_msg.edit_text(
                f"☁️ Файл слишком большой для Telegram ({_fmt_size(size)})\n"
                "Загружаю в облачное хранилище..."
            )
            cloud_url = await _upload_to_cloud(filepath, filename)

            await message.answer(
                f"☁️ <b>Файл загружен в облако</b>\n\n"
                f"📄 <b>{filename}</b>\n"
                f"📦 Размер: {_fmt_size(size)}\n\n"
                f"📥 <a href='{cloud_url}'>Скачать файл</a>",
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            await log_download(
                user_id=message.from_user.id,
                username=message.from_user.username,
                source_url=url,
                filename=filename,
                file_size=size,
                delivered="cloud",
                download_url=cloud_url,
            )
            await status_msg.delete()

    except Exception as e:
        logger.exception(f"Ошибка при обработке {url}: {e}")
        await status_msg.edit_text(
            f"⚠️ <b>Ошибка:</b> {str(e)[:300]}\n\n"
            "Попробуй другую ссылку или прямую ссылку на файл.",
            parse_mode="HTML",
        )
    finally:

        if filepath and os.path.exists(filepath):
            os.remove(filepath)
            logger.info(f"Временный файл удалён: {filepath}")


@dp.message()
async def handle_other(message: Message) -> None:

    await message.answer(
        "Отправь мне ссылку (http/https) — найду и скачаю файл 🔗\n"
        "Напиши /help если нужна справка."
    )



async def main() -> None:
    logger.info("🚀 Бот запускается...")
    await init_db()
    logger.info("✅ БД готова, начинаем polling...")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())

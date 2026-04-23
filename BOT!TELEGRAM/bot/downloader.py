

import os
import mimetypes
import logging
from urllib.parse import urljoin, urlparse, unquote

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


DOWNLOAD_DIR = "/tmp/bot_downloads"


FILE_EXTENSIONS = {
    # Документы
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods",
    # Архивы
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz",
    # Медиа
    ".mp3", ".mp4", ".avi", ".mkv", ".mov", ".flac", ".wav", ".m4a",
    # Изображения
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".tiff",
    # Данные
    ".txt", ".csv", ".json", ".xml", ".sql", ".db", ".sqlite",
    # Исполняемые
    ".exe", ".dmg", ".apk", ".deb", ".rpm", ".msi", ".sh",
    # Прочее
    ".iso", ".torrent", ".epub", ".fb2",
}


BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


async def find_and_download(url: str) -> tuple[str, str, int] | None:

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, read=120.0),  # 30с на соединение, 120с на чтение
        headers=BROWSER_HEADERS,
    ) as client:


        try:
            head_resp = await client.head(url)
            content_type = head_resp.headers.get("content-type", "")

            if _is_downloadable(content_type, str(head_resp.url)):
                logger.info(f"Прямая ссылка на файл: {url}")
                return await _download_file(client, str(head_resp.url))

        except Exception as e:
            logger.warning(f"HEAD-запрос не удался: {e}, пробуем GET...")


        try:
            page_resp = await client.get(url)
            page_resp.raise_for_status()
        except httpx.HTTPError as e:
            raise RuntimeError(f"Не могу открыть страницу: {e}")

        soup = BeautifulSoup(page_resp.text, "lxml")
        download_url = _find_download_link(soup, str(page_resp.url))

        if not download_url:
            logger.info("Ссылок на файлы не найдено")
            return None

        logger.info(f"Найдена ссылка на файл: {download_url}")
        return await _download_file(client, download_url)


def _is_downloadable(content_type: str, url: str) -> bool:

    is_html = any(t in content_type for t in ["text/html", "application/xhtml", "text/xml"])
    has_file_ext = any(urlparse(url).path.lower().endswith(ext) for ext in FILE_EXTENSIONS)
    return not is_html or has_file_ext


def _find_download_link(soup: BeautifulSoup, base_url: str) -> str | None:


    for tag in soup.find_all("a", attrs={"download": True}):
        href = tag.get("href", "")
        if href:
            return urljoin(base_url, href)


    for tag in soup.find_all("a", href=True):
        href = tag["href"]
        full_url = urljoin(base_url, href)
        path = urlparse(full_url).path.lower()
        if any(path.endswith(ext) for ext in FILE_EXTENSIONS):
            return full_url

    download_keywords = {"download", "скачать", "загрузить", "get file", "télécharger"}
    for tag in soup.find_all("a", href=True):
        text = tag.get_text(strip=True).lower()
        if any(kw in text for kw in download_keywords):
            href = tag["href"]
            if href and not href.startswith("#"):
                return urljoin(base_url, href)

    return None


async def _download_file(client: httpx.AsyncClient, url: str) -> tuple[str, str, int]:

    resp = await client.get(url)
    resp.raise_for_status()

    filename = _get_filename(resp, url)
    filepath = os.path.join(DOWNLOAD_DIR, filename)


    if os.path.exists(filepath):
        base, ext = os.path.splitext(filename)
        import time
        filename = f"{base}_{int(time.time())}{ext}"
        filepath = os.path.join(DOWNLOAD_DIR, filename)

    with open(filepath, "wb") as f:
        f.write(resp.content)

    size = os.path.getsize(filepath)
    logger.info(f"Скачан файл: {filename} ({size} байт)")
    return filepath, filename, size


def _get_filename(resp: httpx.Response, url: str) -> str:



    cd = resp.headers.get("content-disposition", "")
    if "filename=" in cd:
        part = cd.split("filename=")[-1].strip().strip('"').strip("'")

        part = part.split("filename*=")[-1]
        if part.startswith("UTF-8''"):
            part = unquote(part[7:])
        if part:
            return _safe_filename(part)


    path = unquote(urlparse(url).path)
    name = path.rstrip("/").split("/")[-1]
    if name and "." in name:
        return _safe_filename(name)


    ct = resp.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
    ext = mimetypes.guess_extension(ct) or ".bin"
    return f"file{ext}"


def _safe_filename(name: str) -> str:

    keep = set(" .-_()[]{}абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВ"
               "ГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯABCDEFGHIJKLMNOPQRSTU"
               "vwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
    safe = "".join(c if c in keep else "_" for c in name)
    return safe[:200]

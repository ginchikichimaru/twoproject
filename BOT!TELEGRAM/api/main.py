"""


Эндпоинты:
  POST /upload            — загрузить файл, получить ссылку
  GET  /download/{id}     — скачать файл по ID
  GET  /files             — список всех файлов (для администрирования)
  DELETE /files/{id}      — удалить файл
  GET  /health            — healthcheck для Docker
  GET  /storage/info      — инфо о занятом месте

Файлы хранятся в /storage (Docker volume, переживает перезапуск).
Метаданные — в JSON-индексе рядом.
"""

import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import aiofiles
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

STORAGE_DIR = Path("/storage")
INDEX_PATH  = STORAGE_DIR / "index.json"
BASE_URL    = os.getenv("BASE_URL", "http://localhost:8000")

# Максимальный размер загружаемого файла (в байтах). 0 = без ограничений
MAX_UPLOAD_SIZE = int(os.getenv("MAX_UPLOAD_BYTES", 0))

STORAGE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="📦 File Storage API",
    description="Облачное хранилище для Telegram File Bot",
    version="1.0.0",
)




def _load_index() -> dict:
    if INDEX_PATH.exists():
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_index(index: dict) -> None:
    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)



@app.post("/upload", summary="Загрузить файл")
async def upload_file(file: UploadFile = File(...)):

    content = await file.read()
    size = len(content)


    if MAX_UPLOAD_SIZE and size > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"Файл слишком большой: {size} байт (лимит: {MAX_UPLOAD_SIZE})"
        )

    file_id   = str(uuid.uuid4())
    filename  = file.filename or f"file_{file_id}"
    save_path = STORAGE_DIR / file_id

    async with aiofiles.open(save_path, "wb") as f:
        await f.write(content)


    index = _load_index()
    index[file_id] = {
        "filename":     filename,
        "size":         size,
        "content_type": file.content_type or "application/octet-stream",
        "uploaded_at":  datetime.utcnow().isoformat(),
    }
    _save_index(index)

    download_url = f"{BASE_URL}/download/{file_id}"

    return {
        "file_id":      file_id,
        "filename":     filename,
        "size":         size,
        "download_url": download_url,
    }


@app.get("/download/{file_id}", summary="Скачать файл")
async def download_file(file_id: str):

    index = _load_index()
    if file_id not in index:
        raise HTTPException(status_code=404, detail="Файл не найден")

    file_path = STORAGE_DIR / file_id
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Файл отсутствует на диске")

    meta = index[file_id]
    return FileResponse(
        path=file_path,
        filename=meta["filename"],
        media_type=meta.get("content_type", "application/octet-stream"),
    )


@app.get("/files", summary="Список файлов")
async def list_files():

    return _load_index()


@app.delete("/files/{file_id}", summary="Удалить файл")
async def delete_file(file_id: str):

    index = _load_index()
    if file_id not in index:
        raise HTTPException(status_code=404, detail="Файл не найден")

    file_path = STORAGE_DIR / file_id
    if file_path.exists():
        file_path.unlink()

    del index[file_id]
    _save_index(index)

    return {"deleted": file_id}


@app.get("/storage/info", summary="Информация о хранилище")
async def storage_info():

    usage = shutil.disk_usage(STORAGE_DIR)
    index = _load_index()
    total_files_size = sum(v["size"] for v in index.values())

    return {
        "files_count":       len(index),
        "files_total_bytes": total_files_size,
        "disk_used_bytes":   usage.used,
        "disk_free_bytes":   usage.free,
        "disk_total_bytes":  usage.total,
    }


@app.get("/health", summary="Healthcheck")
async def health():
    """Используется Docker для проверки, что сервис живой"""
    return {"status": "ok", "storage": str(STORAGE_DIR)}

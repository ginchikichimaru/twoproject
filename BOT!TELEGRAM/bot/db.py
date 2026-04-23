

import os
import logging
import asyncpg

logger = logging.getLogger(__name__)

_pool: asyncpg.Pool | None = None


async def get_pool() -> asyncpg.Pool:

    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            dsn=os.environ["DATABASE_URL"],
            min_size=2,
            max_size=10,
        )
    return _pool


async def init_db() -> None:

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS downloads (
                id          SERIAL PRIMARY KEY,
                user_id     BIGINT      NOT NULL,
                username    TEXT,
                source_url  TEXT        NOT NULL,
                filename    TEXT,
                file_size   BIGINT,
                delivered   TEXT        NOT NULL DEFAULT 'telegram',
                -- 'telegram' = отправлен напрямую
                -- 'cloud'    = загружен в наше хранилище
                download_url TEXT,
                created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );

            -- Индекс для быстрого поиска по пользователю
            CREATE INDEX IF NOT EXISTS idx_downloads_user_id ON downloads(user_id);
        """)
    logger.info("✅ База данных инициализирована")


async def log_download(
    user_id: int,
    username: str | None,
    source_url: str,
    filename: str,
    file_size: int,
    delivered: str = "telegram",
    download_url: str | None = None,
) -> None:

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO downloads
                (user_id, username, source_url, filename, file_size, delivered, download_url)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            """,
            user_id, username, source_url, filename, file_size, delivered, download_url,
        )


async def get_user_stats(user_id: int) -> dict:

    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                COUNT(*)              AS total,
                COALESCE(SUM(file_size), 0) AS total_bytes
            FROM downloads
            WHERE user_id = $1
            """,
            user_id,
        )
        return dict(row) if row else {"total": 0, "total_bytes": 0}

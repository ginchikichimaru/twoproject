FROM python:3.12-slim

# Устанавливаем системные зависимости (нужны для httpx и lxml)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Временная папка для скачанных файлов
RUN mkdir -p /tmp/bot_downloads

CMD ["python", "main.py"]

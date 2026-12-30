FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8765 \
    HOST=0.0.0.0 \
    DOWNLOADS_DIR=/app/downloads \
    MAX_FILE_AGE_HOURS=24 \
    MAX_CONCURRENT_JOBS=2

# Instalar ffmpeg y yt-dlp actualizado
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --upgrade yt-dlp

WORKDIR /app

COPY server.py ./
COPY public ./public

RUN mkdir -p /app/downloads

EXPOSE 8765

CMD ["python", "server.py"]

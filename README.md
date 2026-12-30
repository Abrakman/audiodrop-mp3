# AudioDrop — YouTube a MP3

Aplicación web con diseño de estudio para pegar una dirección de YouTube y descargar automáticamente su audio en **MP3**.

## Características

- **Descarga automática al pegar:** al pegar o arrastrar un enlace válido de YouTube, se analiza, descarga, convierte a MP3 y lanza la descarga en tu navegador automáticamente.
- **Calidad configurable:** `320`, `256`, `192` o `128 kbps`.
- **Metadatos ID3 y carátula:** incrusta título, artista y miniatura en el archivo MP3.
- **Progreso en tiempo real (SSE):** porcentaje, velocidad, tiempo restante y etapas visibles (`Analizando → Descargando → Convirtiendo MP3 → Listo`).
- **Biblioteca integrada:** historial con búsqueda, reproductor de audio integrado, re-descarga y borrado.
- **Lista para la nube 24/7:** incluye `Dockerfile`, `render.yaml` y `railway.json`.

---

## Uso local

### Opción 1 — Doble clic (Windows)
Ejecuta [`iniciar.bat`](iniciar.bat). Se abrirá automáticamente tu navegador en `http://127.0.0.1:8765`.

### Opción 2 — Terminal
```powershell
python server.py
```

---

## Despliegue permanente en la nube (24/7)

El proyecto necesita un servidor con `ffmpeg` y `yt-dlp`, por lo que usa **Docker**. Ya está preparado para desplegarse en minutos en **Render** o **Railway**:

### Render (recomendado, URL HTTPS permanente)
1. Sube esta carpeta a un repositorio de GitHub (por ejemplo `audiodrop-mp3`).
2. Entra en https://render.com → **New +** → **Blueprint** (o **Web Service**).
3. Conecta tu repositorio de GitHub. Render detectará automáticamente `render.yaml` y `Dockerfile`.
4. Pulsa **Apply / Deploy**. Al terminar tendrás una URL pública permanente tipo `https://audiodrop-mp3.onrender.com`.

### Railway
1. Sube esta carpeta a GitHub.
2. En https://railway.app → **New Project** → **Deploy from GitHub repo**.
3. Railway detectará `Dockerfile` y `railway.json` automáticamente.
4. En **Settings → Networking**, pulsa **Generate Domain** para obtener tu URL HTTPS permanente.

### Variables de entorno opcionales
| Variable | Por defecto | Descripción |
|---|---|---|
| `PORT` | `8765` | Puerto HTTP (lo asigna automáticamente Render/Railway) |
| `MAX_FILE_AGE_HOURS` | `24` | Horas antes de limpiar MP3 antiguos del disco del servidor |
| `MAX_CONCURRENT_JOBS` | `2` | Máximo de descargas simultáneas |
| `YTDLP_COOKIES_B64` | *(vacío)* | Opcional: `cookies.txt` de YouTube en Base64 si alguna vez YouTube bloquea la IP del servidor cloud |

> **Nota sobre IPs en la nube:** YouTube ocasionalmente limita IPs de centros de datos. Si alguna vez ves un error tipo *"Sign in to confirm you're not a bot"*, basta con añadir la variable `YTDLP_COOKIES_B64` en Render/Railway sin tocar el código.

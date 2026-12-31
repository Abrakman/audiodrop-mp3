"""
AudioDrop — Backend local para descargar audio MP3 desde YouTube.
Usa yt-dlp y ffmpeg instalados en el sistema, sin dependencias externas de Python.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
DOWNLOADS_DIR = Path(os.environ.get("DOWNLOADS_DIR", str(BASE_DIR / "downloads"))).resolve()
HISTORY_FILE = DOWNLOADS_DIR / ".history.json"
MAX_CONCURRENT_JOBS = max(1, int(os.environ.get("MAX_CONCURRENT_JOBS", "2")))
MAX_FILE_AGE_HOURS = max(0, int(os.environ.get("MAX_FILE_AGE_HOURS", "24")))
COOKIES_FILE_ENV = os.environ.get("YTDLP_COOKIES_FILE", "").strip()
COOKIES_B64_ENV = os.environ.get("YTDLP_COOKIES_B64", "").strip()

DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
COOKIES_CACHE_PATH: Path | None = None
if COOKIES_FILE_ENV and Path(COOKIES_FILE_ENV).is_file():
    COOKIES_CACHE_PATH = Path(COOKIES_FILE_ENV)
elif COOKIES_B64_ENV:
    try:
        decoded = base64.b64decode(COOKIES_B64_ENV)
        tmp_cookie = DOWNLOADS_DIR / ".yt_cookies.txt"
        tmp_cookie.write_bytes(decoded)
        COOKIES_CACHE_PATH = tmp_cookie
    except Exception:
        COOKIES_CACHE_PATH = None

FIXED_BITRATE = "128"
ALLOWED_BITRATES = {"128"}
YOUTUBE_URL_RE = re.compile(
    r"^https?://(www\.|m\.|music\.)?(youtube\.com/(watch\?[^\s]*v=[\w-]{6,}|shorts/[\w-]{6,}|live/[\w-]{6,}|embed/[\w-]{6,})|youtu\.be/[\w-]{6,})([^\s]*)?$",
    re.IGNORECASE,
)

jobs_lock = threading.Lock()
history_lock = threading.Lock()
jobs: dict[str, dict[str, Any]] = {}


def find_tool(name: str) -> str | None:
    """Locate CLI tool in PATH."""
    return shutil.which(name)


def get_tool_version(cmd: str, args: list[str]) -> str | None:
    try:
        res = subprocess.run(
            [cmd, *args],
            capture_output=True,
            text=True,
            timeout=5,
            encoding="utf-8",
            errors="replace",
        )
        line = (res.stdout or res.stderr or "").strip().splitlines()
        return line[0] if line else "disponible"
    except Exception:
        return None


def is_valid_youtube_url(url: str) -> bool:
    return bool(YOUTUBE_URL_RE.match((url or "").strip()))


def sanitize_filename(name: str, max_len: int = 120) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    if not cleaned:
        cleaned = "audio"
    return cleaned[:max_len].strip()


def format_duration(seconds: int | float | None) -> str:
    if seconds is None:
        return "--:--"
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def load_history() -> list[dict[str, Any]]:
    with history_lock:
        if not HISTORY_FILE.exists():
            return []
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                return []
        except Exception:
            return []
        # Keep only entries whose file still exists
        valid = []
        for item in data:
            filename = item.get("filename")
            if filename and (DOWNLOADS_DIR / filename).is_file():
                item["size_bytes"] = (DOWNLOADS_DIR / filename).stat().st_size
                valid.append(item)
        if len(valid) != len(data):
            HISTORY_FILE.write_text(
                json.dumps(valid, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return valid


def save_history_entry(entry: dict[str, Any]) -> None:
    with history_lock:
        entries = []
        if HISTORY_FILE.exists():
            try:
                loaded = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    entries = loaded
            except Exception:
                entries = []
        # Remove duplicates of the same filename
        entries = [e for e in entries if e.get("filename") != entry.get("filename")]
        entries.insert(0, entry)
        HISTORY_FILE.write_text(
            json.dumps(entries[:100], ensure_ascii=False, indent=2), encoding="utf-8"
        )


def delete_history_entry(filename: str) -> bool:
    safe_name = os.path.basename(filename)
    if not safe_name or safe_name != filename or safe_name.startswith("."):
        return False
    target = (DOWNLOADS_DIR / safe_name).resolve()
    if target.parent != DOWNLOADS_DIR.resolve():
        return False
    deleted = False
    if target.is_file():
        target.unlink()
        deleted = True
    with history_lock:
        if HISTORY_FILE.exists():
            try:
                entries = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                new_entries = [e for e in entries if e.get("filename") != safe_name]
                HISTORY_FILE.write_text(
                    json.dumps(new_entries, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
    return deleted


def update_job(job_id: str, **fields: Any) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if job is not None:
            job.update(fields)
            job["updated_at"] = time.time()


def get_job(job_id: str) -> dict[str, Any] | None:
    with jobs_lock:
        job = jobs.get(job_id)
        return dict(job) if job is not None else None


def ytdlp_cookie_args() -> list[str]:
    if COOKIES_CACHE_PATH and COOKIES_CACHE_PATH.is_file():
        return ["--cookies", str(COOKIES_CACHE_PATH)]
    return []


def cleanup_old_downloads() -> None:
    """Remove MP3 files older than MAX_FILE_AGE_HOURS to protect cloud disk space."""
    if MAX_FILE_AGE_HOURS <= 0:
        return
    cutoff = time.time() - (MAX_FILE_AGE_HOURS * 3600)
    removed = set()
    for p in DOWNLOADS_DIR.glob("*.mp3"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink(missing_ok=True)
                removed.add(p.name)
        except OSError:
            continue
    if removed:
        with history_lock:
            if HISTORY_FILE.exists():
                try:
                    entries = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                    entries = [e for e in entries if e.get("filename") not in removed]
                    HISTORY_FILE.write_text(
                        json.dumps(entries, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                except Exception:
                    pass


def active_job_count() -> int:
    with jobs_lock:
        return sum(
            1
            for j in jobs.values()
            if j.get("status") in ("queued", "resolving", "downloading", "converting")
        )


def fetch_video_info(url: str) -> dict[str, Any]:
    yt_dlp = find_tool("yt-dlp")
    if not yt_dlp:
        raise RuntimeError("No se encontró yt-dlp instalado en el sistema.")

    cmd = [
        yt_dlp,
        "--dump-json",
        "--no-playlist",
        "--no-warnings",
        "--skip-download",
        *ytdlp_cookie_args(),
        url,
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Error al consultar el vídeo.").strip()
        raise RuntimeError(err.splitlines()[-1] if err else "Error desconocido.")

    data = json.loads(res.stdout)
    return {
        "id": data.get("id", ""),
        "title": data.get("title") or "Sin título",
        "uploader": data.get("uploader") or data.get("channel") or "Desconocido",
        "duration": data.get("duration"),
        "duration_text": format_duration(data.get("duration")),
        "thumbnail": data.get("thumbnail") or "",
        "view_count": data.get("view_count"),
        "webpage_url": data.get("webpage_url") or url,
    }


def make_unique_filename(base_name: str, ext: str = ".mp3") -> str:
    candidate = f"{base_name}{ext}"
    if not (DOWNLOADS_DIR / candidate).exists():
        return candidate
    idx = 2
    while (DOWNLOADS_DIR / f"{base_name} ({idx}){ext}").exists():
        idx += 1
    return f"{base_name} ({idx}){ext}"


def run_download_job(
    job_id: str,
    url: str,
    bitrate: str,
    embed_metadata: bool,
    embed_thumbnail: bool,
) -> None:
    yt_dlp = find_tool("yt-dlp")
    ffmpeg = find_tool("ffmpeg")
    if not yt_dlp:
        update_job(job_id, status="error", error="yt-dlp no está instalado.")
        return
    if not ffmpeg:
        update_job(job_id, status="error", error="ffmpeg no está instalado.")
        return

    try:
        update_job(
            job_id,
            status="resolving",
            message="Obteniendo información del vídeo...",
            progress=4,
        )
        info = fetch_video_info(url)
        safe_title = sanitize_filename(info["title"])
        final_filename = make_unique_filename(safe_title, ".mp3")
        stem = final_filename[:-4]
        output_template = str(DOWNLOADS_DIR / f"{stem}.%(ext)s")

        update_job(
            job_id,
            status="downloading",
            title=info["title"],
            uploader=info["uploader"],
            duration_text=info["duration_text"],
            thumbnail=info["thumbnail"],
            message="Descargando pista de audio...",
            progress=8,
        )

        cmd = [
            yt_dlp,
            "--no-playlist",
            "--newline",
            "--no-warnings",
            "--force-overwrites",
            "-f",
            "bestaudio/best",
            "-x",
            "--audio-format",
            "mp3",
            "--audio-quality",
            f"{FIXED_BITRATE}K",
            "--postprocessor-args",
            "ExtractAudio:-threads 0 -compression_level 5",
            "--ffmpeg-location",
            str(Path(ffmpeg).parent),
            "--progress-template",
            "download:PROG|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
            "-o",
            output_template,
            *ytdlp_cookie_args(),
        ]
        if embed_metadata:
            cmd.append("--embed-metadata")
        if embed_thumbnail:
            cmd.append("--embed-thumbnail")
            cmd.append("--convert-thumbnails")
            cmd.append("jpg")
        cmd.append(url)

        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )

        duration_sec = float(info.get("duration") or 0)
        estimated_mp3_bytes = duration_sec * (int(FIXED_BITRATE) * 1000 / 8.0) if duration_sec > 0 else 0
        final_mp3_path = DOWNLOADS_DIR / final_filename
        converting_flag = threading.Event()
        stop_monitor = threading.Event()

        def monitor_conversion() -> None:
            started_at = 0.0
            while not stop_monitor.is_set():
                if converting_flag.is_set():
                    if started_at == 0.0:
                        started_at = time.time()
                    try:
                        cur_size = final_mp3_path.stat().st_size if final_mp3_path.is_file() else 0
                    except OSError:
                        cur_size = 0
                    cur_mb = cur_size / (1024 * 1024)
                    elapsed = max(0.1, time.time() - started_at)
                    speed_mb = cur_mb / elapsed
                    if estimated_mp3_bytes > 0 and cur_size > 0:
                        est_mb = estimated_mp3_bytes / (1024 * 1024)
                        ratio = min(0.99, cur_size / estimated_mp3_bytes)
                        prog = round(86 + ratio * 9.5, 1)
                        rem_mb = max(0.0, est_mb - cur_mb)
                        eta_s = int(rem_mb / speed_mb) if speed_mb > 0.05 else 0
                        eta_txt = format_duration(eta_s) if eta_s > 0 else ""
                        update_job(
                            job_id,
                            status="converting",
                            progress=prog,
                            speed=f"{speed_mb:.1f} MB/s" if speed_mb > 0.05 else "",
                            eta=eta_txt,
                            message=f"Convirtiendo a MP3 ({FIXED_BITRATE} kbps) · {cur_mb:.1f} / {est_mb:.1f} MB",
                        )
                    elif cur_size > 0:
                        update_job(
                            job_id,
                            status="converting",
                            progress=90,
                            speed=f"{speed_mb:.1f} MB/s" if speed_mb > 0.05 else "",
                            message=f"Convirtiendo a MP3 ({FIXED_BITRATE} kbps) · {cur_mb:.1f} MB",
                        )
                stop_monitor.wait(1.0)

        monitor_thread = threading.Thread(target=monitor_conversion, daemon=True)
        monitor_thread.start()

        last_error_line = ""
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("PROG|"):
                    parts = line.split("|")
                    pct_str = parts[1].strip().replace("%", "") if len(parts) > 1 else ""
                    speed_str = parts[2].strip() if len(parts) > 2 else ""
                    eta_str = parts[3].strip() if len(parts) > 3 else ""
                    try:
                        pct = float(pct_str)
                    except ValueError:
                        pct = None
                    scaled = 8 + (pct * 0.77) if pct is not None else None
                    fields: dict[str, Any] = {
                        "status": "downloading",
                        "speed": speed_str if speed_str and speed_str != "NA" else "",
                        "eta": eta_str if eta_str and eta_str != "NA" else "",
                        "message": "Descargando audio...",
                    }
                    if scaled is not None:
                        fields["progress"] = round(min(max(scaled, 8), 85), 1)
                    update_job(job_id, **fields)
                elif "[ExtractAudio]" in line or ("Destination:" in line and line.endswith(".mp3")):
                    converting_flag.set()
                    update_job(
                        job_id,
                        status="converting",
                        progress=86,
                        speed="",
                        eta="",
                        message=f"Convirtiendo a MP3 ({FIXED_BITRATE} kbps)...",
                    )
                elif "[EmbedThumbnail]" in line or "[Metadata]" in line:
                    converting_flag.clear()
                    update_job(
                        job_id,
                        status="converting",
                        progress=97,
                        speed="",
                        eta="",
                        message="Añadiendo carátula y metadatos ID3...",
                    )
                elif line.startswith("ERROR:"):
                    last_error_line = line.removeprefix("ERROR:").strip()

            return_code = proc.wait()
        finally:
            stop_monitor.set()
            monitor_thread.join(timeout=2.0)
        if return_code != 0:
            raise RuntimeError(
                last_error_line or f"yt-dlp finalizó con código {return_code}."
            )

        final_path = DOWNLOADS_DIR / final_filename
        if not final_path.is_file():
            raise RuntimeError("No se encontró el archivo MP3 generado.")

        size_bytes = final_path.stat().st_size
        entry = {
            "id": job_id,
            "filename": final_filename,
            "title": info["title"],
            "uploader": info["uploader"],
            "duration_text": info["duration_text"],
            "thumbnail": info["thumbnail"],
            "bitrate": bitrate,
            "size_bytes": size_bytes,
            "source_url": url,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        save_history_entry(entry)

        update_job(
            job_id,
            status="done",
            progress=100,
            speed="",
            eta="",
            filename=final_filename,
            size_bytes=size_bytes,
            download_url=f"/api/jobs/{job_id}/file",
            stream_url=f"/api/files/{urllib.parse.quote(final_filename)}",
            message="¡Listo! Descargando archivo MP3...",
            entry=entry,
        )
    except Exception as exc:
        update_job(
            job_id,
            status="error",
            message="Error al procesar el enlace.",
            error=str(exc),
        )


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Clean concise server logs
        print(f"[{self.log_date_time_string()}] {format % args}", flush=True)

    def send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(raw)

    def read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0 or length > 1024 * 64:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            yt_dlp = find_tool("yt-dlp")
            ffmpeg = find_tool("ffmpeg")
            self.send_json(
                {
                    "ok": bool(yt_dlp and ffmpeg),
                    "yt_dlp": get_tool_version(yt_dlp, ["--version"]) if yt_dlp else None,
                    "ffmpeg": get_tool_version(ffmpeg, ["-version"]) if ffmpeg else None,
                    "downloads_dir": str(DOWNLOADS_DIR),
                }
            )
            return

        if path == "/api/history":
            self.send_json({"items": load_history()})
            return

        m_events = re.fullmatch(r"/api/jobs/([\w-]+)/events", path)
        if m_events:
            self.handle_job_events(m_events.group(1))
            return

        m_file = re.fullmatch(r"/api/jobs/([\w-]+)/file", path)
        if m_file:
            job = get_job(m_file.group(1))
            if not job or job.get("status") != "done" or not job.get("filename"):
                self.send_json({"error": "Archivo no disponible."}, status=404)
                return
            self.serve_mp3(job["filename"], as_attachment=True)
            return

        m_job = re.fullmatch(r"/api/jobs/([\w-]+)", path)
        if m_job:
            job = get_job(m_job.group(1))
            if not job:
                self.send_json({"error": "Tarea no encontrada."}, status=404)
                return
            self.send_json(job)
            return

        m_stream = re.fullmatch(r"/api/files/(.+)", path)
        if m_stream:
            filename = urllib.parse.unquote(m_stream.group(1))
            qs = urllib.parse.parse_qs(parsed.query)
            as_attachment = qs.get("download", ["0"])[0] == "1"
            self.serve_mp3(filename, as_attachment=as_attachment)
            return

        self.serve_static(path)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/info":
            try:
                body = self.read_json_body()
                url = str(body.get("url", "")).strip()
                if not is_valid_youtube_url(url):
                    self.send_json(
                        {"error": "Introduce una dirección válida de YouTube."},
                        status=400,
                    )
                    return
                info = fetch_video_info(url)
                self.send_json(info)
            except Exception as exc:
                self.send_json({"error": str(exc)}, status=500)
            return

        if path == "/api/jobs":
            try:
                body = self.read_json_body()
                url = str(body.get("url", "")).strip()
                if not is_valid_youtube_url(url):
                    self.send_json(
                        {"error": "Introduce una dirección válida de YouTube."},
                        status=400,
                    )
                    return
                if active_job_count() >= MAX_CONCURRENT_JOBS:
                    self.send_json(
                        {
                            "error": "El servidor está procesando varias descargas a la vez. Inténtalo de nuevo en unos segundos."
                        },
                        status=429,
                    )
                    return

                cleanup_old_downloads()

                bitrate = FIXED_BITRATE
                embed_metadata = bool(body.get("embed_metadata", True))
                embed_thumbnail = bool(body.get("embed_thumbnail", True))

                job_id = uuid.uuid4().hex[:12]
                job = {
                    "id": job_id,
                    "url": url,
                    "bitrate": bitrate,
                    "status": "queued",
                    "progress": 2,
                    "message": "Preparando descarga...",
                    "title": "",
                    "uploader": "",
                    "duration_text": "",
                    "thumbnail": "",
                    "speed": "",
                    "eta": "",
                    "error": "",
                    "filename": "",
                    "size_bytes": 0,
                    "download_url": "",
                    "created_at": time.time(),
                    "updated_at": time.time(),
                }
                with jobs_lock:
                    jobs[job_id] = job

                thread = threading.Thread(
                    target=run_download_job,
                    args=(job_id, url, bitrate, embed_metadata, embed_thumbnail),
                    daemon=True,
                )
                thread.start()
                self.send_json(job, status=201)
            except Exception as exc:
                self.send_json({"error": str(exc)}, status=500)
            return

        if path == "/api/open-folder":
            try:
                if os.name == "nt":
                    os.startfile(str(DOWNLOADS_DIR))
                    self.send_json({"ok": True, "path": str(DOWNLOADS_DIR)})
                else:
                    self.send_json(
                        {
                            "ok": False,
                            "error": "La carpeta local solo se puede abrir en Windows.",
                        },
                        status=400,
                    )
            except Exception as exc:
                self.send_json({"error": str(exc)}, status=500)
            return

        self.send_json({"error": "Ruta no encontrada."}, status=404)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        m_del = re.fullmatch(r"/api/history/(.+)", parsed.path)
        if m_del:
            filename = urllib.parse.unquote(m_del.group(1))
            ok = delete_history_entry(filename)
            if ok:
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "No se pudo eliminar el archivo."}, status=404)
            return
        self.send_json({"error": "Ruta no encontrada."}, status=404)

    def handle_job_events(self, job_id: str) -> None:
        if get_job(job_id) is None:
            self.send_json({"error": "Tarea no encontrada."}, status=404)
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        last_payload = ""
        last_ping = time.time()
        try:
            while True:
                job = get_job(job_id)
                if job is None:
                    break
                payload = json.dumps(job, ensure_ascii=False)
                if payload != last_payload:
                    self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    last_payload = payload
                    last_ping = time.time()
                elif time.time() - last_ping >= 2.0:
                    # Keep-alive heartbeat so reverse proxies (localhost.run, etc.) never drop the SSE stream
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last_ping = time.time()
                if job["status"] in ("done", "error"):
                    break
                time.sleep(0.35)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def serve_mp3(self, filename: str, as_attachment: bool = True) -> None:
        safe_name = os.path.basename(filename)
        if not safe_name or safe_name != filename or safe_name.startswith("."):
            self.send_json({"error": "Nombre de archivo inválido."}, status=400)
            return
        target = (DOWNLOADS_DIR / safe_name).resolve()
        if target.parent != DOWNLOADS_DIR.resolve() or not target.is_file():
            self.send_json({"error": "Archivo no encontrado."}, status=404)
            return

        file_size = target.stat().st_size
        range_header = self.headers.get("Range")
        start = 0
        end = file_size - 1
        status = 200

        if range_header and range_header.startswith("bytes=") and not as_attachment:
            m = re.match(r"bytes=(\d*)-(\d*)", range_header)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), file_size - 1)
                if start <= end and start < file_size:
                    status = 206

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", "audio/mpeg")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
        if as_attachment:
            ascii_fallback = re.sub(r"[^\x20-\x7e]", "_", safe_name).replace('"', "_")
            encoded_name = urllib.parse.quote(safe_name)
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_name}",
            )
        self.end_headers()

        try:
            with target.open("rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def serve_static(self, req_path: str) -> None:
        if req_path == "/":
            req_path = "/index.html"
        rel = req_path.lstrip("/")
        target = (PUBLIC_DIR / rel).resolve()
        if not str(target).startswith(str(PUBLIC_DIR.resolve())) or not target.is_file():
            target = PUBLIC_DIR / "index.html"
        mime, _ = mimetypes.guess_type(str(target))
        if not mime:
            mime = "application/octet-stream"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime}; charset=utf-8" if mime.startswith("text/") or mime == "application/javascript" else mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    port_env = os.environ.get("PORT", "")
    port = int(port_env) if port_env else 8765
    default_host = "0.0.0.0" if port_env else "127.0.0.1"
    host = os.environ.get("HOST", default_host)
    cleanup_old_downloads()
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"AudioDrop ejecutándose en http://{host}:{port}", flush=True)
    print(f"Carpeta de descargas: {DOWNLOADS_DIR}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando servidor...", flush=True)
        server.server_close()


if __name__ == "__main__":
    main()

import base64
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import yt_dlp
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Ensure ffmpeg & ffprobe binaries are available on PATH (use system ffmpeg in Docker, static_ffmpeg locally)
if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
    import static_ffmpeg

    static_ffmpeg.add_paths()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CLIPS_DIR = Path(os.environ.get("CLIPS_DIR", str(BASE_DIR / "clips")))
CLIPS_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

CLIP_TTL_SECONDS = int(os.environ.get("CLIP_TTL_SECONDS", "0"))  # 0 = keep forever locally; set e.g. 3600 in cloud

# Optional base64-encoded YouTube cookies.txt for cloud/datacenter IPs
_COOKIES_PATH: Optional[str] = None
_cookies_b64 = os.environ.get("YTDLP_COOKIES_B64", "").strip()
if _cookies_b64:
    _cookie_file = Path(tempfile.gettempdir()) / "hp_yt_cookies.txt"
    _cookie_file.write_bytes(base64.b64decode(_cookies_b64))
    _COOKIES_PATH = str(_cookie_file)


def base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    if _COOKIES_PATH:
        opts["cookiefile"] = _COOKIES_PATH
    return opts


def cleanup_expired_clips() -> None:
    if CLIP_TTL_SECONDS <= 0:
        return
    now = time.time()
    for meta_path in CLIPS_DIR.glob("*.json"):
        try:
            if now - meta_path.stat().st_mtime > CLIP_TTL_SECONDS:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                media_path = CLIPS_DIR / data.get("stored_name", "")
                if media_path.exists():
                    media_path.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
        except Exception:
            continue

app = FastAPI(title="HP — Unlimited YouTube Clipper", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

executor = ThreadPoolExecutor(max_workers=4)
jobs_lock = threading.Lock()
jobs: dict[str, dict[str, Any]] = {}

MIME_TYPES = {
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
}

AUDIO_FORMATS = {"mp3", "m4a", "ogg", "opus"}
VIDEO_FORMATS = {"mp4", "webm"}


class InfoRequest(BaseModel):
    url: str = Field(..., min_length=5)


class ClipRequest(BaseModel):
    url: str = Field(..., min_length=5)
    start: float = Field(..., ge=0)
    end: float = Field(..., gt=0)
    format: Literal["mp4", "mp3", "webm", "m4a", "ogg", "opus"] = "mp4"
    quality: str = "best"  # "best" or height like "2160", "1440", "1080", "720", "480", "360"
    raw_copy: bool = True  # True = zero video re-encoding (original raw quality); False = frame-accurate re-encode


def sanitize_filename(name: str, max_len: int = 80) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned[:max_len].rstrip(" .") or "hp_clip")


def format_ts_for_filename(seconds: float) -> str:
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}-{m:02d}-{s:02d}"
    return f"{m:02d}-{s:02d}"


def extract_youtube_id(url: str) -> Optional[str]:
    patterns = [
        r"(?:youtube\.com/watch\?.*v=|youtu\.be/|youtube\.com/shorts/|youtube\.com/embed/|youtube\.com/live/)([A-Za-z0-9_-]{11})",
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def resolution_label(height: int) -> str:
    if height >= 4320:
        return f"8K ({height}p)"
    if height >= 2160:
        return f"4K UHD ({height}p)"
    if height >= 1440:
        return f"2K QHD ({height}p)"
    if height >= 1080:
        return f"Full HD ({height}p)"
    if height >= 720:
        return f"HD ({height}p)"
    return f"{height}p"


def load_saved_clips() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for meta_path in CLIPS_DIR.glob("*.json"):
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            file_path = CLIPS_DIR / data.get("stored_name", "")
            if file_path.exists():
                data["file_size"] = file_path.stat().st_size
                items.append(data)
        except Exception:
            continue
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return items


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "unlimited": True,
        "auth_required": False,
    }


@app.post("/api/info")
def get_video_info(req: InfoRequest) -> dict[str, Any]:
    url = req.url.strip()
    ydl_opts = {
        **base_ydl_opts(),
        "skip_download": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not fetch video info: {exc}")

    if not info:
        raise HTTPException(status_code=404, detail="Video metadata not found.")

    if info.get("is_live"):
        raise HTTPException(status_code=400, detail="Live streams in progress cannot be clipped until finished.")

    formats = info.get("formats") or []
    heights_info: dict[int, dict[str, Any]] = {}
    max_abr = 0.0

    for f in formats:
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        h = f.get("height")
        fps = f.get("fps") or 30
        if vcodec != "none" and isinstance(h, int) and h >= 144:
            existing = heights_info.get(h)
            if not existing or fps > existing["fps"]:
                heights_info[h] = {
                    "height": h,
                    "label": resolution_label(h),
                    "fps": int(round(fps)) if fps else 30,
                }
        if acodec != "none":
            abr = f.get("abr") or 0
            if abr and abr > max_abr:
                max_abr = float(abr)

    sorted_heights = sorted(heights_info.values(), key=lambda x: x["height"], reverse=True)
    max_height = sorted_heights[0]["height"] if sorted_heights else 1080

    video_id = info.get("id") or extract_youtube_id(url) or ""
    thumbnail = info.get("thumbnail") or (f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg" if video_id else "")

    return {
        "id": video_id,
        "title": info.get("title") or "Untitled Video",
        "channel": info.get("channel") or info.get("uploader") or "Unknown Creator",
        "duration": float(info.get("duration") or 0),
        "thumbnail": thumbnail,
        "webpage_url": info.get("webpage_url") or url,
        "view_count": info.get("view_count"),
        "max_height": max_height,
        "max_quality_label": resolution_label(max_height),
        "max_audio_kbps": int(round(max_abr)) if max_abr else 160,
        "qualities": sorted_heights,
    }


def update_job(_job_id: str, **kwargs: Any) -> None:
    with jobs_lock:
        if _job_id in jobs:
            jobs[_job_id].update(kwargs)


def run_clip_job(job_id: str, req: ClipRequest) -> None:
    cleanup_expired_clips()
    tmp_dir = CLIPS_DIR / f"_tmp_{job_id}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        update_job(job_id, status="downloading", progress=8.0, stage="Fetching highest quality streams...")

        # First quickly fetch title without downloading
        with yt_dlp.YoutubeDL({**base_ydl_opts(), "skip_download": True}) as ydl:
            meta = ydl.extract_info(req.url.strip(), download=False)

        title = (meta or {}).get("title") or "HP Clip"
        video_id = (meta or {}).get("id") or extract_youtube_id(req.url) or ""
        channel = (meta or {}).get("channel") or (meta or {}).get("uploader") or ""
        thumbnail = (meta or {}).get("thumbnail") or ""
        total_duration = float((meta or {}).get("duration") or 0)

        end_time = req.end
        if total_duration > 0 and end_time > total_duration:
            end_time = total_duration

        if end_time <= req.start:
            raise ValueError("End time must be greater than start time.")

        update_job(job_id, title=title, progress=15.0, stage="Downloading selected time segment...")

        def progress_hook(d: dict[str, Any]) -> None:
            status = d.get("status")
            if status == "downloading":
                downloaded = d.get("downloaded_bytes") or 0
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                pct = 15.0 + (downloaded / total * 65.0) if total > 0 else 45.0
                pct = min(82.0, max(15.0, pct))
                speed = d.get("_speed_str", "").strip()
                eta = d.get("_eta_str", "").strip()
                update_job(
                    job_id,
                    status="downloading",
                    progress=round(pct, 1),
                    speed=speed,
                    eta=eta,
                    stage=f"Downloading segment ({pct:.0f}%)...",
                )
            elif status == "finished":
                update_job(
                    job_id,
                    status="processing",
                    progress=85.0,
                    stage="Processing and muxing highest quality output...",
                )

        def postprocessor_hook(d: dict[str, Any]) -> None:
            if d.get("status") == "started":
                update_job(job_id, status="processing", progress=90.0, stage="Finalizing clip container...")
            elif d.get("status") == "finished":
                update_job(job_id, status="processing", progress=96.0, stage="Wrapping up...")

        def range_func(info_dict: dict[str, Any], ydl_instance: Any) -> list[dict[str, float]]:
            return [{"start_time": float(req.start), "end_time": float(end_time)}]

        out_template = str(tmp_dir / f"clip_{job_id}.%(ext)s")
        fmt = req.format.lower()

        ydl_opts: dict[str, Any] = {
            **base_ydl_opts(),
            "download_ranges": range_func,
            "outtmpl": out_template,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
        }

        if fmt in VIDEO_FORMATS:
            if req.quality == "best":
                fmt_str = "bestvideo+bestaudio/best"
            else:
                try:
                    h = int(req.quality)
                    fmt_str = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
                except ValueError:
                    fmt_str = "bestvideo+bestaudio/best"

            ydl_opts["format"] = fmt_str
            ydl_opts["merge_output_format"] = fmt
            ydl_opts["force_keyframes_at_cuts"] = not req.raw_copy

            if fmt == "mp4":
                # Keep untouched raw video stream (-c:v copy) while ensuring universal 320k AAC audio & faststart
                ydl_opts["postprocessor_args"] = {
                    "merger": ["-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"]
                }
        else:
            # Audio formats: mp3, m4a, ogg, opus (highest quality 320k)
            ydl_opts["format"] = "bestaudio/best"
            ydl_opts["force_keyframes_at_cuts"] = True
            codec_map = {
                "mp3": ("mp3", "320"),
                "m4a": ("m4a", "320"),
                "ogg": ("vorbis", "320"),
                "opus": ("opus", "320"),
            }
            codec, quality_kbps = codec_map[fmt]
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": codec,
                    "preferredquality": quality_kbps,
                }
            ]

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([req.url.strip()])

        # Locate the generated output file
        candidates = [p for p in tmp_dir.iterdir() if p.is_file() and p.suffix.lower() == f".{fmt}"]
        if not candidates:
            candidates = [p for p in tmp_dir.iterdir() if p.is_file() and not p.name.endswith(".part")]
        if not candidates:
            raise FileNotFoundError("Clipped output file was not produced by ffmpeg.")

        produced = max(candidates, key=lambda p: p.stat().st_size)
        actual_ext = produced.suffix.lstrip(".").lower() or fmt
        stored_name = f"{job_id}.{actual_ext}"
        final_path = CLIPS_DIR / stored_name
        shutil.move(str(produced), str(final_path))

        start_tag = format_ts_for_filename(req.start)
        end_tag = format_ts_for_filename(end_time)
        nice_filename = f"{sanitize_filename(title)} [{start_tag} to {end_tag}].{actual_ext}"
        file_size = final_path.stat().st_size

        clip_meta = {
            "job_id": job_id,
            "video_id": video_id,
            "title": title,
            "channel": channel,
            "thumbnail": thumbnail,
            "url": req.url.strip(),
            "start": float(req.start),
            "end": float(end_time),
            "clip_duration": round(float(end_time) - float(req.start), 2),
            "format": actual_ext,
            "quality": req.quality if actual_ext in VIDEO_FORMATS else "320kbps",
            "raw_copy": req.raw_copy,
            "stored_name": stored_name,
            "filename": nice_filename,
            "file_size": file_size,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "download_url": f"/api/download/{job_id}",
            "stream_url": f"/api/stream/{job_id}",
        }
        (CLIPS_DIR / f"{job_id}.json").write_text(json.dumps(clip_meta, indent=2), encoding="utf-8")

        update_job(
            job_id,
            status="done",
            progress=100.0,
            stage="Clip ready to download!",
            **clip_meta,
        )
    except Exception as exc:
        update_job(
            job_id,
            status="error",
            progress=0.0,
            stage="Clipping failed",
            error=str(exc),
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@app.post("/api/clip")
def create_clip(req: ClipRequest) -> dict[str, Any]:
    if req.end <= req.start:
        raise HTTPException(status_code=400, detail="End time must be greater than start time.")

    job_id = uuid.uuid4().hex[:12]
    with jobs_lock:
        jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 2.0,
            "stage": "Queued for processing...",
            "format": req.format,
            "quality": req.quality,
            "start": req.start,
            "end": req.end,
            "created_at": time.time(),
        }
    executor.submit(run_clip_job, job_id, req)
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: str) -> dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
        if job:
            return dict(job)

    meta_path = CLIPS_DIR / f"{job_id}.json"
    if meta_path.exists():
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        data["status"] = "done"
        data["progress"] = 100.0
        return data

    raise HTTPException(status_code=404, detail="Job not found.")


@app.get("/api/clips")
def list_clips() -> dict[str, Any]:
    return {"clips": load_saved_clips()}


def _find_clip_meta(job_id: str) -> tuple[dict[str, Any], Path]:
    meta_path = CLIPS_DIR / f"{job_id}.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found.")
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    file_path = CLIPS_DIR / data["stored_name"]
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip file missing on disk.")
    return data, file_path


@app.get("/api/download/{job_id}")
def download_clip(job_id: str) -> FileResponse:
    data, file_path = _find_clip_meta(job_id)
    ext = data.get("format", "mp4").lower()
    return FileResponse(
        path=str(file_path),
        media_type=MIME_TYPES.get(ext, "application/octet-stream"),
        filename=data.get("filename", f"hp_clip.{ext}"),
    )


@app.get("/api/stream/{job_id}")
def stream_clip(job_id: str) -> FileResponse:
    data, file_path = _find_clip_meta(job_id)
    ext = data.get("format", "mp4").lower()
    return FileResponse(
        path=str(file_path),
        media_type=MIME_TYPES.get(ext, "application/octet-stream"),
    )


@app.delete("/api/clips/{job_id}")
def delete_clip(job_id: str) -> JSONResponse:
    meta_path = CLIPS_DIR / f"{job_id}.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found.")
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        file_path = CLIPS_DIR / data.get("stored_name", "")
        if file_path.exists():
            file_path.unlink()
        meta_path.unlink()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return JSONResponse({"deleted": job_id})


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_home() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    uvicorn.run("app:app", host=host, port=port, reload=False)

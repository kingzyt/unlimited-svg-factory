import io
import json
import logging
import queue
import re
import shutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from svg_engine import ROOT, SVGEngine, flatten_alpha

import torch
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

APP_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "outputs" / "jobs"
SETTINGS_PATH = ROOT / "config" / "web-settings.json"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 40_000_000

jobs = {}
jobs_lock = threading.Lock()
cancel_events = {}
job_queue = queue.Queue()
engine = SVGEngine()
worker_thread = None


class GenerationCancelled(Exception):
    pass


class WebSettings(BaseModel):
    dtype: Literal["bf16", "int4"] = "bf16"
    resolution: Literal[1024, 2048] = 2048
    max_new_tokens: int = Field(default=30000, ge=100, le=30000)
    temperature: float = Field(default=0.0, ge=0.0, le=1.5)


def default_web_settings():
    """Pick a sane dtype for the machine we happen to run on.

    < 12 GiB of VRAM: 4-bit (an 8 GB card cannot hold bf16 + the vision tower
    without paging); otherwise bf16, which is what the official recipe uses.
    The value is only a default -- the UI can override it and the choice is
    persisted to config/web-settings.json.
    """
    try:
        if torch.cuda.is_available():
            total_gib = torch.cuda.get_device_properties(0).total_memory / 1024**3
            return WebSettings(dtype="int4" if total_gib < 12 else "bf16")
    except Exception:  # noqa: BLE001 - never block start-up on a probe
        logging.exception("Could not probe the GPU for default settings")
    return WebSettings()


def load_web_settings():
    if not SETTINGS_PATH.is_file():
        return default_web_settings()
    try:
        # utf-8-sig tolerates the BOM that Windows editors / PowerShell add.
        return WebSettings.model_validate(
            json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig"))
        )
    except (OSError, json.JSONDecodeError, ValueError):
        logging.warning("Ignoring invalid web settings: %s", SETTINGS_PATH)
        return default_web_settings()


def save_web_settings(settings):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS_PATH.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings.model_dump(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(SETTINGS_PATH)


def persist_job(job):
    directory = OUTPUT_DIR / job["id"]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "job.json"
    temporary = directory / "job.json.tmp"
    temporary.write_text(json.dumps(job, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def job_files_available(job):
    directory = OUTPUT_DIR / job["id"]
    if not (directory / "input.png").is_file():
        return False
    if job.get("status") == "succeeded" and not (directory / "output.svg").is_file():
        return False
    return True


def load_jobs():
    pending = []
    for path in OUTPUT_DIR.glob("*/job.json"):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logging.warning("Ignoring unreadable job metadata: %s", path)
            continue
        if job.get("id") != path.parent.name or "created_at" not in job:
            continue
        if not job_files_available(job):
            continue
        status = job.get("status")
        if status == "queued":
            if job.get("cancel_requested"):
                job.update(status="cancelled", stage="cancelled", finished_at=time.time(), error=None)
                persist_job(job)
            else:
                cancel_events[job["id"]] = threading.Event()
                pending.append(job["id"])
        elif status == "running":
            if job.get("cancel_requested"):
                job.update(status="cancelled", stage="cancelled", error=None)
            else:
                job.update(
                    status="failed",
                    stage="failed",
                    error="服务重启，任务未完成",
                )
            job["finished_at"] = time.time()
            persist_job(job)
        jobs[job["id"]] = job
    return pending


def public_job(job):
    result = dict(job)
    started = job.get("started_at")
    finished = job.get("finished_at")
    if job["status"] == "running" and started:
        result["elapsed"] = round(time.time() - started, 1)
    elif job["status"] == "queued":
        result["elapsed"] = round(time.time() - job["created_at"], 1)
    if started:
        end = time.time() if job["status"] == "running" else finished
        result["duration"] = round(max(0, end - started), 1) if end else 0
    elif job.get("result"):
        result["duration"] = job["result"].get("seconds", 0)
    else:
        result["duration"] = 0
    return result


def get_job(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if not job_files_available(job):
            raise HTTPException(status_code=404, detail="任务文件已被清理")
        return public_job(job)


def update_job(job_id, persist=False, **values):
    with jobs_lock:
        jobs[job_id].update(values)
        snapshot = dict(jobs[job_id])
    if persist:
        persist_job(snapshot)


def run_jobs():
    while True:
        job_id = job_queue.get()
        try:
            with jobs_lock:
                stored = jobs.get(job_id)
                if stored is None:
                    continue
                job = dict(stored)
            cancel_event = cancel_events.setdefault(job_id, threading.Event())
            if job["status"] == "cancelled" or cancel_event.is_set():
                if job["status"] != "cancelled":
                    update_job(
                        job_id,
                        status="cancelled",
                        stage="cancelled",
                        cancel_requested=True,
                        finished_at=time.time(),
                        error=None,
                        persist=True,
                    )
                continue
            update_job(
                job_id,
                status="running",
                stage="loading",
                started_at=time.time(),
                finished_at=None,
                cancel_requested=False,
                persist=True,
            )
            directory = OUTPUT_DIR / job_id
            params = job["params"]

            def progress(stage, tokens=0):
                if cancel_event.is_set():
                    raise GenerationCancelled
                update_job(job_id, stage=stage, tokens=tokens)

            result = engine.generate(
                directory / "input.png",
                directory,
                **params,
                progress=progress,
            )
            if cancel_event.is_set():
                raise GenerationCancelled
            update_job(
                job_id,
                status="succeeded",
                stage="complete",
                result=result,
                tokens=result["tokens"],
                elapsed=result["seconds"],
                finished_at=time.time(),
                persist=True,
            )
        except GenerationCancelled:
            update_job(
                job_id,
                status="cancelled",
                stage="cancelled",
                cancel_requested=True,
                finished_at=time.time(),
                error=None,
                persist=True,
            )
        except Exception as error:
            logging.exception("Generation job %s failed", job_id)
            update_job(
                job_id,
                status="failed",
                stage="failed",
                error=str(error),
                finished_at=time.time(),
                persist=True,
            )
        finally:
            job_queue.task_done()
            cancel_events.pop(job_id, None)


@asynccontextmanager
async def lifespan(_):
    global worker_thread
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pending = load_jobs()
    worker_thread = threading.Thread(target=run_jobs, name="svg-worker", daemon=True)
    worker_thread.start()
    for job_id in pending:
        job_queue.put(job_id)
    yield


app = FastAPI(title="Unlimited SVG Local", lifespan=lifespan)


LOCAL_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost)(:\d{1,5})?$", re.IGNORECASE)
LOCAL_ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d{1,5})?$", re.IGNORECASE)


@app.middleware("http")
async def local_security(request: Request, call_next):
    # Any loopback port is fine: the app is often started on a spare port when
    # 8000 is taken, and the same code has to run on every machine.
    if not LOCAL_HOST_RE.match(request.headers.get("host") or ""):
        return PlainTextResponse("Forbidden host", status_code=403)
    origin = request.headers.get("origin")
    if (request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and origin is not None and not LOCAL_ORIGIN_RE.match(origin)):
        return PlainTextResponse("Forbidden origin", status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' blob:; style-src 'self'; "
        "script-src 'self'; connect-src 'self'; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'",
    )
    return response


@app.get("/api/health")
def health():
    if not torch.cuda.is_available():
        return {"ok": False, "error": "CUDA 不可用"}
    free, total = torch.cuda.mem_get_info()
    with jobs_lock:
        active = sum(job["status"] in ("queued", "running") for job in jobs.values())
    return {
        "ok": True,
        "gpu": torch.cuda.get_device_name(0),
        "cuda": torch.version.cuda,
        "torch": torch.__version__,
        "bf16": torch.cuda.is_bf16_supported(),
        "free_gib": round(free / 1024**3, 1),
        "total_gib": round(total / 1024**3, 1),
        "loaded_dtype": engine.dtype,
        "active_jobs": active,
    }


@app.get("/api/settings")
def get_settings():
    return load_web_settings().model_dump()


@app.put("/api/settings")
def put_settings(settings: WebSettings):
    save_web_settings(settings)
    return settings.model_dump()


def enqueue_job(filename, params, image=None, source_path=None, retry_of=None):
    job_id = uuid.uuid4().hex
    directory = OUTPUT_DIR / job_id
    directory.mkdir(parents=True)
    if image is not None:
        image.save(directory / "input.png", format="PNG")
    else:
        shutil.copyfile(source_path, directory / "input.png")
    job = {
        "id": job_id,
        "status": "queued",
        "stage": "queued",
        "filename": filename,
        "created_at": time.time(),
        "started_at": None,
        "finished_at": None,
        "elapsed": 0,
        "tokens": 0,
        "result": None,
        "error": None,
        "cancel_requested": False,
        "retry_of": retry_of,
        "params": dict(params),
    }
    with jobs_lock:
        jobs[job_id] = job
    cancel_events[job_id] = threading.Event()
    persist_job(job)
    job_queue.put(job_id)
    return public_job(job)


@app.post("/api/jobs")
async def create_job(
    image: UploadFile = File(...),
    dtype: str = Form("bf16"),
    resolution: int = Form(2048),
    max_new_tokens: int = Form(30000),
    temperature: float = Form(0.0),
):
    if dtype not in ("bf16", "int4"):
        raise HTTPException(status_code=422, detail="精度只能是 bf16 或 int4")
    if resolution not in (1024, 2048):
        raise HTTPException(status_code=422, detail="分辨率只能是 1024 或 2048")
    if not 100 <= max_new_tokens <= 30000:
        raise HTTPException(status_code=422, detail="token 上限需在 100–30000 之间")
    if not 0 <= temperature <= 1.5:
        raise HTTPException(status_code=422, detail="温度需在 0–1.5 之间")

    data = bytearray()
    while chunk := await image.read(1024 * 1024):
        data.extend(chunk)
        if len(data) > MAX_UPLOAD_BYTES:
            await image.close()
            raise HTTPException(status_code=413, detail="图片不能超过 20MB")
    await image.close()
    if not data:
        raise HTTPException(status_code=422, detail="请选择或粘贴一张图片")

    try:
        with Image.open(io.BytesIO(data)) as source:
            normalized = flatten_alpha(ImageOps.exif_transpose(source))
            normalized.load()
    except Exception:
        raise HTTPException(status_code=422, detail="无法识别图片，请使用 PNG、JPEG 或 WebP") from None

    filename = Path(image.filename or "pasted.png").name[:160]
    params = {
        "dtype": dtype,
        "resolution": resolution,
        "max_new_tokens": max_new_tokens,
        "temperature": temperature,
    }
    return enqueue_job(filename, params, image=normalized)


@app.get("/api/jobs")
def list_jobs():
    with jobs_lock:
        values = sorted(
            (job for job in jobs.values() if job_files_available(job)),
            key=lambda job: job["created_at"],
            reverse=True,
        )
        return [public_job(job) for job in values]


@app.get("/api/jobs/{job_id}")
def job_status(job_id):
    return get_job(job_id)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None or not job_files_available(job):
            raise HTTPException(status_code=404, detail="任务不存在或文件已被清理")
        if job["status"] == "cancelled":
            return public_job(job)
        if job["status"] not in ("queued", "running"):
            raise HTTPException(status_code=409, detail="任务已结束，无法取消")
        cancel_events.setdefault(job_id, threading.Event()).set()
        if job["status"] == "queued":
            job.update(
                status="cancelled",
                stage="cancelled",
                cancel_requested=True,
                finished_at=time.time(),
                error=None,
            )
        else:
            job.update(cancel_requested=True, stage="cancelling")
        snapshot = dict(job)
    persist_job(snapshot)
    return public_job(snapshot)


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id):
    original = get_job(job_id)
    if original["status"] not in ("succeeded", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail="排队或运行中的任务无法重试")
    return enqueue_job(
        original["filename"],
        original["params"],
        source_path=OUTPUT_DIR / job_id / "input.png",
        retry_of=job_id,
    )


@app.get("/api/jobs/{job_id}/input")
def job_input(job_id):
    get_job(job_id)
    path = OUTPUT_DIR / job_id / "input.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="输入图片不可用")
    return FileResponse(path, media_type="image/png")


@app.get("/api/jobs/{job_id}/input/download")
def job_input_download(job_id):
    job = get_job(job_id)
    path = OUTPUT_DIR / job_id / "input.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="输入图片不可用")
    stem = Path(job["filename"]).stem or "input"
    return FileResponse(
        path,
        media_type="image/png",
        filename=f"{stem}-{job_id[:8]}.png",
    )


@app.get("/api/jobs/{job_id}/preview")
def job_preview(job_id):
    get_job(job_id)
    path = OUTPUT_DIR / job_id / "output.svg"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="SVG 尚未生成")
    return FileResponse(
        path,
        media_type="image/svg+xml",
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/jobs/{job_id}/download")
def job_download(job_id):
    job = get_job(job_id)
    path = OUTPUT_DIR / job_id / "output.svg"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="SVG 尚未生成")
    return FileResponse(
        path,
        media_type="image/svg+xml",
        filename=f"unlimited-{job['params']['dtype']}-{job_id[:8]}.svg",
    )


@app.get("/api/jobs/{job_id}/raw")
def job_raw(job_id):
    get_job(job_id)
    path = OUTPUT_DIR / job_id / "output.txt"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="原始输出不可用")
    return PlainTextResponse(path.read_text(encoding="utf-8"))


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(APP_DIR / "static" / "index.html")


app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

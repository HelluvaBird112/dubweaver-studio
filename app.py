#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FastAPI/uvicorn UI wrapper for dub_pipeline_web.py.

Run:
  pip install -r requirements.txt
  uvicorn app:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
JOBS_DIR = BASE_DIR / "jobs"
PIPELINE = BASE_DIR / "dub_pipeline_web.py"
JOBS_DIR.mkdir(exist_ok=True)

APP_VERSION = "4.6.0"
DEFAULT_CLIPROXY_BASE_URL = (
    os.environ.get("CLIPROXY_BASE_URL", "").strip() or "http://127.0.0.1:8317/v1"
).rstrip("/")


def build_runtime_env(config: dict[str, Any]) -> dict[str, str]:
    """Build env for pipeline subprocess.

    Prefer /opt/ffmpeg when present. This keeps the UI working even when
    uvicorn was started from a shell whose PATH still points to Debian
    /usr/bin/ffmpeg 4.x. Users can override with FFMPEG_DIR.
    """
    env = os.environ.copy()
    ffmpeg_dir = env.get("FFMPEG_DIR", "").strip()
    if not ffmpeg_dir and Path("/opt/ffmpeg/ffmpeg").exists() and Path("/opt/ffmpeg/ffprobe").exists():
        ffmpeg_dir = "/opt/ffmpeg"
    if ffmpeg_dir:
        env["PATH"] = ffmpeg_dir + os.pathsep + env.get("PATH", "")
        env["FFMPEG_DIR"] = ffmpeg_dir

    api_key = config.get("api_key") or ""
    if api_key and config.get("llm_provider") == "openai":
        env["OPENAI_API_KEY"] = api_key
    if api_key and config.get("llm_provider") == "gemini":
        env["GEMINI_API_KEY"] = api_key
        env["GOOGLE_API_KEY"] = api_key
    if config.get("llm_provider") == "cliproxyapi":
        # Keep the credential out of the subprocess command line. CLIProxyAPI
        # can also run without auth; the pipeline supplies a harmless fallback
        # token only because the OpenAI SDK requires a non-empty api_key.
        env["CLIPROXYAPI_API_KEY"] = api_key
    return env

PASS_RE = re.compile(r"^\[(?P<n>\d+)/(?:9|\d+)\]\s*(?P<name>.+?)\s*\.\.\.")
TTS_RE = re.compile(r"^\[TTS\]\s*(?P<cur>\d+)/(?:\s*)?(?P<total>\d+)")
LLM_RE = re.compile(r"^\[LLM\]\s*(?P<msg>.+)")


@dataclass
class Job:
    id: str
    root: Path
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    ended_at: Optional[float] = None
    return_code: Optional[int] = None
    current_pass: int = 0
    current_pass_name: str = "Queued"
    tts_current: int = 0
    tts_total: int = 0
    error: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)
    process: Optional[subprocess.Popen[str]] = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add_event(self, kind: str, message: str, **extra: Any) -> None:
        evt = {
            "seq": len(self.events),
            "time": time.strftime("%H:%M:%S"),
            "kind": kind,
            "message": message.rstrip(),
            "status": self.status,
            "current_pass": self.current_pass,
            "current_pass_name": self.current_pass_name,
            "tts_current": self.tts_current,
            "tts_total": self.tts_total,
            **extra,
        }
        with self.lock:
            self.events.append(evt)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            files = get_job_files(self.root)
            return {
                "id": self.id,
                "status": self.status,
                "created_at": self.created_at,
                "started_at": self.started_at,
                "ended_at": self.ended_at,
                "return_code": self.return_code,
                "current_pass": self.current_pass,
                "current_pass_name": self.current_pass_name,
                "tts_current": self.tts_current,
                "tts_total": self.tts_total,
                "error": self.error,
                "files": files,
                "event_count": len(self.events),
            }


jobs: dict[str, Job] = {}
jobs_lock = threading.Lock()
edge_voices_cache: dict[str, Any] = {"ts": 0.0, "voices": []}
edge_voices_lock = threading.Lock()

app = FastAPI(title="DubWeaver Studio", version=APP_VERSION)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def safe_name(name: str, fallback: str) -> str:
    name = Path(name or fallback).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or fallback


def output_name_from_upload(name: str, fallback: str = "output.mp4") -> str:
    safe = safe_name(name, fallback)
    if not Path(safe).suffix:
        safe = f"{safe}.mp4"
    return safe


def configured_output_video(root: Path) -> Path:
    cfg_path = root / "run_config.safe.json"
    if cfg_path.exists():
        try:
            out = json.loads(cfg_path.read_text(encoding="utf-8")).get("out", "")
            if out:
                return Path(out)
        except Exception:
            pass
    return root / "output_dub.mp4"


def parse_bool(v: str | bool | None) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    return str(v).lower() in {"1", "true", "yes", "on"}


def add_arg(cmd: list[str], flag: str, value: Any) -> None:
    if value is None:
        return
    if isinstance(value, str) and value == "":
        return
    cmd.extend([flag, str(value)])


async def save_upload(upload: Optional[UploadFile], dst_dir: Path, fallback_name: str, forced_name: str = "") -> Optional[Path]:
    if upload is None or not upload.filename:
        return None
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / safe_name(forced_name or upload.filename, fallback_name)
    with dst.open("wb") as f:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    return dst


def get_job_files(root: Path) -> dict[str, str]:
    candidates = {
        "output_video": configured_output_video(root),
        "whisper_subtitle_srt": root / "work" / "00_whisper.srt",
        "speaker_tagged_subtitle_srt": root / "work" / "00_whisper_tagged.srt",
        "dub_track_wav": root / "work" / "07_dub_track.wav",
        "final_audio_wav": root / "work" / "08_final_audio.wav",
        "background_no_vocals_wav": root / "work" / "08_background_no_vocals.wav",
        "segments_initial_json": root / "work" / "02_segments_initial.json",
        "segments_translated_json": root / "work" / "03_segments_translated.json",
        "segments_final_json": root / "work" / "09_segments_final.json",
        "timeline_report_json": root / "work" / "timeline_report.json",
        "manual_review_srt": root / "work" / "manual_review.srt",
        "dub_subtitle_actual_srt": root / "work" / "10_dub_subtitle_actual.srt",
        "dub_subtitle_original_srt": root / "work" / "10_dub_subtitle_original.srt",
        "translation_template_json": root / "work" / "translation_template.json",
        "readme_workdir": root / "work" / "README_WORKDIR.txt",
        "run_config_json": root / "run_config.safe.json",
        "pipeline_log": root / "pipeline.log",
    }
    return {k: f"/api/jobs/{root.name}/files/{k}" for k, p in candidates.items() if p.exists()}


def file_key_to_path(job: Job, key: str) -> Path:
    mapping = {
        "output_video": configured_output_video(job.root),
        "whisper_subtitle_srt": job.root / "work" / "00_whisper.srt",
        "speaker_tagged_subtitle_srt": job.root / "work" / "00_whisper_tagged.srt",
        "dub_track_wav": job.root / "work" / "07_dub_track.wav",
        "final_audio_wav": job.root / "work" / "08_final_audio.wav",
        "background_no_vocals_wav": job.root / "work" / "08_background_no_vocals.wav",
        "segments_initial_json": job.root / "work" / "02_segments_initial.json",
        "segments_translated_json": job.root / "work" / "03_segments_translated.json",
        "segments_final_json": job.root / "work" / "09_segments_final.json",
        "timeline_report_json": job.root / "work" / "timeline_report.json",
        "manual_review_srt": job.root / "work" / "manual_review.srt",
        "dub_subtitle_actual_srt": job.root / "work" / "10_dub_subtitle_actual.srt",
        "dub_subtitle_original_srt": job.root / "work" / "10_dub_subtitle_original.srt",
        "translation_template_json": job.root / "work" / "translation_template.json",
        "readme_workdir": job.root / "work" / "README_WORKDIR.txt",
        "run_config_json": job.root / "run_config.safe.json",
        "pipeline_log": job.root / "pipeline.log",
    }
    if key not in mapping:
        raise HTTPException(404, "Unknown file key")
    p = mapping[key]
    if not p.exists():
        raise HTTPException(404, "File not generated yet")
    return p


def build_pipeline_cmd(config: dict[str, Any]) -> list[str]:
    cmd = [sys.executable, "-u", str(PIPELINE)]
    add_arg(cmd, "--video", config["video"])
    add_arg(cmd, "--subs", config["subs"])
    add_arg(cmd, "--out", config["out"])
    add_arg(cmd, "--workdir", config["workdir"])
    if config.get("subtitle_source") == "whisper":
        cmd.append("--whisper")
    add_arg(cmd, "--whisper-model", config.get("whisper_model"))
    add_arg(cmd, "--whisper-language", config.get("whisper_language"))
    add_arg(cmd, "--whisper-device", config.get("whisper_device"))
    add_arg(cmd, "--whisper-compute-type", config.get("whisper_compute_type"))
    add_arg(cmd, "--whisper-beam-size", config.get("whisper_beam_size"))
    add_arg(cmd, "--whisper-initial-prompt", config.get("whisper_initial_prompt"))
    if not config.get("whisper_vad_filter", True):
        cmd.append("--no-whisper-vad")
    if config.get("auto_speaker_tags"):
        cmd.append("--auto-speaker-tags")
    add_arg(cmd, "--speaker-prompt", config.get("speaker_prompt"))
    add_arg(cmd, "--source-lang", config.get("source_lang"))
    add_arg(cmd, "--target-lang", config["target_lang"])
    add_arg(cmd, "--llm-provider", config["llm_provider"])
    add_arg(cmd, "--llm-model", config["llm_model"])
    add_arg(cmd, "--cliproxy-base-url", config.get("cliproxy_base_url"))
    add_arg(cmd, "--llm-batch-size", config["llm_batch_size"])
    add_arg(cmd, "--translation-json", config.get("translation_json"))
    if config.get("skip_translation"):
        cmd.append("--skip-translation")
    add_arg(cmd, "--glossary", config.get("glossary_file"))
    add_arg(cmd, "--character-map", config.get("character_map_file"))
    add_arg(cmd, "--translation-context", config.get("translation_context_file"))
    add_arg(cmd, "--translate-prompt", config.get("translate_prompt"))
    add_arg(cmd, "--rewrite-prompt", config.get("rewrite_prompt"))

    add_arg(cmd, "--merge-gap-ms", config["merge_gap_ms"])
    add_arg(cmd, "--max-segment-ms", config["max_segment_ms"])
    add_arg(cmd, "--max-segment-cues", config["max_segment_cues"])
    add_arg(cmd, "--max-source-chars", config["max_source_chars"])
    add_arg(cmd, "--guard-ms", config["guard_ms"])
    add_arg(cmd, "--max-extend-ms", config["max_extend_ms"])
    add_arg(cmd, "--speech-rate", config["speech_rate"])

    add_arg(cmd, "--tts-backend", config["tts_backend"])
    add_arg(cmd, "--tts-command", config.get("tts_command"))
    add_arg(cmd, "--edge-voice", config.get("edge_voice"))
    add_arg(cmd, "--edge-rate", config.get("edge_rate"))
    add_arg(cmd, "--edge-volume", config.get("edge_volume"))
    add_arg(cmd, "--edge-pitch", config.get("edge_pitch"))
    add_arg(cmd, "--edge-retries", config.get("edge_retries"))
    add_arg(cmd, "--edge-retry-delay", config.get("edge_retry_delay"))
    add_arg(cmd, "--edge-request-delay", config.get("edge_request_delay"))
    add_arg(cmd, "--edge-fallback-voice", config.get("edge_fallback_voice"))
    add_arg(cmd, "--voxcpm-model", config["voxcpm_model"])
    add_arg(cmd, "--voxcpm-cfg", config["voxcpm_cfg"])
    add_arg(cmd, "--voxcpm-steps", config["voxcpm_steps"])
    add_arg(cmd, "--voice-description", config.get("voice_description"))
    add_arg(cmd, "--reference-audio", config.get("reference_audio"))
    add_arg(cmd, "--reference-text", config.get("reference_text"))
    add_arg(cmd, "--voice-refs-json", config.get("voice_refs_json"))
    add_arg(cmd, "--clone-mode", config.get("clone_mode"))
    add_arg(cmd, "--tts-seed", config.get("tts_seed"))
    if not config.get("strict_voice_lock", True):
        cmd.append("--no-strict-voice-lock")
    if not config.get("reference_preprocess", True):
        cmd.append("--no-reference-preprocess")
    if config.get("load_denoiser"):
        cmd.append("--load-denoiser")

    add_arg(cmd, "--max-atempo", config["max_atempo"])
    add_arg(cmd, "--emergency-atempo", config["emergency_atempo"])
    add_arg(cmd, "--max-rewrite-rounds", config["max_rewrite_rounds"])
    if config.get("force_fit"):
        cmd.append("--force-fit")

    add_arg(cmd, "--mix-mode", config["mix_mode"])
    add_arg(cmd, "--original-volume", config["original_volume"])
    add_arg(cmd, "--separation-model", config.get("separation_model"))
    add_arg(cmd, "--demucs-device", config.get("demucs_device"))
    add_arg(cmd, "--background-audio", config.get("background_audio"))
    if config.get("resume"):
        cmd.append("--resume")
        add_arg(cmd, "--resume-from", config.get("resume_from") or "auto")
    return cmd


def update_from_line(job: Job, line: str) -> None:
    m = PASS_RE.match(line)
    if m:
        job.current_pass = int(m.group("n"))
        job.current_pass_name = m.group("name")
        job.add_event("pass", line)
        return

    m = TTS_RE.match(line)
    if m:
        job.tts_current = int(m.group("cur"))
        job.tts_total = int(m.group("total"))
        job.current_pass = max(job.current_pass, 5)
        job.current_pass_name = "Synthesizing, trimming, fitting line audio"
        job.add_event("tts", line)
        return

    m = LLM_RE.match(line)
    if m:
        job.current_pass = max(job.current_pass, 3)
        job.current_pass_name = "Translating/adapting for dubbing"
        job.add_event("llm", line)
        return

    if line.startswith("ERROR") or "Traceback" in line:
        job.add_event("error", line)
    else:
        job.add_event("log", line)


def infer_disk_status(root: Path) -> str:
    if configured_output_video(root).exists():
        return "done"
    log_path = root / "pipeline.log"
    if log_path.exists():
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-12000:]
        except Exception:
            tail = ""
        if "Traceback" in tail or "Pipeline exited with code" in tail or "[ERROR]" in tail or "RuntimeError" in tail:
            return "error"
        return "partial"
    if (root / "work").exists():
        return "partial"
    return "unknown-after-restart"


def hydrate_job_from_disk(root: Path) -> Job:
    status = infer_disk_status(root)
    job = Job(id=root.name, root=root, status=status)
    try:
        job.created_at = root.stat().st_ctime
    except Exception:
        pass
    log_path = root / "pipeline.log"
    if log_path.exists():
        try:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
            for line in lines:
                update_from_line(job, line)
            job.status = status
            if status == "done":
                job.current_pass = 9
                job.current_pass_name = "Done"
        except Exception as exc:
            job.error = f"Could not hydrate log: {exc}"
    return job


def load_safe_config(root: Path) -> dict[str, Any]:
    path = root / "run_config.safe.json"
    if not path.exists():
        raise HTTPException(404, "run_config.safe.json not found; this job cannot be resumed")
    data = json.loads(path.read_text(encoding="utf-8"))
    for noisy in ["cmd", "runtime_path", "ffmpeg_dir"]:
        data.pop(noisy, None)
    if data.get("api_key") == "***":
        data["api_key"] = ""
    # Older configs may not have these keys.
    data.setdefault("resume", False)
    data.setdefault("resume_from", "auto")
    return data


def save_job_note(root: Path, name: str, payload: dict[str, Any]) -> None:
    try:
        (root / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def run_job(job: Job, config: dict[str, Any]) -> None:
    job.status = "running"
    job.started_at = time.time()
    job.current_pass_name = "Starting"
    job.add_event("status", "Job started")

    env = build_runtime_env(config)
    api_key = config.get("api_key") or ""

    cmd = build_pipeline_cmd(config)
    safe_config = dict(config)
    safe_config["api_key"] = "***" if api_key else ""
    safe_config["cmd"] = " ".join(cmd)
    safe_config["runtime_path"] = env.get("PATH", "")
    safe_config["ffmpeg_dir"] = env.get("FFMPEG_DIR", "")
    (job.root / "run_config.safe.json").write_text(json.dumps(safe_config, ensure_ascii=False, indent=2), encoding="utf-8")

    log_path = job.root / "pipeline.log"
    try:
        log_mode = "a" if config.get("resume") and log_path.exists() else "w"
        with log_path.open(log_mode, encoding="utf-8") as logf:
            if log_mode == "a":
                logf.write("\n\n===== RESUME RUN %s from %s =====\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), config.get("resume_from", "auto")))
                logf.flush()
            job.add_event("command", safe_config["cmd"])
            proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
            )
            job.process = proc
            assert proc.stdout is not None
            for line in proc.stdout:
                logf.write(line)
                logf.flush()
                update_from_line(job, line.rstrip("\n"))
            code = proc.wait()
            job.return_code = code
            job.ended_at = time.time()
            if code == 0:
                job.status = "done"
                job.current_pass = 9
                job.current_pass_name = "Done"
                job.add_event("done", "Job finished")
            else:
                job.status = "error"
                job.error = f"Pipeline exited with code {code}. See pipeline.log."
                job.add_event("error", job.error)
    except Exception as exc:
        job.status = "error"
        job.error = str(exc)
        job.ended_at = time.time()
        job.add_event("error", str(exc))
    finally:
        job.process = None


@app.get("/", response_class=HTMLResponse)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz")
def healthcheck() -> JSONResponse:
    return JSONResponse({"status": "ok", "version": APP_VERSION})


@app.get("/api/runtime-config")
def runtime_config() -> JSONResponse:
    """Expose non-secret deployment defaults used by the static UI."""
    return JSONResponse({
        "app_version": APP_VERSION,
        "cliproxy_base_url": DEFAULT_CLIPROXY_BASE_URL,
    })


@app.post("/api/jobs")
async def create_job(
    video: UploadFile = File(...),
    subs: Optional[UploadFile] = File(None),
    reference_audio: Optional[UploadFile] = File(None),
    voice_ref_audios: list[UploadFile] = File([]),
    background_audio: Optional[UploadFile] = File(None),
    translation_json: Optional[UploadFile] = File(None),
    glossary_file: Optional[UploadFile] = File(None),
    character_map_file: Optional[UploadFile] = File(None),
    translation_context_file: Optional[UploadFile] = File(None),
    batch_output_group: str = Form(""),
    batch_output_name: str = Form(""),
    subtitle_source: str = Form("upload"),
    whisper_model: str = Form("small"),
    whisper_language: str = Form(""),
    whisper_device: str = Form("auto"),
    whisper_compute_type: str = Form("default"),
    whisper_beam_size: int = Form(5),
    whisper_vad_filter: str = Form("true"),
    whisper_initial_prompt: str = Form(""),
    auto_speaker_tags: str = Form("false"),
    speaker_prompt: str = Form(""),
    llm_provider: str = Form("none"),
    llm_model: str = Form("gpt-5-mini"),
    cliproxy_base_url: str = Form(DEFAULT_CLIPROXY_BASE_URL),
    api_key: str = Form(""),
    source_lang: str = Form("auto"),
    target_lang: str = Form("vi"),
    skip_translation: str = Form("false"),
    llm_batch_size: int = Form(12),
    glossary_text: str = Form(""),
    character_map_text: str = Form(""),
    translation_context_text: str = Form(""),
    translate_prompt: str = Form(""),
    rewrite_prompt: str = Form(""),
    tts_backend: str = Form("voxcpm"),
    tts_command: str = Form(""),
    edge_voice: str = Form("vi-VN-HoaiMyNeural"),
    edge_rate: str = Form("+0%"),
    edge_volume: str = Form("+0%"),
    edge_pitch: str = Form("+0Hz"),
    edge_retries: int = Form(5),
    edge_retry_delay: float = Form(2.5),
    edge_request_delay: float = Form(1.0),
    edge_fallback_voice: str = Form("vi-VN-NamMinhNeural"),
    voxcpm_model: str = Form("openbmb/VoxCPM2"),
    voxcpm_cfg: float = Form(2.0),
    voxcpm_steps: int = Form(16),
    voice_description: str = Form(""),
    reference_text: str = Form(""),
    voice_ref_names: list[str] = Form([]),
    voice_ref_texts: list[str] = Form([]),
    clone_mode: str = Form("auto"),
    tts_seed: int = Form(1234),
    strict_voice_lock: str = Form("true"),
    reference_preprocess: str = Form("true"),
    load_denoiser: str = Form("false"),
    merge_gap_ms: int = Form(220),
    max_segment_ms: int = Form(4200),
    max_segment_cues: int = Form(3),
    max_source_chars: int = Form(42),
    guard_ms: int = Form(120),
    max_extend_ms: int = Form(450),
    speech_rate: float = Form(4.5),
    max_atempo: float = Form(1.18),
    emergency_atempo: float = Form(1.35),
    max_rewrite_rounds: int = Form(3),
    force_fit: str = Form("false"),
    mix_mode: str = Form("duck"),
    original_volume: float = Form(0.45),
    separation_model: str = Form("htdemucs"),
    demucs_device: str = Form("cuda"),
) -> JSONResponse:
    if subtitle_source not in {"upload", "whisper"}:
        raise HTTPException(400, "Invalid subtitle_source")
    if whisper_device not in {"auto", "cpu", "cuda"}:
        raise HTTPException(400, "Invalid whisper_device")
    if llm_provider not in {"none", "openai", "gemini", "cliproxyapi"}:
        raise HTTPException(400, "Invalid llm_provider")
    if tts_backend not in {"voxcpm", "edge", "command"}:
        raise HTTPException(400, "Invalid tts_backend")
    if mix_mode not in {"duck", "lower_original", "replace", "separate_background", "background_file"}:
        raise HTTPException(400, "Invalid mix_mode")
    if demucs_device not in {"cpu", "cuda", "auto"}:
        raise HTTPException(400, "Invalid demucs_device")
    if clone_mode not in {"auto", "reference", "prompt", "hifi", "none"}:
        raise HTTPException(400, "Invalid clone_mode")
    if tts_backend == "command" and not tts_command.strip():
        raise HTTPException(400, "tts_command is required when tts_backend=command")
    if len(voice_ref_names) != len(voice_ref_audios):
        raise HTTPException(400, "Each multi-speaker reference must have one speaker name and one audio file")
    if subtitle_source == "upload" and (subs is None or not subs.filename):
        raise HTTPException(400, "Subtitle file is required unless Whisper generation is enabled")
    if parse_bool(auto_speaker_tags) and llm_provider == "none":
        raise HTTPException(400, "Automatic speaker tags require an OpenAI, Gemini, or CLIProxyAPI provider")
    if parse_bool(auto_speaker_tags) and not voice_ref_audios:
        raise HTTPException(400, "Automatic speaker tags require at least one multi-speaker voice reference")
    normalized_cliproxy_url = cliproxy_base_url.strip().rstrip("/")
    if llm_provider == "cliproxyapi":
        parsed_cliproxy_url = urlsplit(normalized_cliproxy_url)
        if parsed_cliproxy_url.scheme not in {"http", "https"} or not parsed_cliproxy_url.hostname:
            raise HTTPException(400, "cliproxy_base_url must be a valid http:// or https:// URL")
        if parsed_cliproxy_url.username or parsed_cliproxy_url.password:
            raise HTTPException(400, "Put the CLIProxyAPI token in API key, not in the Base URL")

    job_id = uuid.uuid4().hex[:12]
    root = JOBS_DIR / job_id
    uploads = root / "uploads"
    workdir = root / "work"
    uploads.mkdir(parents=True)
    workdir.mkdir(parents=True)

    video_path = await save_upload(video, uploads, "input_video.mp4")
    subs_path = await save_upload(subs, uploads, "input_subs.srt")
    ref_audio_path = await save_upload(reference_audio, uploads, "reference.wav")
    voice_refs: list[dict[str, str]] = []
    seen_voice_refs: set[str] = set()
    for index, (raw_name, upload) in enumerate(zip(voice_ref_names, voice_ref_audios)):
        match = re.fullmatch(r"\s*(male|female)_([1-9]\d*)\s*", raw_name or "", flags=re.I)
        if not match:
            raise HTTPException(400, f"Invalid voice reference name: {raw_name!r}. Use male_1, female_1, male_2, ...")
        speaker = f"{match.group(1).lower()}_{int(match.group(2))}"
        if speaker in seen_voice_refs:
            raise HTTPException(400, f"Duplicate voice reference name: {speaker}")
        seen_voice_refs.add(speaker)
        suffix = Path(upload.filename or "reference.wav").suffix.lower()
        if suffix not in {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".webm"}:
            suffix = ".wav"
        audio_path = await save_upload(upload, uploads / "voice_refs", f"{speaker}{suffix}", f"{speaker}{suffix}")
        if audio_path:
            voice_refs.append({
                "speaker": speaker,
                "audio": str(audio_path),
                "text": (voice_ref_texts[index] if index < len(voice_ref_texts) else "").strip(),
            })
    background_audio_path = await save_upload(background_audio, uploads, "background_no_vocals.wav")
    translation_path = await save_upload(translation_json, uploads, "translation.json")
    glossary_upload_path = await save_upload(glossary_file, uploads, "glossary.txt")
    character_map_upload_path = await save_upload(character_map_file, uploads, "character_map.txt")
    translation_context_upload_path = await save_upload(translation_context_file, uploads, "translation_context.txt")

    voice_refs_path: Optional[Path] = None
    if voice_refs:
        voice_refs_path = uploads / "voice_refs.json"
        voice_refs_path.write_text(json.dumps({"voices": voice_refs}, ensure_ascii=False, indent=2), encoding="utf-8")

    if not video_path:
        raise HTTPException(400, "video is required")
    if mix_mode == "background_file" and not background_audio_path:
        raise HTTPException(400, "mix_mode=background_file requires background_audio upload")

    output_path = root / "output_dub.mp4"
    batch_group = safe_name(batch_output_group, "")
    if batch_group:
        output_dir = JOBS_DIR / "batch_outputs" / batch_group
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / output_name_from_upload(batch_output_name or video.filename or "output.mp4")

    final_glossary_path: Optional[Path] = None
    if glossary_text.strip():
        final_glossary_path = uploads / "glossary_from_ui.txt"
        final_glossary_path.write_text(glossary_text.strip(), encoding="utf-8")
    elif glossary_upload_path:
        final_glossary_path = glossary_upload_path

    final_character_map_path: Optional[Path] = None
    if character_map_text.strip():
        final_character_map_path = uploads / "character_map_from_ui.txt"
        final_character_map_path.write_text(character_map_text.strip(), encoding="utf-8")
    elif character_map_upload_path:
        final_character_map_path = character_map_upload_path

    final_translation_context_path: Optional[Path] = None
    if translation_context_text.strip():
        final_translation_context_path = uploads / "translation_context_from_ui.txt"
        final_translation_context_path.write_text(translation_context_text.strip(), encoding="utf-8")
    elif translation_context_upload_path:
        final_translation_context_path = translation_context_upload_path

    config = {
        "video": str(video_path),
        "subs": str(subs_path) if subs_path else "",
        "out": str(output_path),
        "batch_output_group": batch_group,
        "batch_output_name": output_path.name if batch_group else "",
        "workdir": str(workdir),
        "subtitle_source": subtitle_source,
        "whisper_model": whisper_model.strip() or "small",
        "whisper_language": whisper_language.strip(),
        "whisper_device": whisper_device,
        "whisper_compute_type": whisper_compute_type.strip() or "default",
        "whisper_beam_size": max(1, min(20, int(whisper_beam_size or 5))),
        "whisper_vad_filter": parse_bool(whisper_vad_filter),
        "whisper_initial_prompt": whisper_initial_prompt.strip(),
        "auto_speaker_tags": parse_bool(auto_speaker_tags),
        "speaker_prompt": speaker_prompt.strip(),
        "llm_provider": llm_provider,
        "llm_model": llm_model.strip() or "gpt-5-mini",
        "cliproxy_base_url": normalized_cliproxy_url or DEFAULT_CLIPROXY_BASE_URL,
        "api_key": api_key.strip(),
        "source_lang": source_lang.strip() or "auto",
        "target_lang": target_lang.strip() or "vi",
        "skip_translation": parse_bool(skip_translation),
        "llm_batch_size": llm_batch_size,
        "translation_json": str(translation_path) if translation_path else "",
        "glossary_file": str(final_glossary_path) if final_glossary_path else "",
        "character_map_file": str(final_character_map_path) if final_character_map_path else "",
        "translation_context_file": str(final_translation_context_path) if final_translation_context_path else "",
        "translate_prompt": translate_prompt.strip(),
        "rewrite_prompt": rewrite_prompt.strip(),
        "tts_backend": tts_backend,
        "tts_command": tts_command.strip(),
        "edge_voice": edge_voice.strip() or "vi-VN-HoaiMyNeural",
        "edge_rate": edge_rate.strip() or "+0%",
        "edge_volume": edge_volume.strip() or "+0%",
        "edge_pitch": edge_pitch.strip() or "+0Hz",
        "edge_retries": max(1, int(edge_retries or 1)),
        "edge_retry_delay": max(0.0, float(edge_retry_delay or 0.0)),
        "edge_request_delay": max(0.0, float(edge_request_delay or 0.0)),
        "edge_fallback_voice": edge_fallback_voice.strip() or "vi-VN-NamMinhNeural",
        "voxcpm_model": voxcpm_model.strip() or "openbmb/VoxCPM2",
        "voxcpm_cfg": voxcpm_cfg,
        "voxcpm_steps": voxcpm_steps,
        "voice_description": voice_description.strip(),
        "reference_audio": str(ref_audio_path) if ref_audio_path else "",
        "voice_refs_json": str(voice_refs_path) if voice_refs_path else "",
        "background_audio": str(background_audio_path) if background_audio_path else "",
        "reference_text": reference_text.strip(),
        "clone_mode": clone_mode,
        "tts_seed": tts_seed,
        "strict_voice_lock": parse_bool(strict_voice_lock),
        "reference_preprocess": parse_bool(reference_preprocess),
        "load_denoiser": parse_bool(load_denoiser),
        "merge_gap_ms": merge_gap_ms,
        "max_segment_ms": max_segment_ms,
        "max_segment_cues": max_segment_cues,
        "max_source_chars": max_source_chars,
        "guard_ms": guard_ms,
        "max_extend_ms": max_extend_ms,
        "speech_rate": speech_rate,
        "max_atempo": max_atempo,
        "emergency_atempo": emergency_atempo,
        "max_rewrite_rounds": max_rewrite_rounds,
        "force_fit": parse_bool(force_fit),
        "mix_mode": mix_mode,
        "original_volume": original_volume,
        "separation_model": separation_model.strip() or "htdemucs",
        "demucs_device": demucs_device,
    }

    job = Job(id=job_id, root=root)
    with jobs_lock:
        jobs[job_id] = job
    thread = threading.Thread(target=run_job, args=(job, config), daemon=True)
    thread.start()
    return JSONResponse(job.snapshot())


@app.get("/api/jobs")
def list_jobs() -> JSONResponse:
    # Include in-memory jobs and jobs found on disk after server restart.
    with jobs_lock:
        for root in JOBS_DIR.iterdir() if JOBS_DIR.exists() else []:
            if root.name == "batch_outputs":
                continue
            if root.is_dir() and root.name not in jobs:
                jobs[root.name] = hydrate_job_from_disk(root)
        data = [j.snapshot() for j in sorted(jobs.values(), key=lambda x: x.created_at, reverse=True)]
    return JSONResponse(data)


def get_job(job_id: str) -> Job:
    with jobs_lock:
        job = jobs.get(job_id)
    if job:
        return job
    # Allow reading a finished job after server restart, but it cannot stream old live events.
    root = JOBS_DIR / safe_name(job_id, "")
    if root.exists() and root.is_dir():
        job = hydrate_job_from_disk(root)
        with jobs_lock:
            jobs[root.name] = job
        return job
    raise HTTPException(404, "Job not found")


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> JSONResponse:
    return JSONResponse(get_job(job_id).snapshot())


@app.get("/api/jobs/{job_id}/details")
def job_details(job_id: str) -> JSONResponse:
    job = get_job(job_id)
    snap = job.snapshot()
    config = {}
    cfg_path = job.root / "run_config.safe.json"
    if cfg_path.exists():
        try:
            config = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception as exc:
            config = {"error": str(exc)}
    log_tail = ""
    log_path = job.root / "pipeline.log"
    if log_path.exists():
        try:
            log_tail = log_path.read_text(encoding="utf-8", errors="replace")[-20000:]
        except Exception as exc:
            log_tail = f"Could not read log: {exc}"
    stats = {}
    seg_path = job.root / "work" / "09_segments_final.json"
    if seg_path.exists():
        try:
            rows = json.loads(seg_path.read_text(encoding="utf-8"))
            stats = {
                "segments": len(rows),
                "ok": sum(1 for r in rows if r.get("status") == "ok"),
                "failed": sum(1 for r in rows if r.get("status") != "ok"),
                "manual_review": str(job.root / "work" / "manual_review.srt"),
            }
        except Exception:
            pass
    return JSONResponse({"snapshot": snap, "config": config, "log_tail": log_tail, "stats": stats})


@app.post("/api/jobs/{job_id}/resume")
def resume_job(job_id: str, resume_from: str = Form("auto"), api_key: str = Form("")) -> JSONResponse:
    if resume_from not in {"auto", "translate", "tts", "mix", "mux"}:
        raise HTTPException(400, "Invalid resume_from")
    job = get_job(job_id)
    if job.process or job.status == "running":
        raise HTTPException(409, "Job is already running")
    config = load_safe_config(job.root)
    # Reuse the same workdir/uploads/output; this is what makes resume possible.
    config["resume"] = True
    config["resume_from"] = resume_from
    if api_key.strip():
        config["api_key"] = api_key.strip()
    # Keep old files; append new pipeline log and regenerate missing/downstream files.
    job.status = "queued"
    job.return_code = None
    job.error = ""
    job.ended_at = None
    job.current_pass = 0
    job.current_pass_name = "Queued resume"
    job.tts_current = 0
    job.tts_total = 0
    job.events.clear()
    save_job_note(job.root, "last_resume_request.json", {"time": time.time(), "resume_from": resume_from, "api_key_supplied": bool(api_key.strip())})
    thread = threading.Thread(target=run_job, args=(job, config), daemon=True)
    thread.start()
    return JSONResponse(job.snapshot())


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str) -> StreamingResponse:
    job = get_job(job_id)

    async def gen():
        idx = 0
        while True:
            with job.lock:
                new = job.events[idx:]
                terminal = job.status in {"done", "error", "cancelled"}
            for evt in new:
                idx = evt["seq"] + 1
                yield f"event: message\ndata: {json.dumps(evt, ensure_ascii=False)}\n\n"
            if terminal and idx >= len(job.events):
                break
            yield f"event: ping\ndata: {json.dumps({'time': time.time()})}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/jobs/{job_id}/stop")
def stop_job(job_id: str) -> JSONResponse:
    job = get_job(job_id)
    if job.process and job.status == "running":
        job.process.terminate()
        job.status = "cancelled"
        job.ended_at = time.time()
        job.add_event("cancelled", "Job cancelled by user")
    return JSONResponse(job.snapshot())


@app.get("/api/jobs/{job_id}/files/{key}")
def download_file(job_id: str, key: str) -> FileResponse:
    job = get_job(job_id)
    path = file_key_to_path(job, key)
    media_type = "application/octet-stream"
    if path.suffix.lower() == ".mp4":
        media_type = "video/mp4"
    elif path.suffix.lower() == ".wav":
        media_type = "audio/wav"
    elif path.suffix.lower() == ".json":
        media_type = "application/json"
    elif path.suffix.lower() in {".srt", ".txt", ".log"}:
        media_type = "text/plain; charset=utf-8"
    return FileResponse(path, media_type=media_type, filename=path.name)


@app.get("/api/jobs/{job_id}/segments")
def segments(job_id: str, stage: str = "final") -> JSONResponse:
    job = get_job(job_id)
    if stage == "initial":
        path = job.root / "work" / "02_segments_initial.json"
    elif stage == "translated":
        path = job.root / "work" / "03_segments_translated.json"
    else:
        path = job.root / "work" / "09_segments_final.json"
    if not path.exists():
        raise HTTPException(404, "Segments file not generated yet")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


@app.get("/api/jobs/{job_id}/timeline")
def timeline(job_id: str) -> JSONResponse:
    job = get_job(job_id)
    path = job.root / "work" / "timeline_report.json"
    if not path.exists():
        # Fall back to final segments so UI can still draw a partial timeline.
        path = job.root / "work" / "09_segments_final.json"
    if not path.exists():
        raise HTTPException(404, "Timeline data not generated yet")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))



@app.get("/api/edge/voices")
async def edge_voices(locale: str = "", refresh: bool = False) -> JSONResponse:
    """List voices supported by edge-tts.

    Uses edge_tts.list_voices() when available. Results are cached for 24 hours
    because the online voice list rarely changes and listing can be slow.
    """
    now = time.time()
    with edge_voices_lock:
        cached = list(edge_voices_cache.get("voices") or [])
        cache_age = now - float(edge_voices_cache.get("ts") or 0)

    if cached and not refresh and cache_age < 24 * 3600:
        voices = cached
    else:
        try:
            import edge_tts  # type: ignore
        except Exception as exc:
            raise HTTPException(500, "edge-tts is not installed. Run: pip install edge-tts") from exc
        try:
            raw = await edge_tts.list_voices()
        except Exception as exc:
            raise HTTPException(500, f"Failed to list Edge TTS voices: {exc}") from exc
        voices = []
        for v in raw:
            voices.append({
                "Name": v.get("Name", ""),
                "ShortName": v.get("ShortName", ""),
                "Gender": v.get("Gender", ""),
                "Locale": v.get("Locale", ""),
                "FriendlyName": v.get("FriendlyName", ""),
                "Status": v.get("Status", ""),
                "VoiceTag": v.get("VoiceTag", {}),
            })
        with edge_voices_lock:
            edge_voices_cache["voices"] = voices
            edge_voices_cache["ts"] = now

    needle = (locale or "").strip().lower()
    if needle:
        voices = [v for v in voices if needle in (v.get("Locale", "") + " " + v.get("ShortName", "") + " " + v.get("FriendlyName", "")).lower()]
    voices.sort(key=lambda v: (v.get("Locale", ""), v.get("ShortName", "")))
    return JSONResponse({"count": len(voices), "voices": voices})

@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> JSONResponse:
    job = get_job(job_id)
    if job.process and job.status == "running":
        raise HTTPException(409, "Stop the running job before deleting")
    with jobs_lock:
        jobs.pop(job.id, None)
    shutil.rmtree(job.root, ignore_errors=True)
    return JSONResponse({"ok": True})

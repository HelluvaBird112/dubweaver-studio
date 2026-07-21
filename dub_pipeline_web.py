#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dubbing pipeline for: video + source subtitle -> translated/adapted TTS dub -> final video.

Core passes:
1) Parse subtitle (.srt/.vtt/.ass basic)
2) Clean + merge subtitle cues into speech segments
3) Translate/adapt for dubbing with OpenAI/Gemini or load existing JSON/SRT
4) Generate TTS with VoxCPM2, or a custom --tts-command fallback
5) Trim silence
6) Fit to available timeline by light atempo or LLM rewrite retry
7) Build a dub WAV track on the original timeline
8) Mix with original audio using replace/lower_original/duck
9) Mux audio back to video

Install examples:
  pip install voxcpm soundfile numpy
  # optional for online translation:
  pip install openai
  pip install google-genai

OpenAI:
  export OPENAI_API_KEY="..."

Gemini:
  export GEMINI_API_KEY="..."

Basic usage:
  python dub_pipeline_voxcpm2.py \
    --video input.mp4 \
    --subs input.srt \
    --out output_dub.mp4 \
    --llm-provider openai \
    --llm-model gpt-5-mini \
    --target-lang vi

Gemini usage:
  python dub_pipeline_voxcpm2.py --video input.mp4 --subs input.srt --out output.mp4 \
    --llm-provider gemini --llm-model gemini-2.5-flash

No API mode: export segments for manual/other translation:
  python dub_pipeline_voxcpm2.py --video input.mp4 --subs input.srt --out output.mp4 --llm-provider none

Use a custom TTS CLI instead of Python VoxCPM adapter:
  python dub_pipeline_voxcpm2.py ... \
    --tts-backend command \
    --tts-command 'python my_voxcpm_tts.py --text-file {text_file} --out {out_wav}'

The custom command receives a UTF-8 text file and must write a WAV to {out_wav}.
"""

from __future__ import annotations

import argparse
import array
import copy
import csv
import inspect
import io
import json
import math
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import wave
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Iterable, Optional


# -----------------------------
# Data model
# -----------------------------

@dataclass
class Cue:
    id: int
    start_ms: int
    end_ms: int
    text: str
    speaker: str = ""


@dataclass
class Segment:
    id: int
    cue_ids: list[int]
    start_ms: int
    # In 02/03 JSON this is the original subtitle end.
    # In 09 final JSON this is updated to actual_audio_end_ms.
    end_ms: int
    source_text: str
    speaker: str = "default"
    original_end_ms: int = 0
    next_start_ms: Optional[int] = None
    available_end_ms: int = 0
    available_duration_ms: int = 0
    target_text: str = ""
    adapted_text: str = ""
    max_words_hint: int = 0
    tts_duration_ms: Optional[int] = None
    fitted_duration_ms: Optional[int] = None
    raw_tts_duration_ms: Optional[int] = None
    trim_removed_ms: int = 0
    min_plausible_duration_ms: int = 0
    tts_truncated_suspected: bool = False
    actual_audio_end_ms: Optional[int] = None
    over_original_end_ms: int = 0
    over_available_end_ms: int = 0
    over_next_start: bool = False
    fit_ratio: Optional[float] = None
    fit_method: str = ""
    wav_path: str = ""
    status: str = "pending"
    notes: list[str] = field(default_factory=list)


# -----------------------------
# Logging + process helpers
# -----------------------------

def log(msg: str) -> None:
    print(msg, flush=True)


def fail(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def run_cmd(cmd: list[str], *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    if capture:
        p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    else:
        p = subprocess.run(cmd)
    if check and p.returncode != 0:
        printable = " ".join(shlex.quote(x) for x in cmd)
        if capture:
            raise RuntimeError(f"Command failed: {printable}\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}")
        raise RuntimeError(f"Command failed: {printable}")
    return p


def require_binary(name: str) -> None:
    if shutil.which(name) is None:
        fail(f"Missing required binary: {name}")


def prefer_modern_ffmpeg() -> None:
    """Prefer /opt/ffmpeg automatically if it exists.

    The UI package is designed for servers that may still have Debian
    /usr/bin/ffmpeg 4.x. The user installed a newer static build in
    /opt/ffmpeg, so we put that directory at the front of PATH unless
    another FFMPEG_DIR is explicitly provided.
    """
    ffmpeg_dir = os.environ.get("FFMPEG_DIR", "").strip()
    if not ffmpeg_dir and Path("/opt/ffmpeg/ffmpeg").exists() and Path("/opt/ffmpeg/ffprobe").exists():
        ffmpeg_dir = "/opt/ffmpeg"
    if ffmpeg_dir:
        os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")
        log(f"[INFO] FFmpeg dir preferred: {ffmpeg_dir}")


def ffmpeg_version_line() -> str:
    p = run_cmd(["ffmpeg", "-version"], check=False, capture=True)
    first = ((p.stdout or "") + (p.stderr or "")).splitlines()
    return first[0] if first else "ffmpeg version unknown"


# -----------------------------
# Time + subtitle parsing
# -----------------------------

_TIME_RE = re.compile(r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})")


def parse_time_ms(t: str) -> int:
    m = _TIME_RE.search(t.strip())
    if not m:
        raise ValueError(f"Invalid subtitle timestamp: {t!r}")
    h = int(m.group("h"))
    minute = int(m.group("m"))
    sec = int(m.group("s"))
    ms_str = m.group("ms").ljust(3, "0")[:3]
    ms = int(ms_str)
    return ((h * 60 + minute) * 60 + sec) * 1000 + ms


def format_srt_time(ms: int) -> str:
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def strip_subtitle_markup(text: str) -> str:
    text = text.replace("\\N", " ").replace("\\n", " ")
    text = re.sub(r"\{[^}]*\}", "", text)  # ASS style override
    text = re.sub(r"<[^>]+>", "", text)     # SRT/VTT tags
    text = text.replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


_SPEAKER_TAG_RE = re.compile(r"^\s*\[(male|female)_([1-9]\d*)\]\s*", re.I)


def normalize_speaker_name(value: str) -> str:
    """Return a canonical supported speaker name, or an empty string."""
    match = re.fullmatch(r"\s*(male|female)_([1-9]\d*)\s*", value or "", flags=re.I)
    if not match:
        return ""
    return f"{match.group(1).lower()}_{int(match.group(2))}"


def split_speaker_tag(text: str, fallback: str = "") -> tuple[str, str]:
    """Strip one leading [male_N]/[female_N] tag and return text + speaker."""
    value = (text or "").strip()
    match = _SPEAKER_TAG_RE.match(value)
    if match:
        speaker = f"{match.group(1).lower()}_{int(match.group(2))}"
        return value[match.end():].strip(), speaker
    return value, normalize_speaker_name(fallback)


def add_speaker_tag(text: str, speaker: str) -> str:
    speaker = normalize_speaker_name(speaker)
    clean, _ = split_speaker_tag(text)
    return f"[{speaker}] {clean}" if speaker else clean


def parse_srt_or_vtt(path: Path) -> list[Cue]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", raw.strip())
    cues: list[Cue] = []
    idx = 1
    for block in blocks:
        lines = [ln.strip("\ufeff") for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].upper().startswith("NOTE"):
            continue
        timing_i = None
        for i, ln in enumerate(lines):
            if "-->" in ln:
                timing_i = i
                break
        if timing_i is None:
            continue
        timing = lines[timing_i]
        left, right = timing.split("-->", 1)
        # VTT can have cue settings after end timestamp.
        right_ts = right.strip().split()[0]
        try:
            start = parse_time_ms(left)
            end = parse_time_ms(right_ts)
        except Exception:
            continue
        text = strip_subtitle_markup(" ".join(lines[timing_i + 1:]))
        text, speaker = split_speaker_tag(text)
        if text:
            cues.append(Cue(id=idx, start_ms=start, end_ms=end, text=text, speaker=speaker))
            idx += 1
    return cues


def parse_ass_time_ms(t: str) -> int:
    # ASS time usually H:MM:SS.cc, centiseconds.
    parts = t.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"Invalid ASS timestamp: {t!r}")
    h = int(parts[0])
    m = int(parts[1])
    sec_part = parts[2]
    if "." in sec_part:
        s_str, cs_str = sec_part.split(".", 1)
        s = int(s_str)
        ms = int((cs_str + "00")[:2]) * 10
    else:
        s = int(sec_part)
        ms = 0
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def parse_ass(path: Path) -> list[Cue]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_events = False
    fields: list[str] = []
    cues: list[Cue] = []
    idx = 1
    for line in lines:
        st = line.strip()
        if not st:
            continue
        if st.lower() == "[events]":
            in_events = True
            continue
        if st.startswith("[") and st.endswith("]") and st.lower() != "[events]":
            in_events = False
            continue
        if not in_events:
            continue
        if st.lower().startswith("format:"):
            fields = [x.strip() for x in st.split(":", 1)[1].split(",")]
            continue
        if st.lower().startswith("dialogue:") and fields:
            payload = st.split(":", 1)[1].lstrip()
            # ASS Dialogue can contain commas in Text. Split max len(fields)-1.
            parts = payload.split(",", maxsplit=len(fields) - 1)
            if len(parts) < len(fields):
                continue
            row = dict(zip(fields, parts))
            try:
                start = parse_ass_time_ms(row.get("Start", ""))
                end = parse_ass_time_ms(row.get("End", ""))
            except Exception:
                continue
            text = strip_subtitle_markup(row.get("Text", ""))
            text, tagged_speaker = split_speaker_tag(text)
            speaker = tagged_speaker or normalize_speaker_name(row.get("Name", ""))
            if text:
                cues.append(Cue(id=idx, start_ms=start, end_ms=end, text=text, speaker=speaker))
                idx += 1
    return cues


def parse_subtitle(path: Path) -> list[Cue]:
    ext = path.suffix.lower()
    if ext in {".srt", ".vtt"}:
        cues = parse_srt_or_vtt(path)
    elif ext == ".ass":
        cues = parse_ass(path)
    else:
        # Try SRT/VTT first.
        cues = parse_srt_or_vtt(path)
        if not cues:
            cues = parse_ass(path)
    cues.sort(key=lambda c: (c.start_ms, c.end_ms))
    return cues


def save_cues_srt(cues: list[Cue], path: Path, *, include_speaker: bool = True) -> None:
    """Write cues to an UTF-8 SRT, optionally retaining normalized speaker tags."""
    lines: list[str] = []
    for index, cue in enumerate(cues, start=1):
        text = add_speaker_tag(cue.text, cue.speaker) if include_speaker else cue.text.strip()
        lines.extend([
            str(index),
            f"{format_srt_time(cue.start_ms)} --> {format_srt_time(cue.end_ms)}",
            text,
            "",
        ])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def transcribe_video_with_whisper(
    video: Path,
    output_srt: Path,
    *,
    model_name: str = "small",
    language: str = "",
    device: str = "auto",
    compute_type: str = "default",
    beam_size: int = 5,
    vad_filter: bool = True,
    initial_prompt: str = "",
) -> list[Cue]:
    """Transcribe video locally with faster-whisper and persist a reusable SRT."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Whisper subtitle generation requires faster-whisper. "
            "Install it with: pip install faster-whisper"
        ) from exc

    model_kwargs: dict[str, Any] = {"device": device or "auto"}
    if compute_type and compute_type != "auto":
        model_kwargs["compute_type"] = compute_type
    log(f"[WHISPER] Loading model={model_name} device={model_kwargs['device']} compute_type={model_kwargs.get('compute_type', 'default')}")
    model = WhisperModel(model_name or "small", **model_kwargs)
    segments_iter, info = model.transcribe(
        str(video),
        task="transcribe",
        language=(language or None),
        beam_size=max(1, int(beam_size)),
        vad_filter=bool(vad_filter),
        initial_prompt=(initial_prompt.strip() or None),
    )

    cues: list[Cue] = []
    for segment in segments_iter:
        text = str(getattr(segment, "text", "") or "").strip()
        if not text:
            continue
        start_ms = max(0, int(round(float(segment.start) * 1000)))
        end_ms = max(start_ms + 1, int(round(float(segment.end) * 1000)))
        cues.append(Cue(id=len(cues) + 1, start_ms=start_ms, end_ms=end_ms, text=text))

    if not cues:
        raise RuntimeError("Whisper did not detect any speech in the uploaded video")
    save_cues_srt(cues, output_srt, include_speaker=False)
    detected = getattr(info, "language", "") or "unknown"
    probability = getattr(info, "language_probability", None)
    suffix = f" ({float(probability):.1%})" if probability is not None else ""
    log(f"[WHISPER] Generated {len(cues)} cues; detected language={detected}{suffix}; file={output_srt}")
    return cues


# -----------------------------
# Segment building
# -----------------------------

_STRONG_END = set("。！？!?；;…")
_WEAK_CONTINUATION_END = set("，,、：:")


def has_strong_end(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    return t[-1] in _STRONG_END


def same_speaker(a: Cue, b: Cue) -> bool:
    return (a.speaker or "default") == (b.speaker or "default")


def merge_cues_to_segments(
    cues: list[Cue],
    *,
    merge_gap_ms: int,
    guard_ms: int,
    max_extend_ms: int,
    speech_rate_words_per_sec: float,
    max_segment_ms: int,
    max_segment_cues: int,
    max_source_chars: int,
) -> list[Segment]:
    if not cues:
        return []
    groups: list[list[Cue]] = []
    cur: list[Cue] = [cues[0]]

    def cur_text_with(extra: Optional[Cue] = None) -> str:
        arr = cur + ([extra] if extra else [])
        return strip_subtitle_markup(" ".join(c.text for c in arr))

    for prev, cue in zip(cues, cues[1:]):
        gap = cue.start_ms - prev.end_ms
        candidate_duration = max(cue.end_ms, max(c.end_ms for c in cur)) - cur[0].start_ms
        candidate_cues = len(cur) + 1
        candidate_chars = len(re.sub(r"\s+", "", cur_text_with(cue)))

        # The earlier implementation merged long runs whenever gaps were tiny.
        # Short-video subtitles often have no punctuation, so that can produce
        # huge multi-speaker paragraphs. VoxCPM2 often returns only a short
        # fragment for those, then the old trim accepted it as valid.
        should_merge = (
            gap <= merge_gap_ms
            and same_speaker(prev, cue)
            and not has_strong_end(prev.text)
            and candidate_duration <= max_segment_ms
            and candidate_cues <= max_segment_cues
            and candidate_chars <= max_source_chars
        )
        if should_merge:
            cur.append(cue)
        else:
            groups.append(cur)
            cur = [cue]
    groups.append(cur)

    segs: list[Segment] = []
    for i, group in enumerate(groups, start=1):
        start = group[0].start_ms
        end = max(c.end_ms for c in group)
        text = strip_subtitle_markup(" ".join(c.text for c in group))
        speaker = group[0].speaker or "default"
        segs.append(Segment(
            id=i,
            cue_ids=[c.id for c in group],
            start_ms=start,
            end_ms=end,
            original_end_ms=end,
            source_text=text,
            speaker=speaker,
        ))

    for i, seg in enumerate(segs):
        next_start = segs[i + 1].start_ms if i + 1 < len(segs) else None
        seg.next_start_ms = next_start
        if next_start is None:
            available_end = seg.end_ms + min(max_extend_ms, 250)
        else:
            available_end = min(next_start - guard_ms, seg.end_ms + max_extend_ms)
        # Never make availability shorter than original subtitle duration unless overlaps force it.
        available_end = max(available_end, seg.end_ms)
        seg.available_end_ms = int(available_end)
        seg.available_duration_ms = max(250, seg.available_end_ms - seg.start_ms)
        max_words = max(1, int((seg.available_duration_ms / 1000.0) * speech_rate_words_per_sec))
        seg.max_words_hint = max_words
    return segs



# -----------------------------
# TTS text normalization
# -----------------------------

_VI_DIGITS = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]


def _vi_under_1000(n: int, full: bool = False) -> str:
    if n < 0:
        return "âm " + _vi_under_1000(-n, full)
    if n < 10:
        return _VI_DIGITS[n]
    parts: list[str] = []
    hundred = n // 100
    rem = n % 100
    if hundred:
        parts += [_VI_DIGITS[hundred], "trăm"]
    elif full and rem:
        parts += ["không", "trăm"]
    ten = rem // 10
    unit = rem % 10
    if ten > 1:
        parts += [_VI_DIGITS[ten], "mươi"]
        if unit == 1:
            parts.append("mốt")
        elif unit == 4:
            parts.append("tư")
        elif unit == 5:
            parts.append("lăm")
        elif unit:
            parts.append(_VI_DIGITS[unit])
    elif ten == 1:
        parts.append("mười")
        if unit == 5:
            parts.append("lăm")
        elif unit:
            parts.append(_VI_DIGITS[unit])
    elif unit:
        if hundred:
            parts.append("lẻ")
        parts.append(_VI_DIGITS[unit])
    return " ".join(parts)


def vi_number_to_words(n: int) -> str:
    if n < 0:
        return "âm " + vi_number_to_words(-n)
    if n < 1000:
        return _vi_under_1000(n)
    scales = [(1_000_000_000, "tỷ"), (1_000_000, "triệu"), (1000, "nghìn")]
    parts: list[str] = []
    rem = n
    started = False
    for value, name in scales:
        q, rem = divmod(rem, value)
        if q:
            parts.append(vi_number_to_words(q))
            parts.append(name)
            started = True
    if rem:
        parts.append(_vi_under_1000(rem, full=started))
    return " ".join(parts) if parts else "không"


def _digits_to_words_each(s: str) -> str:
    return " ".join(_VI_DIGITS[int(ch)] for ch in s if ch.isdigit())


def normalize_numbers_for_tts(text: str, target_lang: str = "vi") -> str:
    """Convert Arabic numerals to spoken Vietnamese words before TTS."""
    if not text:
        return text
    if not (target_lang or "").lower().startswith("vi"):
        return text
    out = text
    out = re.sub(
        r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)",
        lambda m: f"{vi_number_to_words(int(m.group(1)))} giờ {vi_number_to_words(int(m.group(2)))}",
        out,
    )
    out = re.sub(r"\b\d{1,3}(?:[,.]\d{3})+\b", lambda m: str(int(re.sub(r"[,.]", "", m.group(0)))), out)
    out = re.sub(
        r"(?<!\d)(\d+)[,.](\d+)(?!\d)",
        lambda m: f"{vi_number_to_words(int(m.group(1)))} phẩy {_digits_to_words_each(m.group(2))}",
        out,
    )
    out = re.sub(
        r"(?<!\d)(\d+)\s*[-–]\s*(\d+)(?!\d)",
        lambda m: f"{vi_number_to_words(int(m.group(1)))} đến {vi_number_to_words(int(m.group(2)))}",
        out,
    )
    out = re.sub(
        r"(?<!\d)(\d+)\s*%",
        lambda m: f"{vi_number_to_words(int(m.group(1)))} phần trăm",
        out,
    )
    def _bare(m: re.Match[str]) -> str:
        raw = m.group(0)
        if len(raw) >= 7:
            return _digits_to_words_each(raw)
        return vi_number_to_words(int(raw))
    out = re.sub(r"(?<![A-Za-zÀ-ỹ\d])\d+(?![A-Za-zÀ-ỹ\d])", _bare, out, flags=re.UNICODE)
    return re.sub(r"\s+", " ", out).strip()


def normalize_segment_text_for_tts(seg: Segment, target_lang: str) -> None:
    old = seg.adapted_text or seg.target_text or seg.source_text
    clean, tagged_speaker = split_speaker_tag(old)
    if tagged_speaker:
        seg.speaker = tagged_speaker
    new = normalize_numbers_for_tts(clean, target_lang)
    if new != old:
        seg.notes.append(f"number_normalized_for_tts: {old} -> {new}")
    seg.adapted_text = new
    seg.target_text = new

# -----------------------------
# LLM translation/adaptation
# -----------------------------

def target_language_profile(target_lang: str) -> tuple[str, str, str]:
    """Return a stable language code, prompt label, and timing-budget label."""
    raw = (target_lang or "").strip()
    normalized = raw.casefold().replace("_", "-")
    if normalized in {"km", "kh", "khmer", "cambodian"} or normalized.startswith("km-") or "khmer" in normalized or "ខ្មែរ" in raw:
        return "km", "Khmer (ភាសាខ្មែរ, ISO 639-1: km)", "Khmer orthographic syllable units"
    if normalized in {"my", "mm", "burmese", "myanmar"} or normalized.startswith("my-") or "burmese" in normalized or "myanmar" in normalized or "မြန်မာ" in raw:
        return "my", "Myanmar/Burmese (မြန်မာဘာသာ, ISO 639-1: my)", "Myanmar orthographic syllable units"
    if normalized in {"vi", "vie", "vietnamese", "tiếng việt", "tieng viet"} or normalized.startswith("vi-"):
        return "vi", "Vietnamese (Tiếng Việt, ISO 639-1: vi)", "spoken syllables/words"
    return normalized or "unknown", raw or "the requested target language", "spoken words/syllables"


def target_language_rules(target_lang: str) -> str:
    code, _, _ = target_language_profile(target_lang)
    if code == "km":
        return """
- Chỉ viết bằng chữ Khmer tự nhiên; không trả về tiếng Việt/Thái, phiên âm Latin hoặc giải thích.
- Dùng khẩu ngữ Khmer ngắn, rõ; khi rút gọn hãy bỏ từ đệm, lặp ý và mệnh đề phụ trước.
- Tiếng Khmer không tách mọi từ bằng khoảng trắng: tuân thủ max_speech_units_hint, không đếm bằng whitespace.
""".strip()
    if code == "my":
        return """
- Chỉ viết bằng chữ Myanmar tự nhiên; không trả về tiếng Việt/Thái, phiên âm Latin hoặc giải thích.
- Dùng khẩu ngữ Myanmar/Burmese ngắn, rõ; giảm tiểu từ và mệnh đề phụ khi timeline chật nhưng giữ đúng sắc thái/xưng hô.
- Tiếng Myanmar không tách mọi từ bằng khoảng trắng: tuân thủ max_speech_units_hint, không đếm bằng whitespace.
""".strip()
    return ""


def source_language_profile(source_lang: str) -> tuple[str, str, str]:
    raw = (source_lang or "").strip()
    normalized = raw.casefold().replace("_", "-")
    if normalized in {"", "auto", "detect", "automatic"}:
        return "auto", "auto-detected source language", "Detect the source language from source_text; never assume it is Chinese."
    if normalized in {"en", "eng", "english"} or normalized.startswith("en-") or "english" in normalized:
        return "en", "English (ISO 639-1: en)", "Preserve explicit English pronouns, gender, names, tone, idioms, and relationship cues."
    if normalized in {"zh", "zho", "chi", "chinese", "mandarin"} or normalized.startswith("zh-") or "chinese" in normalized:
        return "zh", "Chinese (中文, ISO 639-1: zh)", "Chinese 他/她 may be ambiguous in speech/OCR; use the character map or a name/title instead of guessing gender."
    if normalized in {"vi", "vie", "vietnamese"} or normalized.startswith("vi-"):
        return "vi", "Vietnamese (Tiếng Việt, ISO 639-1: vi)", "Preserve Vietnamese forms of address, pronouns, relationship hierarchy, and conversational tone."
    return normalized or "unknown", raw or "auto-detected source language", "Preserve names, explicit pronouns, gender, relationships, tone, and meaning from source_text."

def extract_json_array(text: str) -> list[dict[str, Any]]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text, flags=re.I).strip()
    text = re.sub(r"```$", "", text).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", text, flags=re.S)
        if not m:
            raise
        data = json.loads(m.group(0))
    if not isinstance(data, list):
        raise ValueError("LLM response is not a JSON array")
    return data


class Translator:
    def __init__(
        self,
        provider: str,
        model: str,
        target_lang: str,
        glossary: str = "",
        character_map: str = "",
        translation_context: str = "",
        batch_size: int = 20,
        extra_prompt: str = "",
        rewrite_prompt: str = "",
        cliproxy_base_url: str = "http://127.0.0.1:8317/v1",
        source_lang: str = "auto",
    ):
        self.provider = provider
        self.model = model
        self.target_lang = target_lang
        self.target_code, self.target_label, self.budget_unit_label = target_language_profile(target_lang)
        self.target_specific_rules = target_language_rules(target_lang)
        self.source_lang = source_lang
        self.source_code, self.source_label, self.source_specific_rule = source_language_profile(source_lang)
        self.glossary = glossary.strip()
        self.character_map = character_map.strip()
        self.translation_context = translation_context.strip()
        self.batch_size = batch_size
        self.extra_prompt = extra_prompt.strip()
        self.rewrite_prompt = rewrite_prompt.strip()
        self.cliproxy_base_url = cliproxy_base_url.strip().rstrip("/") or "http://127.0.0.1:8317/v1"
        self._client: Any = None
        self._gemini_sdk: str = ""

    def enabled(self) -> bool:
        return self.provider not in {"none", "json"}

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self.provider == "openai":
            from openai import OpenAI  # type: ignore
            self._client = OpenAI()
        elif self.provider == "cliproxyapi":
            from openai import OpenAI  # type: ignore
            api_key = os.environ.get("CLIPROXYAPI_API_KEY") or "cliproxyapi"
            self._client = OpenAI(base_url=self.cliproxy_base_url, api_key=api_key)
        elif self.provider == "gemini":
            api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

            # Preferred current SDK: pip install google-genai
            # Import path: from google import genai
            try:
                from google import genai  # type: ignore
                self._client = genai.Client(api_key=api_key) if api_key else genai.Client()
                self._gemini_sdk = "google-genai"
            except Exception as new_sdk_error:
                # Fallback legacy SDK: pip install google-generativeai
                # Import path: import google.generativeai as genai
                try:
                    import google.generativeai as legacy_genai  # type: ignore
                    if api_key:
                        legacy_genai.configure(api_key=api_key)
                    self._client = legacy_genai.GenerativeModel(self.model)
                    self._gemini_sdk = "google-generativeai"
                except Exception as legacy_sdk_error:
                    raise ImportError(
                        "Cannot import Gemini SDK. Install the current SDK with:\n"
                        "  pip uninstall -y google google-genai google-generativeai\n"
                        "  pip install -U google-genai\n"
                        "Or install the legacy fallback with:\n"
                        "  pip install -U google-generativeai\n"
                        f"Current SDK error: {new_sdk_error}\n"
                        f"Legacy SDK error: {legacy_sdk_error}"
                    )
        else:
            raise ValueError(f"Unknown LLM provider: {self.provider}")
        return self._client

    def _call(self, prompt: str) -> str:
        if self.provider in {"openai", "cliproxyapi"}:
            client = self._ensure_client()
            resp = client.responses.create(
                model=self.model,
                input=prompt,
            )
            return resp.output_text
        if self.provider == "gemini":
            client = self._ensure_client()
            if self._gemini_sdk == "google-genai":
                resp = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                )
                text = getattr(resp, "text", None)
                if text is None:
                    raise RuntimeError(f"Gemini response has no .text: {resp!r}")
                return text

            # Legacy google-generativeai fallback.
            resp = client.generate_content(prompt)
            text = getattr(resp, "text", None)
            if text is None:
                raise RuntimeError(f"Gemini legacy response has no .text: {resp!r}")
            return text
        raise ValueError(f"Unsupported provider: {self.provider}")

    def assign_speakers(
        self,
        cues: list[Cue],
        available_speakers: list[str],
        custom_prompt: str = "",
    ) -> dict[int, str]:
        """Infer a stable voice-reference tag for each cue from text and context."""
        allowed = sorted({normalize_speaker_name(name) for name in available_speakers} - {""})
        if not self.enabled():
            raise RuntimeError("Automatic speaker tags require an OpenAI, Gemini, or CLIProxyAPI provider")
        if not allowed:
            raise RuntimeError("Automatic speaker tags require at least one named multi-speaker voice reference")

        character_part = f"\nCharacter map / gender lock:\n{self.character_map}\n" if self.character_map else ""
        context_part = f"\nStory/video context:\n{self.translation_context}\n" if self.translation_context else ""
        custom_part = f"\nAdditional user instructions (must not override the allowed tag list):\n{custom_prompt.strip()}\n" if custom_prompt.strip() else ""
        output: dict[int, str] = {}
        batch_size = max(1, self.batch_size)
        for offset in range(0, len(cues), batch_size):
            batch = cues[offset:offset + batch_size]
            payload = [
                {
                    "id": cue.id,
                    "start_ms": cue.start_ms,
                    "end_ms": cue.end_ms,
                    "text": cue.text,
                    "existing_speaker": normalize_speaker_name(cue.speaker),
                }
                for cue in batch
            ]
            prompt = f"""
You assign subtitle lines to uploaded reference voices for a dubbing pipeline.

Allowed speaker tags (use ONLY one of these exact values):
{json.dumps(allowed, ensure_ascii=False)}

Default rules:
- Return one result for every input id, in the same order.
- Preserve an existing_speaker when it is in the allowed list.
- Infer the most likely recurring speaker from dialogue continuity, names, forms of address, character map, gender and nearby lines.
- Keep the same character on the same tag across adjacent turns. Different characters must not share a tag when another suitable allowed tag exists.
- male_N is for a male character and female_N is for a female character. Never change the numeric suffix of an allowed tag.
- If evidence is ambiguous, prefer conversational continuity and the closest preceding assignment. If still ambiguous, use the first allowed tag of the most likely gender; otherwise use the first allowed tag.
- Do not translate, rewrite, merge or omit subtitle text.
- Output a plain JSON array only, schema: {{"id": number, "speaker": string}}. No markdown or explanation.
{character_part}{context_part}{custom_part}
Input subtitles:
{json.dumps(payload, ensure_ascii=False, indent=2)}
""".strip()
            log(f"[LLM] Auto speaker tags batch {offset // batch_size + 1}/{math.ceil(len(cues) / batch_size)}")
            rows = extract_json_array(self._call(prompt))
            batch_ids = {cue.id for cue in batch}
            requested_by_id: dict[int, str] = {}
            for row in rows:
                try:
                    cue_id = int(row.get("id"))
                except (TypeError, ValueError):
                    continue
                speaker = normalize_speaker_name(str(row.get("speaker") or ""))
                requested_by_id[cue_id] = speaker
                if cue_id in batch_ids and speaker in allowed:
                    output[cue_id] = speaker

            fallback = allowed[0]
            for cue in batch:
                existing = normalize_speaker_name(cue.speaker)
                requested = requested_by_id.get(cue.id, "")
                gender = requested.split("_", 1)[0] if requested else ""
                gender_fallback = next((name for name in allowed if name == f"{gender}_1"), "")
                if not gender_fallback and gender:
                    gender_fallback = next((name for name in allowed if name.startswith(f"{gender}_")), "")
                output.setdefault(cue.id, existing if existing in allowed else gender_fallback or fallback)
        return output

    def translate_batch(self, segs: list[Segment]) -> dict[int, str]:
        input_items = []
        for s in segs:
            input_items.append({
                "id": s.id,
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "available_duration_ms": s.available_duration_ms,
                "max_words_hint": s.max_words_hint,
                "max_speech_units_hint": s.max_words_hint,
                "speaker": s.speaker,
                "source_text": s.source_text,
            })
        glossary_part = f"\nGlossary/xưng hô/thuật ngữ bắt buộc nếu có:\n{self.glossary}\n" if self.glossary else ""
        character_part = f"\nCharacter map / gender lock / quan hệ nhân vật BẮT BUỘC:\n{self.character_map}\n" if self.character_map else ""
        context_part = f"\nBối cảnh bắt buộc của video/câu chuyện để dịch đúng đại từ, quan hệ và thuật ngữ:\n{self.translation_context}\n" if self.translation_context else ""
        extra_part = f"\nUser custom instructions / style prompt:\n{self.extra_prompt}\n" if self.extra_prompt else ""
        prompt = f"""
Bạn là biên tập viên lồng tiếng chuyên nghiệp cho video short tốc độ nhanh.

Nhiệm vụ: dịch/adapt thoại từ {self.source_label} sang {self.target_label} để TTS đọc vừa timeline.

Luật bắt buộc:
- Đây là lời thoại để LỒNG TIẾNG, không phải phụ đề đọc bằng mắt.
- Không dịch word-by-word; ưu tiên câu ngắn, nói tự nhiên, có nhịp.
- Giữ nghĩa lõi, cảm xúc, tên riêng, quan hệ xưng hô, giới tính nhân vật và punchline.
- CỰC KỲ QUAN TRỌNG: Không tự đoán giới tính nếu source_text hoặc OCR thiếu ngữ cảnh.
- Quy tắc nguồn: {self.source_specific_rule}
- Nếu đã có Character map/gender lock: phải tuân thủ tuyệt đối. Nhân vật male không được dịch thành "cô ấy/chị ấy/bà ấy"; nhân vật female không được dịch thành "anh ấy/ông ấy".
- Nếu không chắc đại từ đang chỉ ai: ưu tiên dùng tên riêng/chức danh/quan hệ như "người đó", "đứa trẻ", "họ", "người nhà", thay vì đoán "anh ấy/cô ấy".
- Xưng hô phải nhất quán theo quan hệ và bối cảnh: bố/con, chị/em, cô/cháu, anh/em, ta/ngươi... Không tự đổi vai vế giữa các segment liền nhau.
- Mỗi item phải đọc vừa trong available_duration_ms.
- max_speech_units_hint là ngân sách {self.budget_unit_label}. Mục tiêu phải <= ngân sách, lý tưởng 70–90% nếu câu có nhiều dấu câu.
- Nếu timeline < 1500ms: dùng câu cực ngắn, 1 mệnh đề, bỏ từ đệm.
- Nếu timeline 1500–3000ms: tối đa 1–2 mệnh đề ngắn.
- Nếu timeline > 3000ms: vẫn tránh câu dài văn viết; chia nhịp bằng dấu phẩy/chấm hỏi hợp lý.
- Cắt theo thứ tự: trạng ngữ -> từ đệm -> giải thích phụ -> lặp ý. Không cắt tên riêng/quan hệ/xung đột chính.
- Không thêm ý mới, không làm đổi vai vế, không làm mềm câu chửi/đe dọa nếu nguồn đang gay gắt.
- Với tiếng Việt: chuyển toàn bộ chữ số Ả Rập thành chữ để TTS đọc đúng. Ví dụ: 2016 -> năm hai nghìn không trăm mười sáu; 15 đồng -> mười lăm đồng; 80% -> tám mươi phần trăm; 12:30 -> mười hai giờ ba mươi. Không để các ký tự số 0-9 trong output, trừ mã/biển số bắt buộc.
- Nếu input item có speaker dạng male_N/female_N thì PHẢI giữ nguyên bằng cách đặt [speaker] ở đầu text, ví dụ [male_1] Xin chào. Tag không tính vào ngân sách từ. Không tự đổi hoặc tự phát minh speaker.
- Quy tắc riêng cho ngôn ngữ đích:
{self.target_specific_rules or '- Dùng đúng ngôn ngữ đích đã yêu cầu và văn phong thoại tự nhiên.'}
- Output phải là JSON array thuần, mỗi phần tử đúng schema: {{"id": number, "text": string}}.
- Không markdown, không giải thích.
{glossary_part}{character_part}{context_part}{extra_part}
Input JSON:
{json.dumps(input_items, ensure_ascii=False, indent=2)}
""".strip()
        raw = self._call(prompt)
        arr = extract_json_array(raw)
        out: dict[int, str] = {}
        for item in arr:
            if "id" in item and "text" in item:
                out[int(item["id"])] = str(item["text"]).strip()
        return out

    def rewrite_shorter(self, seg: Segment, current_text: str, tts_duration_ms: int) -> str:
        extra_part = f"\nUser custom rewrite instructions:\n{self.rewrite_prompt}\n" if self.rewrite_prompt else ""
        character_part = f"\nCharacter map / gender lock / quan hệ nhân vật BẮT BUỘC:\n{self.character_map}\n" if self.character_map else ""
        context_part = f"\nBối cảnh bắt buộc của video/câu chuyện:\n{self.translation_context}\n" if self.translation_context else ""
        ratio = round(tts_duration_ms / max(1, seg.available_duration_ms), 3)
        target_words = max(1, int(max(1, seg.max_words_hint) * min(0.92, 1.0 / max(1.01, ratio))))
        prompt = f"""
Bạn là biên tập viên lồng tiếng video short. Câu hiện tại đã TTS thử và QUÁ DÀI.

Nhiệm vụ: rewrite ngắn hơn bằng {self.target_label}, đủ tự nhiên để đọc thành tiếng.
Ngôn ngữ nguồn: {self.source_label}. {self.source_specific_rule}

Thông số timing:
- Available duration: {seg.available_duration_ms} ms
- Current TTS duration: {tts_duration_ms} ms
- Too-long ratio: {ratio}
- Hard max speech units ({self.budget_unit_label}): {max(1, seg.max_words_hint - 1)}
- Target speech units nên dùng: <= {target_words}

Luật rewrite:
- Chỉ trả về câu thoại cuối cùng, không JSON, không quote, không giải thích.
- Phải ngắn hơn rõ rệt; nếu ratio > 1.25, cắt tối thiểu 25–40% số âm tiết.
- Giữ nghĩa lõi, cảm xúc, punchline, tên riêng, xưng hô và giới tính nhân vật.
- Không được đổi "anh ấy" thành "cô ấy" hoặc ngược lại nếu Character map/gender lock đã chỉ rõ.
- Nếu không chắc đại từ chỉ ai, dùng tên riêng/chức danh/quan hệ thay vì đoán giới tính.
- Cắt trạng ngữ/từ đệm/lặp ý trước. Không thêm ý mới.
- Ưu tiên câu nói đời thường/ngắn gọn, không văn viết.
- Với tiếng Việt: chuyển toàn bộ chữ số thành chữ, không để ký tự số 0-9 trong output trừ mã riêng bắt buộc.
- Nếu câu có nhiều mệnh đề, gom hoặc bỏ mệnh đề phụ ít quan trọng.
- Quy tắc riêng cho ngôn ngữ đích:
{self.target_specific_rules or '- Dùng đúng ngôn ngữ đích đã yêu cầu và văn phong thoại tự nhiên.'}
{character_part}{context_part}{extra_part}
Original source ({self.source_label}):
{seg.source_text}

Current {self.target_label}:
{current_text}
""".strip()
        raw = self._call(prompt).strip()
        raw = re.sub(r"^```.*?\n", "", raw, flags=re.S).strip()
        raw = re.sub(r"```$", "", raw).strip()
        # If model accidentally returns JSON, try common fields.
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                for k in ("text", "vi", "translation"):
                    if k in obj:
                        return str(obj[k]).strip()
        except Exception:
            pass
        return raw.strip().strip('"“”')

    def rewrite_shorter_batch(self, items: list[tuple[Segment, str, int]]) -> dict[int, str]:
        """Rewrite multiple overlong segments in one LLM call.

        Returns {segment_id: shorter_text}. Falls back to per-segment rewrite if JSON parsing fails.
        """
        if not items:
            return {}
        extra_part = f"\nUser custom rewrite instructions:\n{self.rewrite_prompt}\n" if self.rewrite_prompt else ""
        character_part = f"\nCharacter map / gender lock / quan hệ nhân vật BẮT BUỘC:\n{self.character_map}\n" if self.character_map else ""
        context_part = f"\nBối cảnh bắt buộc của video/câu chuyện:\n{self.translation_context}\n" if self.translation_context else ""
        payload = []
        for seg, current_text, tts_duration_ms in items:
            ratio = round(tts_duration_ms / max(1, seg.available_duration_ms), 3)
            payload.append({
                "id": seg.id,
                "speaker": seg.speaker,
                "start_ms": seg.start_ms,
                "original_end_ms": seg.original_end_ms or seg.end_ms,
                "available_end_ms": seg.available_end_ms,
                "available_duration_ms": seg.available_duration_ms,
                "max_words_hint": max(1, seg.max_words_hint - 1),
                "max_speech_units_hint": max(1, seg.max_words_hint - 1),
                "current_tts_duration_ms": tts_duration_ms,
                "too_long_ratio": ratio,
                "source_text": seg.source_text,
                "current_text": current_text,
            })

        prompt = f"""
Bạn là biên tập viên lồng tiếng video short. Các câu sau đã TTS thử hoặc bị ước lượng là QUÁ DÀI so với timeline.

Nhiệm vụ: rewrite hàng loạt sang {self.target_label} để ngắn hơn, vẫn tự nhiên khi đọc thành tiếng.
Ngôn ngữ nguồn: {self.source_label}. {self.source_specific_rule}

Yêu cầu bắt buộc:
- Output JSON array thuần, mỗi phần tử đúng schema: {{"id": number, "text": string}}.
- Chỉ rewrite các câu trong input, giữ nguyên id, không bỏ id.
- Không giải thích, không markdown.
- Giữ nghĩa lõi, cảm xúc, punchline, tên riêng, quan hệ xưng hô và giới tính nhân vật.
- Không đổi giới tính đại từ so với Character map/gender lock. Nếu mơ hồ, dùng tên riêng/chức danh thay vì anh ấy/cô ấy.
- Mỗi output phải <= max_speech_units_hint ({self.budget_unit_label}), tốt nhất 70–90% ngân sách nếu item có too_long_ratio > 1.15.
- Nếu too_long_ratio > 1.25: cắt mạnh 25–40% số âm tiết.
- Nếu too_long_ratio > 1.50: viết cực ngắn, chỉ giữ ý chính và cảm xúc.
- Cắt theo thứ tự: trạng ngữ -> từ đệm -> chi tiết phụ -> lặp ý. Không cắt thông tin làm đổi nghĩa.
- Câu phải là thoại nói được, không văn viết, không dùng câu quá dài nhiều mệnh đề.
- Quy tắc riêng cho ngôn ngữ đích:
{self.target_specific_rules or '- Dùng đúng ngôn ngữ đích đã yêu cầu và văn phong thoại tự nhiên.'}
{character_part}{context_part}{extra_part}
Input JSON:
{json.dumps(payload, ensure_ascii=False, indent=2)}
""".strip()
        raw = self._call(prompt)
        try:
            arr = extract_json_array(raw)
            out: dict[int, str] = {}
            for obj in arr:
                if isinstance(obj, dict) and "id" in obj and "text" in obj:
                    out[int(obj["id"])] = str(obj["text"]).strip().strip('"“”')
            return {k: v for k, v in out.items() if v}
        except Exception as batch_error:
            log(f"[LLM] Batch rewrite JSON parse failed, falling back to per-line rewrite: {batch_error}")
            out = {}
            for seg, current_text, tts_duration_ms in items:
                out[seg.id] = self.rewrite_shorter(seg, current_text, tts_duration_ms)
            return out


def translate_segments(
    segments: list[Segment],
    translator: Translator,
    translation_json: Optional[Path],
    workdir: Path,
    *,
    skip_translation: bool = False,
) -> None:
    if translation_json:
        by_id: dict[int, tuple[str, str]] = {}
        if translation_json.suffix.lower() in {".srt", ".vtt", ".ass", ".ssa", ".txt"}:
            translated_cues = {cue.id: cue for cue in parse_subtitle(translation_json)}
            for s in segments:
                matched = [translated_cues[cid] for cid in s.cue_ids if cid in translated_cues]
                if matched:
                    text = strip_subtitle_markup(" ".join(cue.text for cue in matched))
                    speaker = next((cue.speaker for cue in matched if cue.speaker), "")
                    by_id[s.id] = (text, speaker)
        else:
            data = json.loads(translation_json.read_text(encoding="utf-8-sig"))
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and "id" in item:
                        txt = item.get("text") or item.get("target_text") or item.get("vi") or item.get("adapted_text")
                        if txt:
                            by_id[int(item["id"])] = (str(txt).strip(), normalize_speaker_name(str(item.get("speaker") or "")))
            elif isinstance(data, dict):
                for key, value in data.items():
                    if isinstance(value, dict):
                        txt = value.get("text") or value.get("target_text") or value.get("vi") or value.get("adapted_text") or ""
                        speaker = normalize_speaker_name(str(value.get("speaker") or ""))
                    else:
                        txt, speaker = str(value), ""
                    by_id[int(key)] = (str(txt).strip(), speaker)
        for s in segments:
            translated_text, explicit_speaker = by_id.get(s.id, ("", ""))
            s.target_text = translated_text.strip()
            if explicit_speaker:
                s.speaker = explicit_speaker
            if not s.target_text:
                s.target_text = s.source_text
                s.notes.append("missing_translation_json_item_used_source")
            s.adapted_text = s.target_text
            normalize_segment_text_for_tts(s, translator.target_lang)
        return

    if skip_translation:
        log("[LLM] Translation skipped; using uploaded subtitle text directly while keeping LLM rewrite enabled.")
        for s in segments:
            s.target_text = s.source_text
            s.adapted_text = s.target_text
            normalize_segment_text_for_tts(s, translator.target_lang)
            s.notes.append("translation_skipped_used_subtitle_text")
        return

    if translator.provider == "none":
        # Debug/offline mode: use source text as target. Useful for testing TTS/timeline only.
        for s in segments:
            s.target_text = s.source_text
            s.adapted_text = s.target_text
            normalize_segment_text_for_tts(s, translator.target_lang)
            s.notes.append("llm_provider_none_used_source_text")
        export_translation_template(segments, workdir / "translation_template.json")
        return

    for i in range(0, len(segments), translator.batch_size):
        batch = segments[i:i + translator.batch_size]
        log(f"[LLM] Translating/adapting batch {i // translator.batch_size + 1} ({len(batch)} segments)...")
        mapping = translator.translate_batch(batch)
        for s in batch:
            s.target_text = mapping.get(s.id, "").strip() or s.source_text
            s.adapted_text = s.target_text
            normalize_segment_text_for_tts(s, translator.target_lang)
            if s.target_text == s.source_text:
                s.notes.append("translation_missing_used_source")
        # polite pause for hosted APIs
        time.sleep(0.2)


def export_translation_template(segments: list[Segment], path: Path) -> None:
    arr = []
    for s in segments:
        arr.append({
            "id": s.id,
            "start_ms": s.start_ms,
            "end_ms": s.end_ms,
            "original_end_ms": s.original_end_ms or s.end_ms,
            "available_end_ms": s.available_end_ms,
            "available_duration_ms": s.available_duration_ms,
            "max_words_hint": s.max_words_hint,
            "speaker": normalize_speaker_name(s.speaker) or "default",
            "source_text": s.source_text,
            "zh": s.source_text,
            "text": f"[{normalize_speaker_name(s.speaker)}] " if normalize_speaker_name(s.speaker) else "",
        })
    path.write_text(json.dumps(arr, ensure_ascii=False, indent=2), encoding="utf-8")


# -----------------------------
# FFmpeg helpers
# -----------------------------

def ffprobe_duration_ms(path: Path) -> int:
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]
    p = run_cmd(cmd, check=False, capture=True)
    val = (p.stdout or "").strip()
    if val and val.upper() != "N/A":
        try:
            return int(float(val) * 1000)
        except ValueError:
            pass

    # WAV fallback. Some generated/silent WAVs can report format duration as N/A.
    try:
        with wave.open(str(path), "rb") as wf:
            if wf.getframerate() > 0:
                return int(wf.getnframes() * 1000 / wf.getframerate())
    except Exception:
        pass

    # Stream duration fallback.
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "stream=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]
    p = run_cmd(cmd, check=False, capture=True)
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if line and line.upper() != "N/A":
            try:
                return int(float(line) * 1000)
            except ValueError:
                continue
    return 0


def ffprobe_has_audio(path: Path) -> bool:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)
    ]
    p = run_cmd(cmd, check=False, capture=True)
    return p.returncode == 0 and "audio" in p.stdout


_AMIX_NORMALIZE_SUPPORT: Optional[bool] = None


def ffmpeg_amix_supports_normalize() -> bool:
    """Return True if the installed FFmpeg amix filter accepts normalize=0.

    Some server builds are old enough that amix has inputs/duration/weights but
    not the normalize option. In that case using normalize=0 crashes the whole
    pipeline with: Option 'normalize' not found.
    """
    global _AMIX_NORMALIZE_SUPPORT
    if _AMIX_NORMALIZE_SUPPORT is not None:
        return _AMIX_NORMALIZE_SUPPORT

    p = run_cmd(["ffmpeg", "-hide_banner", "-h", "filter=amix"], check=False, capture=True)
    help_text = (p.stdout or "") + "\n" + (p.stderr or "")
    _AMIX_NORMALIZE_SUPPORT = "normalize" in help_text
    if not _AMIX_NORMALIZE_SUPPORT:
        log("[WARN] This FFmpeg build does not support amix normalize=0; using legacy amix syntax.")
    return _AMIX_NORMALIZE_SUPPORT


def amix_filter(inputs: int = 2, duration: str = "first") -> str:
    # dropout_transition=0 avoids gradual volume changes when one input ends.
    expr = f"amix=inputs={inputs}:duration={duration}:dropout_transition=0"
    if ffmpeg_amix_supports_normalize():
        expr += ":normalize=0"
    return expr


def _frame_rms_active_bounds(y: Any, sr: int, threshold_db: float = -50.0) -> Optional[tuple[int, int]]:
    import numpy as np
    arr = np.asarray(y, dtype=np.float32)
    if arr.size == 0:
        return None
    if arr.ndim == 2:
        mono = np.mean(arr, axis=1)
    else:
        mono = arr.reshape(-1)
    if mono.size == 0:
        return None

    # Use frame RMS, not ffmpeg silenceremove stop_periods=1. The ffmpeg
    # variant can cut at the first internal pause in a long TTS sentence.
    frame = max(1, int(sr * 0.010))
    hop = frame
    threshold = float(10 ** (threshold_db / 20.0))
    active_frames: list[int] = []
    for i in range(0, mono.size, hop):
        chunk = mono[i:i + frame]
        if chunk.size == 0:
            continue
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        if rms >= threshold:
            active_frames.append(i)
    if not active_frames:
        return None
    start = active_frames[0]
    end = min(mono.size, active_frames[-1] + frame)
    return start, end


def trim_silence(in_wav: Path, out_wav: Path) -> None:
    """Trim leading/trailing silence only; preserve internal pauses.

    The previous ffmpeg silenceremove command used stop_periods=1. On long
    multi-sentence TTS, a normal pause can be treated as the end and the rest
    of the sentence is discarded. This Python trim measures first/last active
    frame and keeps everything in between.
    """
    try:
        import soundfile as sf  # type: ignore
        import numpy as np
        y, sr = sf.read(str(in_wav), dtype="float32", always_2d=True)
        raw_len = int(y.shape[0])
        bounds = _frame_rms_active_bounds(y, sr, threshold_db=-50.0)
        if bounds is None:
            shutil.copyfile(in_wav, out_wav)
            return
        keep_start = int(sr * 0.030)
        keep_end = int(sr * 0.080)
        start = max(0, bounds[0] - keep_start)
        end = min(raw_len, bounds[1] + keep_end)

        # Safety: never let trimming delete most of a generated utterance.
        # Long TTS often contains pauses; aggressive trim must not collapse it.
        if raw_len > 0 and (end - start) < raw_len * 0.35:
            shutil.copyfile(in_wav, out_wav)
            return
        sf.write(str(out_wav), y[start:end], sr)
    except Exception as e:
        log(f"[WARN] Python silence trim failed for {in_wav.name}: {e}; using raw WAV.")
        shutil.copyfile(in_wav, out_wav)


def atempo_chain(speed: float) -> str:
    # FFmpeg atempo supports 0.5..100 in newer builds, but 0.5..2.0 is safest.
    vals: list[float] = []
    remain = speed
    while remain > 2.0:
        vals.append(2.0)
        remain /= 2.0
    while remain < 0.5:
        vals.append(0.5)
        remain /= 0.5
    vals.append(remain)
    return ",".join(f"atempo={v:.6f}" for v in vals)


def change_tempo(in_wav: Path, out_wav: Path, speed: float) -> None:
    af = atempo_chain(speed)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(in_wav), "-af", af, str(out_wav)]
    run_cmd(cmd)


def convert_to_wav_mono_48k(in_audio: Path, out_wav: Path) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(in_audio), "-ac", "1", "-ar", "48000", "-sample_fmt", "s16", str(out_wav)
    ]
    run_cmd(cmd)


# -----------------------------
# VoxCPM2 TTS adapter
# -----------------------------

def _supported_kwargs(fn: Callable[..., Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        sig = inspect.signature(fn)
    except Exception:
        return kwargs
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    if has_var_kw:
        return kwargs
    return {k: v for k, v in kwargs.items() if k in sig.parameters}


class TTSBackend:
    def synthesize(self, text: str, out_wav: Path, speaker: str = "default") -> None:
        raise NotImplementedError


class CommandTTS(TTSBackend):
    def __init__(self, template: str, tmpdir: Path):
        self.template = template
        self.tmpdir = tmpdir

    def synthesize(self, text: str, out_wav: Path, speaker: str = "default") -> None:
        text_file = self.tmpdir / f"tts_text_{out_wav.stem}.txt"
        text_file.write_text(text, encoding="utf-8")
        cmd_str = self.template.format(
            text=shlex.quote(text),
            text_file=shlex.quote(str(text_file)),
            out_wav=shlex.quote(str(out_wav)),
            speaker=shlex.quote(speaker),
        )
        p = subprocess.run(cmd_str, shell=True)
        if p.returncode != 0:
            raise RuntimeError(f"Command failed: {cmd_str}")
        if not out_wav.exists() or out_wav.stat().st_size == 0:
            raise RuntimeError(f"TTS command did not create output WAV: {out_wav}")


class EdgeTTSTTS(TTSBackend):
    """Microsoft Edge online TTS backend via rany2/edge-tts.

    Edge TTS is a cloud/websocket service. It can intermittently return
    NoAudioReceived when requests are too frequent or the connection is flaky.
    This backend therefore retries, adds an optional delay between requests,
    sanitizes text, and falls back to an alternate Vietnamese voice before
    failing the segment.
    """

    def __init__(
        self,
        *,
        voice: str = "vi-VN-HoaiMyNeural",
        rate: str = "+0%",
        volume: str = "+0%",
        pitch: str = "+0Hz",
        tmpdir: Path,
        retries: int = 4,
        retry_delay_sec: float = 2.5,
        per_request_delay_sec: float = 0.8,
        fallback_voice: str = "vi-VN-NamMinhNeural",
    ):
        self.voice = (voice or "vi-VN-HoaiMyNeural").strip()
        self.rate = self._clean_percent(rate, "+0%")
        self.volume = self._clean_percent(volume, "+0%")
        self.pitch = self._clean_pitch(pitch, "+0Hz")
        self.tmpdir = tmpdir
        self.retries = max(1, int(retries or 1))
        self.retry_delay_sec = max(0.0, float(retry_delay_sec or 0.0))
        self.per_request_delay_sec = max(0.0, float(per_request_delay_sec or 0.0))
        self.fallback_voice = (fallback_voice or "").strip()
        self._logged = False
        self._last_request_ts = 0.0

    @staticmethod
    def _clean_percent(value: str, default: str) -> str:
        v = (value or default).strip()
        if re.fullmatch(r"[+-]?\d+%", v):
            if not v.startswith(("+", "-")):
                v = "+" + v
            return v
        return default

    @staticmethod
    def _clean_pitch(value: str, default: str) -> str:
        v = (value or default).strip()
        if re.fullmatch(r"[+-]?\d+(Hz|st)", v, flags=re.I):
            if not v.startswith(("+", "-")):
                v = "+" + v
            return v
        return default

    @staticmethod
    def _sanitize_text(text: str) -> str:
        t = text or ""
        # Edge TTS can be touchy with some Unicode punctuation/control chars.
        t = re.sub(r"[\u0000-\u001F\u007F]", " ", t)
        t = t.replace("…", "...").replace("—", ", ").replace("–", ", ")
        t = t.replace("“", """).replace("”", """).replace("‘", "'").replace("’", "'")
        t = re.sub(r"\s+", " ", t).strip()
        return t or "..."

    def _candidate_voices(self) -> list[str]:
        voices = [self.voice]
        if self.fallback_voice and self.fallback_voice not in voices:
            voices.append(self.fallback_voice)
        # A final known Vietnamese fallback.
        for v in ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"):
            if v not in voices:
                voices.append(v)
        return voices

    def synthesize(self, text: str, out_wav: Path, speaker: str = "default") -> None:
        if not self._logged:
            log(
                f"[TTS] Using edge-tts voice={self.voice} rate={self.rate} volume={self.volume} "
                f"pitch={self.pitch} retries={self.retries} request_delay={self.per_request_delay_sec}s"
            )
            self._logged = True
        try:
            import edge_tts  # type: ignore
        except Exception as e:
            raise RuntimeError("edge-tts is not installed. Run: pip install edge-tts") from e

        import asyncio
        import time

        clean_text = self._sanitize_text(text)
        errors: list[str] = []

        async def _save_once(mp3_path: Path, voice: str) -> None:
            communicate = edge_tts.Communicate(
                clean_text,
                voice=voice,
                rate=self.rate,
                volume=self.volume,
                pitch=self.pitch,
            )
            # save() is still used, but wrapped with retry + pacing.
            await communicate.save(str(mp3_path))

        for attempt in range(1, self.retries + 1):
            voice = self._candidate_voices()[min(attempt - 1, len(self._candidate_voices()) - 1)]
            mp3_path = self.tmpdir / f"{out_wav.stem}_edge_try{attempt}.mp3"
            try:
                elapsed = time.monotonic() - self._last_request_ts
                if self.per_request_delay_sec > 0 and elapsed < self.per_request_delay_sec:
                    time.sleep(self.per_request_delay_sec - elapsed)
                self._last_request_ts = time.monotonic()

                if mp3_path.exists():
                    mp3_path.unlink()

                asyncio.run(_save_once(mp3_path, voice))

                if not mp3_path.exists() or mp3_path.stat().st_size < 256:
                    raise RuntimeError(f"edge-tts produced empty/small audio file: {mp3_path}")

                cmd = [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(mp3_path),
                    "-vn", "-ac", "1", "-ar", "48000",
                    "-c:a", "pcm_s16le",
                    str(out_wav),
                ]
                run_cmd(cmd)
                if not out_wav.exists() or out_wav.stat().st_size == 0:
                    raise RuntimeError(f"edge-tts conversion did not create WAV: {out_wav}")
                return

            except Exception as e:
                err = f"try={attempt}/{self.retries} voice={voice}: {e}"
                errors.append(err)
                log(f"[WARN] edge-tts failed {out_wav.name} {err}")
                if attempt < self.retries and self.retry_delay_sec > 0:
                    time.sleep(self.retry_delay_sec * attempt)

        raise RuntimeError(
            f"edge-tts synthesis failed for {out_wav.name} after {self.retries} tries. "
            f"Text={clean_text[:120]!r}. Errors: " + " | ".join(errors[-4:])
        )


def _audio_to_numpy(wav: Any) -> Any:
    """Normalize common VoxCPM wrapper outputs into a soundfile-compatible array."""
    import numpy as np
    # Some wrappers return (wav, sr) or {audio/wav, sample_rate}.
    if isinstance(wav, dict):
        for k in ("wav", "audio", "samples", "data"):
            if k in wav:
                wav = wav[k]
                break
    if isinstance(wav, tuple) and len(wav) == 2:
        a, b = wav
        # Prefer the array-like side over sample-rate/int side.
        if isinstance(a, (int, float)):
            wav = b
        else:
            wav = a
    try:
        import torch  # type: ignore
        if isinstance(wav, torch.Tensor):
            wav = wav.detach().float().cpu().numpy()
    except Exception:
        pass
    if isinstance(wav, list) and wav and not isinstance(wav[0], (int, float)):
        wav = np.concatenate([np.asarray(x).reshape(-1) for x in wav])
    arr = np.asarray(wav, dtype=np.float32)
    arr = np.squeeze(arr)
    if arr.ndim == 2 and arr.shape[0] <= 8 and arr.shape[1] > arr.shape[0]:
        arr = arr.T
    if arr.ndim > 2:
        arr = arr.reshape(-1)
    # Guard against accidental int-scale float arrays.
    m = float(np.max(np.abs(arr))) if arr.size else 0.0
    if m > 10.0:
        arr = arr / max(m, 1.0) * 0.98
    return arr.astype(np.float32, copy=False)



def audio_stats(arr: Any, sr: int) -> tuple[int, float, float, int]:
    """Return duration_ms, rms, peak, num_samples for a generated waveform."""
    import numpy as np
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim == 2:
        # soundfile accepts (samples, channels); stats use mono average.
        mono = a.mean(axis=1) if a.shape[0] >= a.shape[-1] else a.mean(axis=0)
    else:
        mono = a.reshape(-1)
    n = int(mono.size)
    if n <= 0 or sr <= 0:
        return 0, 0.0, 0.0, n
    rms = float(np.sqrt(np.mean(mono * mono)))
    peak = float(np.max(np.abs(mono)))
    dur = int(n * 1000 / sr)
    return dur, rms, peak, n


def validate_generated_audio(arr: Any, sr: int, *, label: str = "") -> None:
    dur, rms, peak, n = audio_stats(arr, sr)
    if n <= 0 or dur < 120:
        raise RuntimeError(f"Generated TTS audio is empty/too short{label}: duration={dur}ms samples={n}")
    if peak < 1e-5 or rms < 1e-6:
        raise RuntimeError(f"Generated TTS audio is silent{label}: duration={dur}ms rms={rms:.8f} peak={peak:.8f}")


def seed_all(seed: int) -> None:
    """Best-effort deterministic seeding before each TTS generation."""
    if seed is None or int(seed) < 0:
        return
    seed = int(seed)
    random.seed(seed)
    try:
        import numpy as np  # type: ignore
        np.random.seed(seed % (2**32 - 1))
    except Exception:
        pass
    try:
        import torch  # type: ignore
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except Exception:
        pass


def prepare_reference_audio(reference_audio: str, workdir: Path, speaker: str = "default") -> str:
    """Convert a user-uploaded reference into a stable mono WAV for cloning.

    VoxCPM can usually read many formats, but a clean mono WAV avoids extractor
    variability across mp3/m4a inputs and improves timbre consistency.
    """
    if not reference_audio:
        return ""
    src = Path(reference_audio)
    if not src.exists():
        log(f"[WARN] Reference audio not found: {src}")
        return reference_audio
    safe_speaker = normalize_speaker_name(speaker) or "default"
    out = workdir / f"reference_voice_{safe_speaker}_16k_mono.wav"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vn", "-ac", "1", "-ar", "16000",
        "-af", "loudnorm=I=-20:TP=-3:LRA=7",
        "-c:a", "pcm_s16le",
        str(out),
    ]
    try:
        run_cmd(cmd)
        log(f"[TTS] Prepared reference audio: {out}")
        return str(out)
    except Exception as e:
        log(f"[WARN] Could not preprocess reference audio; using original. Reason: {e}")
        return reference_audio


def load_voice_references(path: Optional[Path]) -> dict[str, dict[str, str]]:
    """Load the UI-generated speaker-to-reference manifest."""
    if not path:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    refs: dict[str, dict[str, str]] = {}
    items = data if isinstance(data, list) else data.get("voices", [])
    for item in items:
        if not isinstance(item, dict):
            continue
        speaker = normalize_speaker_name(str(item.get("speaker") or item.get("name") or ""))
        audio = str(item.get("audio") or item.get("reference_audio") or "").strip()
        if speaker and audio:
            refs[speaker] = {
                "audio": audio,
                "text": str(item.get("text") or item.get("reference_text") or "").strip(),
            }
    return refs


def build_controlled_text(text: str, voice_description: str, reference_audio: str, strict_voice_lock: bool) -> str:
    """Return text sent to VoxCPM.

    Important: when reference_wav_path is used, do NOT automatically prepend
    a generic English voice-lock instruction. VoxCPM2 already uses the
    reference audio for timbre; adding a vague instruction before every short
    sentence can make generation unstable or fail silently on some versions.
    Only prepend a style tag when the user explicitly provides one.
    """
    desc = (voice_description or "").strip()
    if desc:
        return f"({desc}) {text}"
    return text

class VoxCPMTTS(TTSBackend):
    def __init__(
        self,
        model_name: str,
        *,
        cfg_value: float,
        inference_timesteps: int,
        voice_description: str = "",
        reference_audio: str = "",
        reference_text: str = "",
        voice_references: Optional[dict[str, dict[str, str]]] = None,
        clone_mode: str = "auto",
        tts_seed: int = 1234,
        strict_voice_lock: bool = True,
        load_denoiser: bool = False,
    ):
        self.model_name = model_name
        self.cfg_value = cfg_value
        self.inference_timesteps = inference_timesteps
        self.voice_description = voice_description
        self.reference_audio = reference_audio
        self.reference_text = reference_text
        self.voice_references = voice_references or {}
        self.clone_mode = clone_mode or "auto"
        self.tts_seed = int(tts_seed)
        self.strict_voice_lock = bool(strict_voice_lock)
        self.load_denoiser = load_denoiser
        self.model: Any = None
        self.sample_rate: int = 48000
        self.api_kind: str = ""
        self._logged_voice_routes: set[tuple[str, str]] = set()

    def _resolve_reference(self, speaker: str) -> tuple[str, str, str]:
        requested = normalize_speaker_name(speaker)
        resolved = requested
        ref = self.voice_references.get(requested) if requested else None
        if not ref and requested:
            fallback = f"{requested.split('_', 1)[0]}_1"
            ref = self.voice_references.get(fallback)
            if ref:
                resolved = fallback
        if not ref and self.reference_audio:
            resolved = "default"
            ref = {"audio": self.reference_audio, "text": self.reference_text}
        if not ref:
            resolved = "none"
            ref = {"audio": "", "text": ""}
        route = (requested or "default", resolved)
        if route not in self._logged_voice_routes:
            log(f"[TTS] Speaker route {route[0]} -> {route[1]}")
            self._logged_voice_routes.add(route)
        return resolved, ref.get("audio", ""), ref.get("text", "")

    def _load(self) -> None:
        if self.model is not None:
            return
        log(f"[TTS] Loading VoxCPM model: {self.model_name}")
        # Current PyPI example: from voxcpm import VoxCPM; VoxCPM.from_pretrained("openbmb/VoxCPM2")
        try:
            from voxcpm import VoxCPM  # type: ignore
            kwargs = _supported_kwargs(VoxCPM.from_pretrained, {
                "load_denoiser": self.load_denoiser,
            })
            self.model = VoxCPM.from_pretrained(self.model_name, **kwargs)
            self.api_kind = "VoxCPM.generate"
            self.sample_rate = int(getattr(getattr(self.model, "tts_model", None), "sample_rate", 48000))
            return
        except Exception as e1:
            log(f"[TTS] VoxCPM import/load failed, trying VoxCPM2 class. Reason: {e1}")
        try:
            from voxcpm import VoxCPM2  # type: ignore
            kwargs = _supported_kwargs(VoxCPM2.from_pretrained, {})
            self.model = VoxCPM2.from_pretrained(self.model_name, **kwargs)
            self.api_kind = "VoxCPM2"
            self.sample_rate = int(getattr(getattr(self.model, "tts_model", None), "sample_rate", 48000))
            return
        except Exception as e2:
            raise RuntimeError(
                "Cannot load VoxCPM/VoxCPM2. Install voxcpm or use --tts-backend command. "
                f"Last error: {e2}"
            ) from e2

    def synthesize(self, text: str, out_wav: Path, speaker: str = "default") -> None:
        self._load()
        assert self.model is not None
        import soundfile as sf  # type: ignore

        seed_all(self.tts_seed)
        _, reference_audio, reference_text = self._resolve_reference(speaker)
        text_for_tts = build_controlled_text(text, self.voice_description, reference_audio, self.strict_voice_lock)

        # Preferred current API. VoxCPM2's official generate() returns a 1-D
        # float32 waveform; sample rate is model.tts_model.sample_rate.
        if hasattr(self.model, "generate"):
            mode = (self.clone_mode or "auto").lower()
            if mode not in {"auto", "reference", "prompt", "hifi", "none"}:
                mode = "auto"
            use_reference = bool(reference_audio) and mode in {"auto", "reference", "hifi"}
            use_prompt = bool(reference_audio and reference_text) and mode in {"auto", "prompt", "hifi"}

            sr = int(getattr(getattr(self.model, "tts_model", None), "sample_rate", self.sample_rate))
            base_kwargs = {
                "cfg_value": self.cfg_value,
                "inference_timesteps": self.inference_timesteps,
                "normalize": True,
                "retry_badcase": True,
                "retry_badcase_max_times": 3,
            }

            # Build candidate calls. The first candidate is the desired mode.
            # Later candidates are safety fallbacks so a single bad reference/style
            # setting does not make the whole dub track silent.
            candidates: list[tuple[str, dict[str, Any]]] = []
            desired: dict[str, Any] = {"text": text_for_tts, **base_kwargs}
            if use_reference:
                desired["reference_wav_path"] = reference_audio
            if use_prompt:
                desired["prompt_wav_path"] = reference_audio
                desired["prompt_text"] = reference_text
            candidates.append((f"mode={mode}", desired))

            # If the controlled/style text fails, try plain text with the same reference.
            if text_for_tts != text and use_reference:
                candidates.append(("reference_plain_text", {"text": text, "reference_wav_path": reference_audio, **base_kwargs}))

            # If hifi/prompt mode fails, try reference-only. This is often more stable
            # unless prompt_text is an exact transcript.
            if reference_audio and mode in {"auto", "prompt", "hifi"}:
                candidates.append(("reference_only", {"text": text, "reference_wav_path": reference_audio, **base_kwargs}))

            # Final fallback: no reference. Better audible output than silent output.
            candidates.append(("plain_no_reference", {"text": text, **base_kwargs}))

            if reference_audio and not self.api_kind.endswith(":ref_logged"):
                log(
                    "[TTS] Voice clone mode="
                    f"{mode}; reference_wav_path={'yes' if use_reference else 'no'}; "
                    f"prompt_wav_path={'yes' if use_prompt else 'no'}; "
                    f"seed={self.tts_seed if self.tts_seed >= 0 else 'off'}"
                )
                self.api_kind += ":ref_logged"

            last_error: Optional[Exception] = None
            for label, kwargs in candidates:
                try:
                    # Keep seed stable for reproducibility, but offset fallback attempts
                    # so a bad sample is not reproduced exactly.
                    seed_all(self.tts_seed + len(str(label)) if self.tts_seed >= 0 else self.tts_seed)
                    gen_kwargs = _supported_kwargs(self.model.generate, kwargs)
                    wav = self.model.generate(**gen_kwargs)
                    wav = _audio_to_numpy(wav)
                    validate_generated_audio(wav, sr, label=f" ({label})")
                    dur, rms, peak, _ = audio_stats(wav, sr)
                    log(f"[TTS] Generated {out_wav.name}: {dur}ms rms={rms:.6f} peak={peak:.6f} via {label}")
                    sf.write(str(out_wav), wav, sr)
                    return
                except Exception as exc:
                    last_error = exc
                    log(f"[WARN] TTS generation failed for {out_wav.name} via {label}: {exc}")
                    continue

            raise RuntimeError(f"All VoxCPM generation attempts failed for {out_wav.name}: {last_error}")

        # Some community wrappers expose synthesize/clone.
        if hasattr(self.model, "synthesize"):
            kwargs = {
                "text": text_for_tts,
                "voice_description": self.voice_description or None,
                "style": self.voice_description or None,
                "reference_audio": reference_audio or None,
                "prompt_audio": reference_audio or None,
                "reference_wav_path": reference_audio or None,
                "prompt_wav_path": reference_audio or None if reference_text else None,
                "prompt_text": reference_text or None,
                "reference_text": reference_text or None,
            }
            kwargs = {k: v for k, v in kwargs.items() if v is not None}
            syn_kwargs = _supported_kwargs(self.model.synthesize, kwargs)
            wav = self.model.synthesize(**syn_kwargs)
            wav = _audio_to_numpy(wav)
            sf.write(str(out_wav), wav, self.sample_rate)
            return

        raise RuntimeError("Loaded VoxCPM model has no known generate/synthesize method")


# -----------------------------
# TTS pass: synthesize, trim, fit
# -----------------------------

def _mark_final_timing(seg: Segment) -> None:
    fitted = int(seg.fitted_duration_ms or seg.tts_duration_ms or 0)
    actual_end = int(seg.start_ms + fitted)
    original_end = int(seg.original_end_ms or seg.end_ms)
    seg.actual_audio_end_ms = actual_end
    seg.over_original_end_ms = max(0, actual_end - original_end)
    seg.over_available_end_ms = max(0, actual_end - int(seg.available_end_ms or original_end))
    seg.over_next_start = bool(seg.next_start_ms is not None and actual_end > int(seg.next_start_ms))
    # Final JSON intentionally uses end_ms as the real audio end.
    # original_end_ms preserves the subtitle's original boundary.
    seg.end_ms = actual_end


def estimate_min_plausible_tts_duration_ms(text: str) -> int:
    # Conservative lower bound. Vietnamese: roughly one written word ~= one syllable.
    # Even extremely fast speech rarely makes a 40-word sentence fit into <2s.
    words = re.findall(r"[\wÀ-ỹ]+", text, flags=re.UNICODE)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    units = max(len(words), int(len(cjk) * 0.65))
    if units <= 0:
        return 0
    return int(max(250, units * 105))


def duration_is_implausibly_short(text: str, measured_ms: int, min_ratio: float = 0.45) -> tuple[bool, int]:
    min_ms = estimate_min_plausible_tts_duration_ms(text)
    if min_ms <= 0:
        return False, min_ms
    return measured_ms < int(min_ms * min_ratio), min_ms


def _synth_measure(
    seg: Segment,
    text: str,
    tts: TTSBackend,
    raw_dir: Path,
    trim_dir: Path,
    attempt_label: str,
) -> tuple[Path, int, float]:
    raw = raw_dir / f"seg_{seg.id:04d}_{attempt_label}.wav"
    trimmed = trim_dir / f"seg_{seg.id:04d}_{attempt_label}.wav"
    tts.synthesize(text, raw, speaker=seg.speaker)
    raw_dur_ms = ffprobe_duration_ms(raw)
    trim_silence(raw, trimmed)
    dur_ms = ffprobe_duration_ms(trimmed)

    # If trimming removed too much, keep raw. This specifically prevents the
    # "long sentence but 178ms duration" failure mode caused by internal pauses.
    if raw_dur_ms > 0 and dur_ms < raw_dur_ms * 0.35:
        log(f"[WARN] Trim removed too much for id={seg.id}: raw={raw_dur_ms}ms trimmed={dur_ms}ms; using raw.")
        shutil.copyfile(raw, trimmed)
        dur_ms = raw_dur_ms

    suspicious, min_ms = duration_is_implausibly_short(text, dur_ms)
    seg.raw_tts_duration_ms = raw_dur_ms
    seg.trim_removed_ms = max(0, raw_dur_ms - dur_ms)
    seg.min_plausible_duration_ms = min_ms
    seg.tts_truncated_suspected = bool(suspicious)
    if suspicious:
        note = f"tts_duration_implausibly_short: measured={dur_ms}ms min_plausible={min_ms}ms"
        if note not in seg.notes:
            seg.notes.append(note)
        log(f"[WARN] {note}; id={seg.id}. Will force rewrite/retry instead of accepting.")

    ratio = dur_ms / max(1, seg.available_duration_ms)
    return trimmed, dur_ms, ratio


def _accept_segment(
    seg: Segment,
    *,
    text: str,
    src_wav: Path,
    measured_duration_ms: int,
    ratio: float,
    method: str,
    fit_dir: Path,
    speed: Optional[float] = None,
    status: str = "ok",
    note: str = "",
) -> None:
    seg.adapted_text = text
    seg.tts_duration_ms = measured_duration_ms
    seg.fit_ratio = round(ratio, 4)
    seg.fit_method = method
    seg.status = status

    if speed and abs(speed - 1.0) > 0.001:
        fitted = fit_dir / f"seg_{seg.id:04d}_{method.replace('.', '_')}.wav"
        change_tempo(src_wav, fitted, speed)
        seg.wav_path = str(fitted)
        seg.fitted_duration_ms = ffprobe_duration_ms(fitted)
    else:
        seg.wav_path = str(src_wav)
        seg.fitted_duration_ms = measured_duration_ms

    if note:
        seg.notes.append(note)
    _mark_final_timing(seg)


def _fallback_overlong_segment(
    seg: Segment,
    *,
    text: str,
    src_wav: Path,
    measured_duration_ms: int,
    ratio: float,
    fit_dir: Path,
    emergency_atempo: float,
    force_fit: bool,
) -> None:
    if seg.tts_truncated_suspected and not force_fit:
        _accept_segment(
            seg,
            text=text,
            src_wav=src_wav,
            measured_duration_ms=measured_duration_ms,
            ratio=ratio,
            method="suspected_truncated_manual_review",
            fit_dir=fit_dir,
            status="manual_review",
            note="TTS output duration is implausibly short for the text; likely truncated or over-trimmed. Try smaller segment, different TTS settings, or force-fit only after listening.",
        )
        return

    if ratio <= emergency_atempo:
        _accept_segment(
            seg,
            text=text,
            src_wav=src_wav,
            measured_duration_ms=measured_duration_ms,
            ratio=ratio,
            method=f"emergency_atempo_{ratio:.3f}",
            fit_dir=fit_dir,
            speed=ratio,
            note="used_emergency_atempo_after_batch_rewrite_failed_or_unavailable",
        )
        return

    if force_fit:
        _accept_segment(
            seg,
            text=text,
            src_wav=src_wav,
            measured_duration_ms=measured_duration_ms,
            ratio=ratio,
            method=f"force_atempo_{ratio:.3f}",
            fit_dir=fit_dir,
            speed=ratio,
            note="force_fit_may_sound_fast",
        )
        return

    _accept_segment(
        seg,
        text=text,
        src_wav=src_wav,
        measured_duration_ms=measured_duration_ms,
        ratio=ratio,
        method=f"too_long_ratio_{ratio:.3f}",
        fit_dir=fit_dir,
        status="manual_review",
        note="tts_too_long_after_batch_rewrite_no_force_fit",
    )


def count_speech_units(text: str, target_lang: str = "") -> int:
    """Estimate spoken units without assuming every language separates words.

    Khmer and Myanmar commonly contain several spoken units inside one
    whitespace token, so their script bases are a safer timing proxy.
    """
    text, _ = split_speaker_tag((text or "").strip())
    if not text:
        return 0
    code, _, _ = target_language_profile(target_lang)
    if code == "km":
        units = 0
        after_coeng = False
        for char in text:
            point = ord(char)
            if point == 0x17D2:  # COENG: following consonant belongs to the same cluster.
                after_coeng = True
                continue
            if 0x1780 <= point <= 0x17B3:
                if not after_coeng:
                    units += 1
                after_coeng = False
            elif not char.isspace():
                after_coeng = False
        return units
    if code == "my":
        units = 0
        after_virama = False
        for char in text:
            point = ord(char)
            if point == 0x1039:  # VIRAMA: stacked consonant remains in one cluster.
                after_virama = True
                continue
            in_myanmar_block = (0x1000 <= point <= 0x109F) or (0xAA60 <= point <= 0xAA7F) or (0xA9E0 <= point <= 0xA9FF)
            if in_myanmar_block and char.isalpha():
                if not after_virama:
                    units += 1
                after_virama = False
            elif not char.isspace():
                after_virama = False
        return units
    if code in {"zh", "ja"} or re.search(r"[\u3400-\u9fff\u3040-\u30ff]", text):
        return len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff]", text))
    words = re.findall(r"[\wÀ-ỹ]+", text, flags=re.UNICODE)
    if words:
        return len(words)
    return len(re.sub(r"[\s，。！？,.!?;:、]", "", text))


def pre_rewrite_by_text_budget(segments: list[Segment], translator: Translator) -> None:
    """Before spending GPU time on TTS, shorten translations that already exceed
    the word/syllable budget. This catches obvious failures from the translate
    pass and makes auto-rewrite feel immediate.
    """
    if not translator.enabled():
        return
    items: list[tuple[Segment, str, int]] = []
    for seg in segments:
        text = seg.adapted_text or seg.target_text or seg.source_text
        units = count_speech_units(text, translator.target_lang)
        if seg.max_words_hint > 0 and units > max(2, int(seg.max_words_hint * 1.12)):
            # Fake duration only for prompting severity. Real duration is measured after TTS.
            ratio = units / max(1, seg.max_words_hint)
            fake_ms = int(max(seg.available_duration_ms + 1, seg.available_duration_ms * ratio * 1.08))
            seg.notes.append(f"pre_rewrite_text_budget_units={units}_hint={seg.max_words_hint}")
            items.append((seg, text, fake_ms))
    if not items:
        return
    log(f"[LLM] Pre-rewriting {len(items)} segments that exceed text budget before TTS...")
    rewritten = translator.rewrite_shorter_batch(items)
    for seg, old_text, _ in items:
        new_text = rewritten.get(seg.id, "").strip()
        if new_text and new_text != old_text:
            seg.notes.append(f"pre_rewrite_text_budget: {old_text} -> {new_text}")
            seg.adapted_text = normalize_numbers_for_tts(new_text, translator.target_lang)
            seg.target_text = seg.adapted_text
        else:
            seg.notes.append("pre_rewrite_text_budget_no_change")


def synthesize_and_fit(
    segments: list[Segment],
    tts: TTSBackend,
    translator: Translator,
    workdir: Path,
    *,
    max_atempo: float,
    emergency_atempo: float,
    max_rewrite_rounds: int,
    force_fit: bool,
    resume_existing: bool = False,
) -> None:
    if translator.enabled() and max_rewrite_rounds > 0:
        log(
            f"[LLM] Rewrite enabled: provider={translator.provider}; source={translator.source_label}; target={translator.target_label}; "
            f"rounds={max_rewrite_rounds}; budget_unit={translator.budget_unit_label}"
        )
    else:
        reason = "llm_provider=none" if not translator.enabled() else "max_rewrite_rounds=0"
        log(f"[LLM] Rewrite disabled: {reason}")
    pre_rewrite_by_text_budget([s for s in segments if not (resume_existing and s.status == "ok" and segment_wav_exists(s))], translator)

    raw_dir = workdir / "04_tts_raw"
    trim_dir = workdir / "05_tts_trimmed"
    fit_dir = workdir / "06_tts_fitted"
    raw_dir.mkdir(parents=True, exist_ok=True)
    trim_dir.mkdir(parents=True, exist_ok=True)
    fit_dir.mkdir(parents=True, exist_ok=True)

    # First pass: synthesize all translated segments once, then collect only overlong items.
    pending: list[dict[str, Any]] = []
    for n, seg in enumerate(segments, start=1):
        if resume_existing and seg.status == "ok" and segment_wav_exists(seg):
            log(f"[TTS] {n}/{len(segments)} id={seg.id} speaker={seg.speaker} reuse existing wav")
            continue
        current_text = normalize_numbers_for_tts(seg.adapted_text or seg.target_text or seg.source_text, translator.target_lang)
        seg.adapted_text = current_text
        seg.target_text = current_text
        log(f"[TTS] {n}/{len(segments)} id={seg.id} speaker={seg.speaker} text={current_text}")
        try:
            trimmed, dur_ms, ratio = _synth_measure(seg, current_text, tts, raw_dir, trim_dir, "try0")
        except Exception as exc:
            seg.status = "failed"
            seg.notes.append(f"tts_exception_try0: {exc}")
            log(f"[ERROR] TTS failed id={seg.id} try0: {exc}")
            continue

        if ratio <= 1.0 and not seg.tts_truncated_suspected:
            _accept_segment(
                seg,
                text=current_text,
                src_wav=trimmed,
                measured_duration_ms=dur_ms,
                ratio=ratio,
                method="trim_only",
                fit_dir=fit_dir,
            )
        elif ratio <= max_atempo and not seg.tts_truncated_suspected:
            _accept_segment(
                seg,
                text=current_text,
                src_wav=trimmed,
                measured_duration_ms=dur_ms,
                ratio=ratio,
                method=f"atempo_{ratio:.3f}",
                fit_dir=fit_dir,
                speed=ratio,
            )
        else:
            seg.notes.append(f"too_long_initial_ratio={ratio:.3f}")
            pending.append({
                "seg": seg,
                "text": current_text,
                "wav": trimmed,
                "dur_ms": dur_ms,
                "ratio": ratio,
            })

    if not pending:
        log(f"[LLM] Rewrite not needed: all TTS segments fit within max_atempo={max_atempo:.3f}.")
    elif not translator.enabled():
        log(f"[LLM] Rewrite skipped for {len(pending)} overlong segments because llm_provider=none.")
    elif max_rewrite_rounds <= 0:
        log(f"[LLM] Rewrite skipped for {len(pending)} overlong segments because max_rewrite_rounds=0.")

    # Batch rewrite pass: rewrite all failed/too-long segments round by round.
    if pending and translator.enabled() and max_rewrite_rounds > 0:
        for round_idx in range(1, max_rewrite_rounds + 1):
            if not pending:
                break
            log(f"[LLM] Batch rewriting {len(pending)} overlong segments (round {round_idx}/{max_rewrite_rounds})...")
            items = [(it["seg"], it["text"], int(it["dur_ms"])) for it in pending]
            rewritten = translator.rewrite_shorter_batch(items)
            next_pending: list[dict[str, Any]] = []

            for item in pending:
                seg: Segment = item["seg"]
                old_text = str(item["text"])
                new_text = normalize_numbers_for_tts(rewritten.get(seg.id, "").strip() or old_text, translator.target_lang)
                if new_text == old_text:
                    seg.notes.append(f"batch_rewrite_round_{round_idx}_returned_same_or_missing_text")
                else:
                    seg.notes.append(f"batch_rewrite_round_{round_idx}: {old_text} -> {new_text}")

                log(f"[TTS] retry id={seg.id} rewrite_round={round_idx} text={new_text}")
                try:
                    trimmed, dur_ms, ratio = _synth_measure(seg, new_text, tts, raw_dir, trim_dir, f"rewrite{round_idx}")
                except Exception as exc:
                    seg.status = "failed"
                    seg.notes.append(f"tts_exception_rewrite{round_idx}: {exc}")
                    log(f"[ERROR] TTS failed id={seg.id} rewrite_round={round_idx}: {exc}")
                    continue

                if ratio <= 1.0 and not seg.tts_truncated_suspected:
                    _accept_segment(
                        seg,
                        text=new_text,
                        src_wav=trimmed,
                        measured_duration_ms=dur_ms,
                        ratio=ratio,
                        method=f"batch_rewrite_{round_idx}_trim_only",
                        fit_dir=fit_dir,
                    )
                elif ratio <= max_atempo and not seg.tts_truncated_suspected:
                    _accept_segment(
                        seg,
                        text=new_text,
                        src_wav=trimmed,
                        measured_duration_ms=dur_ms,
                        ratio=ratio,
                        method=f"batch_rewrite_{round_idx}_atempo_{ratio:.3f}",
                        fit_dir=fit_dir,
                        speed=ratio,
                    )
                else:
                    seg.notes.append(f"too_long_after_batch_rewrite_round_{round_idx}_ratio={ratio:.3f}")
                    if round_idx < max_rewrite_rounds:
                        next_pending.append({
                            "seg": seg,
                            "text": new_text,
                            "wav": trimmed,
                            "dur_ms": dur_ms,
                            "ratio": ratio,
                        })
                    else:
                        _fallback_overlong_segment(
                            seg,
                            text=new_text,
                            src_wav=trimmed,
                            measured_duration_ms=dur_ms,
                            ratio=ratio,
                            fit_dir=fit_dir,
                            emergency_atempo=emergency_atempo,
                            force_fit=force_fit,
                        )
            pending = next_pending

    # If LLM is disabled or rewrite rounds are 0, settle remaining overlong segments.
    for item in pending:
        seg: Segment = item["seg"]
        if seg.status not in {"pending", "ok"} and seg.wav_path:
            continue
        _fallback_overlong_segment(
            seg,
            text=str(item["text"]),
            src_wav=Path(item["wav"]),
            measured_duration_ms=int(item["dur_ms"]),
            ratio=float(item["ratio"]),
            fit_dir=fit_dir,
            emergency_atempo=emergency_atempo,
            force_fit=force_fit,
        )

    for seg in segments:
        if seg.status == "pending":
            seg.status = "ok" if seg.wav_path else "failed"
            if not seg.wav_path:
                seg.notes.append("no_final_wav_generated")


# -----------------------------
# Audio timeline rendering
# -----------------------------

def read_wav_s16_mono(path: Path) -> tuple[int, array.array]:
    with wave.open(str(path), "rb") as wf:
        nch = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if nch != 1 or sampwidth != 2:
        raise ValueError(f"Expected mono 16-bit WAV: {path}")
    data = array.array("h")
    data.frombytes(frames)
    if sys.byteorder != "little":
        data.byteswap()
    return rate, data


def write_wav_s16_mono(path: Path, rate: int, samples: array.array) -> None:
    out = array.array("h", samples)
    if sys.byteorder != "little":
        out.byteswap()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(out.tobytes())


def clamp_s16(x: int) -> int:
    if x > 32767:
        return 32767
    if x < -32768:
        return -32768
    return x


def build_dub_track(segments: list[Segment], video_duration_ms: int, workdir: Path) -> Path:
    render_dir = workdir / "07_rendered_lines_48k"
    render_dir.mkdir(parents=True, exist_ok=True)
    sample_rate = 48000
    total_ms = max(video_duration_ms, max((s.start_ms + (s.fitted_duration_ms or 0) for s in segments), default=0) + 500)
    total_samples = int(math.ceil(total_ms * sample_rate / 1000.0))
    mix = array.array("h", [0]) * total_samples

    for s in segments:
        if not s.wav_path:
            continue
        src = Path(s.wav_path)
        norm = render_dir / f"seg_{s.id:04d}_48k.wav"
        convert_to_wav_mono_48k(src, norm)
        rate, data = read_wav_s16_mono(norm)
        if rate != sample_rate:
            raise RuntimeError(f"Unexpected rate after conversion: {rate}")
        start = int(round(s.start_ms * sample_rate / 1000.0))
        end = min(total_samples, start + len(data))
        if end <= start:
            continue
        for i, val in enumerate(data[:end - start]):
            mix[start + i] = clamp_s16(mix[start + i] + int(val))

    # Refuse to silently continue if all TTS lines failed or produced silence.
    nonzero = sum(1 for v in mix if v != 0)
    peak = max((abs(int(v)) for v in mix), default=0)
    if nonzero == 0 or peak <= 3:
        raise RuntimeError(
            "Dub track is silent. No valid TTS audio was rendered. "
            "Check work/09_segments_final.json notes for tts_exception_* entries, "
            "or try clone_mode=none/reference, disable strict voice/style text, or use TTS command backend."
        )
    out = workdir / "07_dub_track.wav"
    write_wav_s16_mono(out, sample_rate, mix)
    log(f"      Dub track stats: nonzero_samples={nonzero} peak={peak}")
    return out


# -----------------------------
# Mix + mux
# -----------------------------


def extract_audio_for_separation(video: Path, out_wav: Path) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video), "-vn", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
    ]
    run_cmd(cmd)


def find_demucs_no_vocals(out_dir: Path, stem_name: str) -> Optional[Path]:
    candidates = list(out_dir.glob(f"**/{stem_name}/no_vocals.wav"))
    if candidates:
        return candidates[0]
    candidates = list(out_dir.glob("**/no_vocals.wav"))
    return candidates[0] if candidates else None


def separate_background_demucs(video: Path, workdir: Path, model: str = "htdemucs", device: str = "cpu") -> Path:
    """Extract no-vocals/background audio from original video using Demucs.

    This is optional and much better than simply lowering the whole original
    audio, because it tries to remove the original spoken voice while keeping
    music/SFX/ambience for the new dub.
    """
    sep_root = workdir / "11_separation"
    sep_root.mkdir(parents=True, exist_ok=True)
    original_wav = sep_root / "original_audio_for_demucs.wav"
    no_vocals_out = workdir / "08_background_no_vocals.wav"

    if no_vocals_out.exists() and ffprobe_duration_ms(no_vocals_out) > 0:
        log(f"[INFO] Reusing separated background: {no_vocals_out}")
        return no_vocals_out

    log("[INFO] Extracting original audio for background separation...")
    extract_audio_for_separation(video, original_wav)

    # Prefer python -m demucs so it uses the same venv as the UI.
    cmd = [sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", model, "-o", str(sep_root)]
    if device != "auto":
        cmd.extend(["--device", device])
    cmd.append(str(original_wav))
    log(f"[INFO] Running Demucs background separation with model={model}, device={device}. This can take a while...")
    try:
        run_cmd(cmd, capture=True)
    except Exception as exc:
        raise RuntimeError(
            "Demucs separation failed while running in the same Python environment as the UI. "
            "Common causes are a failed model download, CUDA/torch runtime mismatch, missing ffmpeg access, "
            "or an unsupported/corrupt input audio file. Choose mix mode duck/lower_original to skip separation. "
            "Original error: " + str(exc)
        )

    found = find_demucs_no_vocals(sep_root, original_wav.stem)
    if not found:
        raise RuntimeError(f"Demucs finished but no no_vocals.wav found under {sep_root}")

    # Normalize channel/rate for later mix and put a stable file in workdir.
    cmd2 = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(found), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(no_vocals_out),
    ]
    run_cmd(cmd2)
    log(f"[INFO] Background/no-vocals audio: {no_vocals_out}")
    return no_vocals_out


def mix_background_with_dub(background_audio: Path, dub_track: Path, out_audio: Path, bg_volume: float) -> None:
    audio_fmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    fc = (
        f"[0:a]aresample=48000,{audio_fmt},volume={bg_volume}[bg];"
        f"[1:a]aresample=48000,{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11,{audio_fmt}[dub];"
        f"[bg][dub]{amix_filter(inputs=2, duration='first')},"
        f"{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11[a]"
    )
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(background_audio), "-i", str(dub_track),
        "-filter_complex", fc,
        "-map", "[a]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_audio),
    ]
    run_cmd(cmd)

def mix_final_audio(video: Path, dub_track: Path, out_audio: Path, mode: str, original_volume: float, workdir: Path, separation_model: str = "htdemucs", background_audio: str = "", demucs_device: str = "cuda") -> None:
    has_audio = ffprobe_has_audio(video)
    audio_fmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"

    if mode == "background_file":
        if not background_audio:
            raise RuntimeError("mix_mode=background_file requires --background-audio")
        mix_background_with_dub(Path(background_audio), dub_track, out_audio, original_volume)
        return

    if mode == "separate_background":
        if not has_audio:
            log("[WARN] Input video has no audio; using dub-only replace mode.")
        else:
            bg = separate_background_demucs(video, workdir, separation_model, demucs_device)
            mix_background_with_dub(bg, dub_track, out_audio, original_volume)
            return

    if mode == "replace" or not has_audio:
        # Normalize dub only. Force a plain PCM WAV so old FFmpeg builds do not
        # have to guess encoder/sample format after loudnorm.
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(dub_track),
            "-af", f"aresample=48000,{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(out_audio),
        ]
        run_cmd(cmd)
        return

    def lower_original_fc() -> str:
        return (
            f"[0:a]aresample=48000,{audio_fmt},volume={original_volume}[bg];"
            f"[1:a]aresample=48000,{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11,{audio_fmt}[dub];"
            f"[bg][dub]{amix_filter(inputs=2, duration='first')},"
            f"{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11[a]"
        )

    def duck_fc() -> str:
        # Older FFmpeg 4.x builds often fail with sidechaincompress unless both
        # streams are forced to the same sample format/rate/channel layout.
        # The dub stream is consumed twice, so it must be split first.
        return (
            f"[0:a]aresample=48000,{audio_fmt}[orig];"
            f"[1:a]aresample=48000,{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11,{audio_fmt},asplit=2[dub_key][dub_mix];"
            f"[orig][dub_key]sidechaincompress=threshold=0.015:ratio=10:attack=20:release=300[ducked];"
            f"[ducked]{audio_fmt},volume={original_volume}[bg];"
            f"[bg][dub_mix]{amix_filter(inputs=2, duration='first')},"
            f"{audio_fmt},loudnorm=I=-16:TP=-1.5:LRA=11[a]"
        )

    if mode == "lower_original":
        fc = lower_original_fc()
    elif mode == "duck":
        fc = duck_fc()
    else:
        raise ValueError(f"Unknown mix mode: {mode}")

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video), "-i", str(dub_track),
        "-filter_complex", fc,
        "-map", "[a]",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
        str(out_audio),
    ]
    try:
        run_cmd(cmd)
    except Exception as exc:
        if mode != "duck":
            raise
        log(f"[WARN] Duck mix failed on this FFmpeg build; retrying with lower_original mix. Reason: {exc}")
        fc = lower_original_fc()
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video), "-i", str(dub_track),
            "-filter_complex", fc,
            "-map", "[a]",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(out_audio),
        ]
        run_cmd(cmd)


def mux_video(video: Path, final_audio: Path, out_video: Path) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video), "-i", str(final_audio),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-shortest", str(out_video),
    ]
    run_cmd(cmd)


# -----------------------------
# Reports
# -----------------------------

def save_segments_json(segments: list[Segment], path: Path) -> None:
    path.write_text(json.dumps([asdict(s) for s in segments], ensure_ascii=False, indent=2), encoding="utf-8")


def load_segments_json(path: Path) -> list[Segment]:
    data = json.loads(path.read_text(encoding="utf-8"))
    allowed = {f.name for f in fields(Segment)}
    out: list[Segment] = []
    for item in data:
        clean = {k: v for k, v in dict(item).items() if k in allowed}
        # Keep compatibility with older workdirs that did not have these fields.
        if not clean.get("original_end_ms"):
            clean["original_end_ms"] = int(clean.get("end_ms") or 0)
        if not clean.get("available_end_ms"):
            clean["available_end_ms"] = int(clean.get("end_ms") or 0)
        if not clean.get("available_duration_ms"):
            clean["available_duration_ms"] = max(1, int(clean.get("available_end_ms") or clean.get("end_ms") or 0) - int(clean.get("start_ms") or 0))
        out.append(Segment(**clean))
    return out


def segment_wav_exists(seg: Segment) -> bool:
    return bool(seg.wav_path) and Path(seg.wav_path).exists()


def save_manual_review_srt(segments: list[Segment], path: Path) -> None:
    bad = [
        s for s in segments
        if (
            s.status != "ok"
            or "too_long" in s.fit_method
            or s.over_available_end_ms > 0
            or s.over_next_start
            or any("rewrite" in n or "force" in n or "emergency" in n for n in s.notes)
        )
    ]
    lines: list[str] = []
    for i, s in enumerate(bad, start=1):
        lines.append(str(i))
        lines.append(f"{format_srt_time(s.start_ms)} --> {format_srt_time(s.actual_audio_end_ms or s.end_ms)}")
        lines.append(f"ID {s.id} [{s.status}] {s.fit_method}")
        lines.append(
            "TIMING: "
            f"original_end={s.original_end_ms}ms; "
            f"available_end={s.available_end_ms}ms; "
            f"actual_audio_end={s.actual_audio_end_ms}ms; "
            f"over_original={s.over_original_end_ms}ms; "
            f"over_available={s.over_available_end_ms}ms; "
            f"over_next_start={s.over_next_start}"
        )
        lines.append(f"SOURCE: {s.source_text}")
        lines.append(f"DUB: {add_speaker_tag(s.adapted_text, s.speaker)}")
        if s.notes:
            lines.append("NOTES: " + "; ".join(s.notes))
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")



def save_dub_subtitles_srt(segments: list[Segment], actual_path: Path, original_path: Path) -> None:
    """Export translated/adapted subtitles after a run.

    actual_path uses the fitted audio timing (start_ms -> actual_audio_end_ms/end_ms),
    matching the final dubbed voice as closely as possible.

    original_path keeps the original subtitle end timing while replacing text with the
    translated/adapted dub text. This is useful when the user wants a subtitle file
    that stays closer to the source video captions.
    """
    actual_lines: list[str] = []
    original_lines: list[str] = []

    usable = [s for s in segments if (s.adapted_text or s.target_text or s.source_text).strip()]
    for idx, s in enumerate(usable, start=1):
        text = add_speaker_tag((s.adapted_text or s.target_text or s.source_text).strip(), s.speaker)
        actual_end = int(s.actual_audio_end_ms or s.end_ms or s.original_end_ms or (s.start_ms + 500))
        original_end = int(s.original_end_ms or s.end_ms or actual_end)
        start = int(s.start_ms)
        actual_end = max(start + 80, actual_end)
        original_end = max(start + 80, original_end)

        actual_lines.append(str(idx))
        actual_lines.append(f"{format_srt_time(start)} --> {format_srt_time(actual_end)}")
        actual_lines.append(text)
        actual_lines.append("")

        original_lines.append(str(idx))
        original_lines.append(f"{format_srt_time(start)} --> {format_srt_time(original_end)}")
        original_lines.append(text)
        original_lines.append("")

    actual_path.write_text("\n".join(actual_lines).strip() + "\n", encoding="utf-8")
    original_path.write_text("\n".join(original_lines).strip() + "\n", encoding="utf-8")

def save_timeline_report(segments: list[Segment], path: Path) -> None:
    rows = []
    for s in segments:
        rows.append({
            "id": s.id,
            "start_ms": s.start_ms,
            "original_end_ms": s.original_end_ms or s.end_ms,
            "available_end_ms": s.available_end_ms,
            "actual_audio_end_ms": s.actual_audio_end_ms,
            "end_ms": s.end_ms,
            "next_start_ms": s.next_start_ms,
            "over_original_end_ms": s.over_original_end_ms,
            "over_available_end_ms": s.over_available_end_ms,
            "over_next_start": s.over_next_start,
            "status": s.status,
            "fit_method": s.fit_method,
            "fit_ratio": s.fit_ratio,
            "speaker": normalize_speaker_name(s.speaker) or "default",
            "source_text": s.source_text,
            "adapted_text": s.adapted_text,
        })
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def write_readme(workdir: Path) -> None:
    txt = """
Workdir structure:
- 00_whisper.srt: raw subtitle generated from video when --whisper is enabled
- 00_whisper_tagged.srt: source subtitle after automatic speaker-tag assignment
- 01_cues.json: parsed subtitle cues
- 02_segments_initial.json: merged speech segments before translation
- translation_template.json: created only when --llm-provider none
- 03_segments_translated.json: after translation/adaptation
- 04_tts_raw/: raw TTS WAVs
- 05_tts_trimmed/: silence-trimmed WAVs
- 06_tts_fitted/: time-stretched WAVs when needed
- 07_dub_track.wav: full dub voice track aligned to video timeline
- 08_final_audio.wav: final mixed audio
- 09_segments_final.json: final metadata/status; end_ms is actual_audio_end_ms
- timeline_report.json: compact timing report for UI/QA
- manual_review.srt: lines that may need manual checking
- 10_dub_subtitle_actual.srt: translated/adapted subtitle using actual audio timing
- 10_dub_subtitle_original.srt: translated/adapted subtitle using original subtitle timing
""".strip()
    (workdir / "README_WORKDIR.txt").write_text(txt, encoding="utf-8")


# -----------------------------
# Args + main
# -----------------------------

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description="Dub a video from source subtitles using LLM adaptation + VoxCPM2 TTS + ffmpeg.",
    )
    ap.add_argument("--video", required=True, type=Path, help="Input video file")
    ap.add_argument("--subs", type=Path, default=None, help="Input subtitle file: .srt/.vtt/.ass basic; optional with --whisper")
    ap.add_argument("--out", required=True, type=Path, help="Output dubbed video")
    ap.add_argument("--workdir", type=Path, default=Path("dub_work"), help="Intermediate working directory")

    ap.add_argument("--whisper", action="store_true", help="Generate source subtitles directly from the video with faster-whisper")
    ap.add_argument("--whisper-model", default="small", help="faster-whisper model name/path, e.g. tiny, base, small, medium, large-v3")
    ap.add_argument("--whisper-language", default="", help="Source language code; empty enables automatic detection")
    ap.add_argument("--whisper-device", choices=["auto", "cpu", "cuda"], default="auto", help="Device used for faster-whisper")
    ap.add_argument("--whisper-compute-type", default="default", help="CTranslate2 compute type, e.g. default, int8, float16, int8_float16")
    ap.add_argument("--whisper-beam-size", type=int, default=5, help="Whisper beam search size")
    ap.add_argument("--no-whisper-vad", action="store_true", help="Disable faster-whisper VAD filtering")
    ap.add_argument("--whisper-initial-prompt", default="", help="Vocabulary/context hint passed to Whisper transcription")
    ap.add_argument("--auto-speaker-tags", action="store_true", help="Use the configured LLM to assign uploaded male_N/female_N reference tags to source cues")
    ap.add_argument("--speaker-prompt", default="", help="Extra rules appended to the built-in automatic speaker-tag prompt")

    ap.add_argument("--source-lang", default="auto", help="Source subtitle language, for example auto, en, zh, or vi")
    ap.add_argument("--target-lang", default="vi", help="Target language for dubbing")
    ap.add_argument("--glossary", type=Path, default=None, help="Optional glossary text file")
    ap.add_argument("--character-map", type=Path, default=None, help="Optional character/gender/xưng hô map text file")
    ap.add_argument("--translation-context", type=Path, default=None, help="Optional story/video context text file injected into translation and rewrite prompts")
    ap.add_argument("--llm-provider", choices=["none", "openai", "gemini", "cliproxyapi"], default="none", help="Translation/adaptation provider")
    ap.add_argument("--llm-model", default="gpt-5-mini", help="OpenAI, Gemini, or CLIProxyAPI model name")
    ap.add_argument("--cliproxy-base-url", default="http://127.0.0.1:8317/v1", help="CLIProxyAPI OpenAI-compatible base URL")
    ap.add_argument("--llm-batch-size", type=int, default=20, help="Segments per LLM translation batch")
    ap.add_argument("--translation-json", type=Path, default=None, help="Pre-translated JSON/SRT/VTT/ASS file; bypasses the translation pass")
    ap.add_argument("--skip-translation", action="store_true", help="Use subtitle text directly but keep the configured LLM available for duration rewrite")
    ap.add_argument("--translate-prompt", default="", help="Extra custom instructions appended to the translation/adaptation prompt")
    ap.add_argument("--rewrite-prompt", default="", help="Extra custom instructions appended to the shorter-rewrite prompt")

    ap.add_argument("--merge-gap-ms", type=int, default=220, help="Merge adjacent cues if gap <= this and previous cue has no strong punctuation")
    ap.add_argument("--max-segment-ms", type=int, default=4200, help="Hard cap for merged segment duration; prevents huge paragraphs sent to TTS")
    ap.add_argument("--max-segment-cues", type=int, default=3, help="Hard cap for number of subtitle cues in one TTS segment")
    ap.add_argument("--max-source-chars", type=int, default=42, help="Hard cap for source text chars in one TTS segment before translation")
    ap.add_argument("--guard-ms", type=int, default=120, help="Minimum gap before next segment")
    ap.add_argument("--max-extend-ms", type=int, default=450, help="How much a segment may borrow from following silence")
    ap.add_argument("--speech-rate", type=float, default=4.5, help="Approx target-language words/syllables per second for LLM budget")

    ap.add_argument("--tts-backend", choices=["voxcpm", "edge", "command"], default="voxcpm", help="TTS backend")
    ap.add_argument("--tts-command", default="", help="Command template for --tts-backend command. Placeholders: {text_file}, {out_wav}, {speaker}, {text}")
    ap.add_argument("--edge-voice", default="vi-VN-HoaiMyNeural", help="edge-tts voice name, e.g. vi-VN-HoaiMyNeural, vi-VN-NamMinhNeural, en-US-AriaNeural")
    ap.add_argument("--edge-rate", default="+0%", help="edge-tts speaking rate, e.g. +0%%, -10%%, +15%%")
    ap.add_argument("--edge-volume", default="+0%", help="edge-tts volume, e.g. +0%%, -10%%, +20%%")
    ap.add_argument("--edge-pitch", default="+0Hz", help="edge-tts pitch, e.g. +0Hz, -5Hz, +3Hz")
    ap.add_argument("--edge-retries", type=int, default=5, help="edge-tts retry count for intermittent NoAudioReceived/network errors")
    ap.add_argument("--edge-retry-delay", type=float, default=2.5, help="base delay in seconds between edge-tts retries")
    ap.add_argument("--edge-request-delay", type=float, default=1.0, help="minimum delay in seconds between edge-tts requests to reduce throttling")
    ap.add_argument("--edge-fallback-voice", default="vi-VN-NamMinhNeural", help="fallback voice used when the primary Edge voice intermittently returns no audio")
    ap.add_argument("--voxcpm-model", default="openbmb/VoxCPM2", help="VoxCPM model name/path")
    ap.add_argument("--voxcpm-cfg", type=float, default=2.0, help="VoxCPM cfg_value")
    ap.add_argument("--voxcpm-steps", type=int, default=10, help="VoxCPM inference_timesteps")
    ap.add_argument("--voice-description", default="", help="Voice design/style text if supported by your VoxCPM build")
    ap.add_argument("--reference-audio", default="", help="Reference audio for voice cloning if supported by your VoxCPM build")
    ap.add_argument("--reference-text", default="", help="Exact transcript of reference audio. Enables prompt/hifi cloning when clone mode allows it")
    ap.add_argument("--voice-refs-json", type=Path, default=None, help="Speaker reference manifest generated by the UI; maps male_N/female_N to audio and optional transcript")
    ap.add_argument("--clone-mode", choices=["auto", "reference", "prompt", "hifi", "none"], default="auto", help="VoxCPM2 cloning mode. auto=reference-only, plus prompt if exact reference text is supplied")
    ap.add_argument("--tts-seed", type=int, default=1234, help="Seed applied before every VoxCPM generation. Use -1 to disable deterministic seeding")
    ap.add_argument("--no-strict-voice-lock", action="store_true", help="Do not prepend a constant voice-lock control instruction to each TTS line")
    ap.add_argument("--no-reference-preprocess", action="store_true", help="Use uploaded reference audio as-is instead of converting to 16k mono WAV")
    ap.add_argument("--load-denoiser", action="store_true", help="Pass load_denoiser=True to VoxCPM.from_pretrained if supported")

    ap.add_argument("--max-atempo", type=float, default=1.18, help="Normal max speed-up before rewrite")
    ap.add_argument("--emergency-atempo", type=float, default=1.35, help="Emergency speed-up after rewrite fails/unavailable")
    ap.add_argument("--max-rewrite-rounds", type=int, default=2, help="LLM rewrite retries per segment if TTS too long")
    ap.add_argument("--force-fit", action="store_true", help="Force atempo even beyond emergency-atempo; may sound bad")

    ap.add_argument("--mix-mode", choices=["duck", "lower_original", "replace", "separate_background", "background_file"], default="duck", help="How to combine original audio and dub. separate_background uses Demucs no-vocals extraction; background_file uses uploaded/prepared no-vocals audio.")
    ap.add_argument("--original-volume", type=float, default=0.45, help="Original/background volume in final mix")
    ap.add_argument("--separation-model", default="htdemucs", help="Demucs model for --mix-mode separate_background")
    ap.add_argument("--demucs-device", choices=["cpu", "cuda", "auto"], default="cuda", help="Device for Demucs separation. Use cpu if CUDA runs out of memory.")
    ap.add_argument("--background-audio", default="", help="Optional pre-separated background/no-vocals audio for --mix-mode background_file")
    ap.add_argument("--resume", action="store_true", help="Resume from existing workdir when possible instead of rebuilding every pass")
    ap.add_argument("--resume-from", choices=["auto", "translate", "tts", "mix", "mux"], default="auto", help="Resume point. auto chooses the latest usable intermediate files in workdir")

    return ap.parse_args()


def main() -> None:
    args = parse_args()
    prefer_modern_ffmpeg()
    require_binary("ffmpeg")
    require_binary("ffprobe")
    log(f"[INFO] Using {ffmpeg_version_line()}")

    video: Path = args.video
    subs: Optional[Path] = args.subs
    out: Path = args.out
    workdir: Path = args.workdir

    if not video.exists():
        fail(f"Video not found: {video}")
    if not args.whisper and (subs is None or not subs.exists()):
        fail("Subtitle not found. Provide --subs or enable --whisper.")
    if args.auto_speaker_tags and args.llm_provider == "none":
        fail("--auto-speaker-tags requires --llm-provider openai, gemini, or cliproxyapi")
    workdir.mkdir(parents=True, exist_ok=True)
    write_readme(workdir)

    final_segments_path = workdir / "09_segments_final.json"
    translated_segments_path = workdir / "03_segments_translated.json"
    initial_segments_path = workdir / "02_segments_initial.json"
    dub_track_path = workdir / "07_dub_track.wav"
    final_audio_path = workdir / "08_final_audio.wav"

    resume_from = args.resume_from if args.resume else "none"
    if args.resume and resume_from == "auto":
        if final_segments_path.exists():
            resume_from = "mix"
        elif translated_segments_path.exists():
            resume_from = "tts"
        elif initial_segments_path.exists():
            resume_from = "translate"
        else:
            resume_from = "none"
        log(f"[INFO] Resume auto selected stage: {resume_from}")

    segments: list[Segment]
    if args.resume and resume_from in {"tts", "mix", "mux"} and final_segments_path.exists():
        log("[1/9] Parsing subtitle... skipped; loading final segment metadata from previous run")
        segments = load_segments_json(final_segments_path)
        log(f"      Loaded final segments: {len(segments)}")
    elif args.resume and resume_from in {"tts", "mix", "mux"} and translated_segments_path.exists():
        log("[1/9] Parsing subtitle... skipped; loading translated segment metadata from previous run")
        segments = load_segments_json(translated_segments_path)
        log(f"      Loaded translated segments: {len(segments)}")
    elif args.resume and resume_from in {"translate"} and initial_segments_path.exists():
        log("[1/9] Parsing subtitle... skipped; loading initial segment metadata from previous run")
        segments = load_segments_json(initial_segments_path)
        log(f"      Loaded initial segments: {len(segments)}")
    else:
        if args.whisper:
            log("[1/9] Generating subtitle with Whisper...")
            subs = workdir / "00_whisper.srt"
            cues = transcribe_video_with_whisper(
                video,
                subs,
                model_name=args.whisper_model,
                language=args.whisper_language,
                device=args.whisper_device,
                compute_type=args.whisper_compute_type,
                beam_size=args.whisper_beam_size,
                vad_filter=not args.no_whisper_vad,
                initial_prompt=args.whisper_initial_prompt,
            )
        else:
            log("[1/9] Parsing subtitle...")
            assert subs is not None
            cues = parse_subtitle(subs)
        if not cues:
            fail("No subtitle cues parsed. Check file format/encoding.")

        if args.auto_speaker_tags:
            voice_names = sorted(load_voice_references(args.voice_refs_json))
            speaker_translator = Translator(
                provider=args.llm_provider,
                model=args.llm_model,
                target_lang=args.target_lang,
                source_lang=args.source_lang,
                character_map=(args.character_map.read_text(encoding="utf-8", errors="replace") if args.character_map else ""),
                translation_context=(args.translation_context.read_text(encoding="utf-8", errors="replace") if args.translation_context else ""),
                batch_size=args.llm_batch_size,
                cliproxy_base_url=args.cliproxy_base_url,
            )
            assignments = speaker_translator.assign_speakers(cues, voice_names, args.speaker_prompt)
            for cue in cues:
                cue.speaker = assignments.get(cue.id, cue.speaker)
            tagged_srt = workdir / "00_whisper_tagged.srt"
            save_cues_srt(cues, tagged_srt)
            log(f"[LLM] Added speaker tags to {len(cues)} cues; file={tagged_srt}")
        (workdir / "01_cues.json").write_text(json.dumps([asdict(c) for c in cues], ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"      Parsed cues: {len(cues)}")

        log("[2/9] Merging cues into speech segments...")
        segments = merge_cues_to_segments(
            cues,
            merge_gap_ms=args.merge_gap_ms,
            guard_ms=args.guard_ms,
            max_extend_ms=args.max_extend_ms,
            speech_rate_words_per_sec=args.speech_rate,
            max_segment_ms=args.max_segment_ms,
            max_segment_cues=args.max_segment_cues,
            max_source_chars=args.max_source_chars,
        )
        save_segments_json(segments, initial_segments_path)
        log(f"      Segments: {len(segments)}")

    if args.resume and resume_from in {"tts", "mix", "mux"}:
        log("[2/9] Merging cues into speech segments... skipped by resume")

    glossary = ""
    if args.glossary:
        glossary = args.glossary.read_text(encoding="utf-8", errors="replace")
    character_map = ""
    if args.character_map:
        character_map = args.character_map.read_text(encoding="utf-8", errors="replace")
    translation_context = ""
    if args.translation_context:
        translation_context = args.translation_context.read_text(encoding="utf-8", errors="replace")

    translator = Translator(
        provider=args.llm_provider,
        model=args.llm_model,
        target_lang=args.target_lang,
        source_lang=args.source_lang,
        glossary=glossary,
        character_map=character_map,
        translation_context=translation_context,
        batch_size=args.llm_batch_size,
        extra_prompt=args.translate_prompt,
        rewrite_prompt=args.rewrite_prompt,
        cliproxy_base_url=args.cliproxy_base_url,
    )

    if args.resume and resume_from in {"tts", "mix", "mux"}:
        log("[3/9] Translating/adapting for dubbing... skipped by resume")
    else:
        log("[3/9] Translating/adapting for dubbing...")
        translate_segments(segments, translator, args.translation_json, workdir, skip_translation=args.skip_translation)
        save_segments_json(segments, translated_segments_path)

    needs_tts = not (args.resume and resume_from in {"mix", "mux"} and final_segments_path.exists() and all(s.status == "ok" and segment_wav_exists(s) for s in segments))
    if needs_tts:
        log("[4/9] Preparing TTS backend...")
        prepared_reference_audio = args.reference_audio
        voice_references = load_voice_references(args.voice_refs_json)
        if args.tts_backend == "voxcpm" and args.reference_audio and not args.no_reference_preprocess:
            prepared_reference_audio = prepare_reference_audio(args.reference_audio, workdir)
        if args.tts_backend == "voxcpm" and voice_references and not args.no_reference_preprocess:
            for speaker, ref in voice_references.items():
                ref["audio"] = prepare_reference_audio(ref["audio"], workdir, speaker)
        if voice_references:
            log(f"[TTS] Loaded speaker references: {', '.join(sorted(voice_references))}")
        if args.tts_backend == "command":
            if not args.tts_command:
                fail("--tts-command is required with --tts-backend command")
            tts: TTSBackend = CommandTTS(args.tts_command, workdir)
        elif args.tts_backend == "edge":
            tts = EdgeTTSTTS(
                voice=args.edge_voice,
                rate=args.edge_rate,
                volume=args.edge_volume,
                pitch=args.edge_pitch,
                tmpdir=workdir,
                retries=args.edge_retries,
                retry_delay_sec=args.edge_retry_delay,
                per_request_delay_sec=args.edge_request_delay,
                fallback_voice=args.edge_fallback_voice,
            )
        else:
            tts = VoxCPMTTS(
                model_name=args.voxcpm_model,
                cfg_value=args.voxcpm_cfg,
                inference_timesteps=args.voxcpm_steps,
                voice_description=args.voice_description,
                reference_audio=prepared_reference_audio,
                reference_text=args.reference_text,
                voice_references=voice_references,
                clone_mode=args.clone_mode,
                tts_seed=args.tts_seed,
                strict_voice_lock=not args.no_strict_voice_lock,
                load_denoiser=args.load_denoiser,
            )

        log("[5/9] Synthesizing, trimming, fitting line audio...")
        synthesize_and_fit(
            segments,
            tts,
            translator,
            workdir,
            max_atempo=args.max_atempo,
            emergency_atempo=args.emergency_atempo,
            max_rewrite_rounds=args.max_rewrite_rounds,
            force_fit=args.force_fit,
            resume_existing=args.resume,
        )
        save_segments_json(segments, final_segments_path)
        save_timeline_report(segments, workdir / "timeline_report.json")
        save_manual_review_srt(segments, workdir / "manual_review.srt")
        save_dub_subtitles_srt(segments, workdir / "10_dub_subtitle_actual.srt", workdir / "10_dub_subtitle_original.srt")
    else:
        log("[4/9] Preparing TTS backend... skipped by resume")
        log("[5/9] Synthesizing, trimming, fitting line audio... skipped; all final WAVs exist")

    log("[6/9] Building dub timeline WAV...")
    video_duration_ms = ffprobe_duration_ms(video)
    dub_track = build_dub_track(segments, video_duration_ms, workdir)
    log(f"      Dub track: {dub_track}")

    log("[7/9] Mixing final audio...")
    final_audio = final_audio_path
    if args.resume and resume_from == "mux" and final_audio.exists():
        log(f"      Reusing final audio: {final_audio}")
    else:
        mix_final_audio(video, dub_track, final_audio, args.mix_mode, args.original_volume, workdir, args.separation_model, args.background_audio, args.demucs_device)

    log("[8/9] Muxing audio with video...")
    out.parent.mkdir(parents=True, exist_ok=True)
    mux_video(video, final_audio, out)

    ok = sum(1 for s in segments if s.status == "ok")
    bad = len(segments) - ok
    log("[9/9] Done")
    log(f"      Output: {out}")
    log(f"      OK segments: {ok}/{len(segments)}")
    if bad:
        log(f"      Review needed: {bad}. See: {workdir / 'manual_review.srt'}")
    log(f"      Metadata: {workdir / '09_segments_final.json'}")
    log(f"      Dub subtitle actual timing: {workdir / '10_dub_subtitle_actual.srt'}")
    log(f"      Dub subtitle original timing: {workdir / '10_dub_subtitle_original.srt'}")


if __name__ == "__main__":
    main()

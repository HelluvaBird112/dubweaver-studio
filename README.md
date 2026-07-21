# DubWeaver Studio

Local-first web studio for translating subtitles, generating single- or multi-speaker speech, fitting audio to the subtitle timeline, mixing background audio, and muxing the final video.

The application uses FastAPI for job management, VoxCPM2/Edge TTS/custom commands for speech generation, optional OpenAI/Gemini/CLIProxyAPI for translation and rewriting, and FFmpeg for audio/video processing.

> The web application does not include user authentication. Docker binds it to `127.0.0.1` by default. Put it behind an authenticated reverse proxy before exposing it to a network or the Internet.

## Core integrations

- **[VoxCPM / VoxCPM2](https://github.com/OpenBMB/VoxCPM)** is the primary local TTS and voice-cloning backend. The UI supports a default reference voice, named `male_N`/`female_N` references, deterministic seeds, reference preprocessing and timeline-aware fitting.
- **[CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI)** is an optional OpenAI-compatible gateway for translation, adaptation, speaker-tag assignment and rewrite passes. The included Docker Compose stack can start it beside the dubbing UI; VoxCPM2 speech generation remains local and does not require CLIProxyAPI.

## Features

- Upload SRT/VTT/ASS subtitles or generate timed SRT directly from a video with faster-whisper.
- Switch the web interface between Vietnamese and English; the selection is saved locally in the browser.
- Optionally infer `[male_N]`/`[female_N]` tags with a built-in or custom LLM prompt restricted to uploaded voice references.
- Translate/adapt with OpenAI, Gemini, or an OpenAI-compatible CLIProxyAPI endpoint.
- Generate speech with VoxCPM2 voice cloning, Edge TTS, or a custom CLI command.
- Route `[male_1]`, `[female_1]`, `[male_2]`, ... subtitle tags to separate voice references.
- Fall back by gender, for example `[male_1000] -> male_1`.
- Merge short subtitle cues, trim silence, rewrite overlong lines and fit audio to available timing.
- Mix by ducking/lowering/replacing the original track or using Demucs/pre-separated background audio.
- Inspect live logs, output files, segment metadata and a visual QA timeline.
- Persist jobs on disk and resume translation, TTS, mix or mux stages after failure/restart.
- Docker Compose integration with CLIProxyAPI and an optional NVIDIA GPU override.

## Architecture

```mermaid
flowchart LR
    Browser -->|upload / monitor| API[FastAPI UI]
    API --> Job[Background job]
    Job --> Whisper[Optional faster-whisper transcription]
    Whisper --> Subtitle[Subtitle parser + speaker tagging + segmenter]
    Job --> Subtitle
    Subtitle --> LLM{Translation provider}
    LLM -->|OpenAI / Gemini| Cloud[Cloud API]
    LLM -->|OpenAI-compatible| Proxy[CLIProxyAPI]
    Job --> TTS{TTS backend}
    TTS --> Vox[VoxCPM2 + voice refs]
    TTS --> Edge[Edge TTS]
    TTS --> Command[Custom command]
    Vox --> FFmpeg[FFmpeg fit / mix / mux]
    Edge --> FFmpeg
    Command --> FFmpeg
    FFmpeg --> Jobs[(jobs/job_id)]
```

## Requirements

### Docker deployment

- Docker Engine 24+ and Docker Compose v2.
- At least 20 GB free disk for the image, Python packages and model cache.
- For VoxCPM2 on NVIDIA: a compatible NVIDIA driver and NVIDIA Container Toolkit.
- Edge TTS and the web UI can run without a GPU.

The default image is based on CUDA 12.4. The official VoxCPM project documents Python `>=3.10,<3.13`, PyTorch `>=2.5`, and CUDA `>=12` for its supported NVIDIA path: [OpenBMB/VoxCPM](https://github.com/OpenBMB/VoxCPM).

### Local deployment

- Python 3.10–3.12.
- `ffmpeg` and `ffprobe` available in `PATH`.
- A CUDA-compatible PyTorch environment for VoxCPM2, or use Edge/custom TTS.
- `faster-whisper` is installed by `requirements.txt`; its models download on first use.

## Quick start with Docker Compose

### 1. Prepare configuration

Linux/macOS:

```bash
cp .env.example .env
```

PowerShell:

```powershell
Copy-Item .env.example .env
```

The included defaults bind:

- DubWeaver Studio: `127.0.0.1:8000`
- CLIProxyAPI: `127.0.0.1:8317`

### 2. Start without GPU reservation

This mode is suitable for Edge TTS, custom TTS, UI/API testing, and hosts without NVIDIA Container Toolkit:

```bash
docker compose up --build -d
docker compose logs -f dubbing-studio
```

Open <http://127.0.0.1:8000>.

### 3. Start with NVIDIA GPU

```bash
docker compose \
  -f docker-compose.yml \
  -f docker-compose.gpu.yml \
  up --build -d
```

Verify GPU access:

```bash
docker compose exec dubbing-studio nvidia-smi
```

The first VoxCPM2 job downloads the model into the `huggingface-cache` named volume. Later container recreations reuse that cache.

### Common operations

```bash
# Container status
docker compose ps

# Follow application and proxy logs
docker compose logs -f dubbing-studio cli-proxy-api

# Restart only the web application
docker compose restart dubbing-studio

# Stop containers without deleting jobs/model cache
docker compose down

# Stop and delete the Hugging Face model cache too
docker compose down -v

# Pull the latest CLIProxyAPI image and recreate it
docker compose pull cli-proxy-api
docker compose up -d cli-proxy-api
```

Health endpoint:

```bash
curl http://127.0.0.1:8000/healthz
```

## CLIProxyAPI integration

The Compose service follows the upstream CLIProxyAPI image, main port, OAuth callback ports, config mount, auth mount, and log mount from its [official docker-compose.yml](https://github.com/router-for-me/CLIProxyAPI/blob/main/docker-compose.yml).

The starter config is [docker/cliproxy/config.example.yaml](docker/cliproxy/config.example.yaml). It is intentionally limited to local access and contains this example client key:

```text
change-me-before-exposing
```

For a private configuration:

```bash
cp docker/cliproxy/config.example.yaml docker/cliproxy/config.yaml
```

Edit `docker/cliproxy/config.yaml`, replace the key, and update `.env`:

```dotenv
CLI_PROXY_CONFIG_PATH=./docker/cliproxy/config.yaml
```

Then recreate the proxy:

```bash
docker compose up -d --force-recreate cli-proxy-api
```

OAuth/auth files are persisted under `docker/cliproxy/auths/` and excluded from Git. Follow the upstream [CLIProxyAPI documentation](https://github.com/router-for-me/CLIProxyAPI) for provider-specific login/API-key setup.

In the DubWeaver Studio UI:

1. Select `Provider = CLIProxyAPI`.
2. Docker automatically supplies `http://cli-proxy-api:8317/v1` as the internal Base URL.
3. Enter the configured CLIProxyAPI client token in **API key / proxy token**.
4. Enter a model ID exposed by your CLIProxyAPI instance.

When running both services directly on the host instead of Docker, use `http://127.0.0.1:8317/v1`.

## Docker configuration

Important variables in `.env`:

| Variable | Default | Purpose |
|---|---:|---|
| `APP_BIND_IP` | `127.0.0.1` | Host address used to expose the UI |
| `APP_PORT` | `8000` | Host UI/API port |
| `JOBS_PATH` | `./jobs` | Persistent job/output directory |
| `BASE_IMAGE` | CUDA 12.4 Ubuntu image | Docker build base |
| `INSTALL_DEMUCS` | `false` | Install optional Demucs separation support |
| `APP_UID` / `APP_GID` | `1000` | Container user IDs for bind-mounted files |
| `HF_TOKEN` | empty | Optional Hugging Face token |
| `GPU_COUNT` | `all` | GPUs reserved by the GPU override |
| `CLI_PROXY_IMAGE` | `eceasy/cli-proxy-api:latest` | CLIProxyAPI image |
| `CLI_PROXY_CONFIG_PATH` | example config | Private or example proxy config |
| `CLI_PROXY_BIND_IP` | `127.0.0.1` | Host binding for proxy/callback ports |

Enable Demucs during build:

```dotenv
INSTALL_DEMUCS=true
```

Then rebuild:

```bash
docker compose build --no-cache dubbing-studio
docker compose up -d
```

If bind-mounted job files have permission errors on Linux, set `APP_UID` and `APP_GID` to the output of:

```bash
id -u
id -g
```

## Local installation

Ubuntu/Debian example:

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg libsndfile1 python3-venv

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt

python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

To override a locally installed FFmpeg directory:

```bash
export FFMPEG_DIR=/opt/ffmpeg
```

The app also automatically prefers `/opt/ffmpeg` when that directory contains `ffmpeg` and `ffprobe`.

## Basic workflow

1. Upload a video, then upload a subtitle file or choose **Generate from video (Whisper)**.
2. Optionally upload one default reference voice and multiple named speaker references.
3. Choose a translation provider or upload translated JSON/SRT/VTT/ASS.
4. Choose VoxCPM2, Edge TTS, or custom command.
5. Configure timing and mix options.
6. Start the job and monitor live logs.
7. Download the final video, subtitles, WAV tracks and JSON metadata.

### Browser voice library

**Save settings** stores the current default reference voice and named `male_N`/`female_N` references, including their transcripts, as blobs in browser IndexedDB. Saved voices are restored on the next visit and are attached automatically to new jobs. **Clear saved** removes both settings and the saved voice library. This storage is local to the current browser profile and origin; it is not shared across browsers or devices.

### Batch video/subtitle jobs

Enable **Batch multiple videos/subtitles**, select multiple videos and translated/tagged subtitle files, and start the job. **Use translated/tagged subtitles directly** is enabled by default: it skips translation and automatic speaker tagging, but keeps the configured LLM available to rewrite lines that exceed the timeline. Files with the same base name are paired first (`episode01.mp4` with `episode01.srt`). When all names differ but the file counts match, the selected order is used. Jobs run sequentially so VoxCPM does not load concurrently for multiple videos. The Stop button cancels the current job and prevents the remaining batch items from starting.

For Khmer use `Khmer (km)` and for Myanmar/Burmese use `Myanmar/Burmese (my)` as the target language. These targets use script-aware speech-unit estimates instead of whitespace word counts. A `speech rate` of about `3.6–4.0` is a conservative starting point for triggering pre-rewrite; tune it against the selected voice and generated timing.

Set **Translation source language** to `English (en)` for English subtitles, `Chinese (zh)` for Chinese subtitles, or `auto` to let the LLM infer it from each `source_text`. This setting is separate from Whisper's source-language setting: Whisper controls transcription, while translation source language controls the LLM translation and rewrite prompts.

### Interface language

Use the language selector in the top-right corner to switch between **Tiếng Việt** and **English**. The choice is stored only in browser `localStorage`; it does not change subtitle source language, translation target language, prompts, or job output.

### Generate subtitles with Whisper

Choose **Subtitle source > Generate from video (Whisper)** and configure:

- `small` is the balanced default; `medium`/`large-v3` need more memory and usually improve recognition.
- Leave source language empty for detection, or provide a language code such as `zh`, `vi` or `en`.
- Use `float16` on a compatible CUDA GPU and `int8` on CPU. Keep `default` if unsure.
- Keep VAD enabled for normal dialogue. The Whisper initial prompt is for names, vocabulary and transcription context.

The raw transcription is saved as `work/00_whisper.srt` and is available in the download panel.

To add voice tags automatically, upload named multi-speaker references, select an LLM provider, then enable **Tự gắn [male_1], [female_1]… bằng LLM**. The built-in prompt preserves existing tags, uses Character map/story context, and only permits uploaded voice names. The custom speaker-tag prompt is appended to those safety rules.

Speaker assignment is inferred from transcript text and context; faster-whisper does not perform speaker diarization here. Review `work/00_whisper_tagged.srt` before publishing or before relying on identity-sensitive voice routing.

### Translation providers

- `none`: use subtitle/translation text directly.
- `openai`: use the OpenAI SDK and the API key entered in the UI.
- `gemini`: use the official `google-genai` SDK.
- `cliproxyapi`: use an OpenAI-compatible CLIProxyAPI endpoint.

API keys are passed only to the job subprocess environment. They are redacted from `run_config.safe.json` and are not saved in browser settings.

### TTS backends

- `voxcpm`: local VoxCPM2 generation and voice cloning.
- `edge`: online Microsoft Edge voices; no voice cloning.
- `command`: invoke a user-defined command template.

Custom command placeholders:

```text
{text_file}
{out_wav}
{speaker}
{text}
```

## Multi-speaker subtitles

Tags must appear at the start of each subtitle/translation line:

```srt
1
00:00:00,000 --> 00:00:01,500
[male_1] Xin chào, cô đến rồi à?

2
00:00:01,600 --> 00:00:03,000
[female_2] Vâng, tôi vừa tới.
```

Translation JSON accepts either form:

```json
[
  {"id": 1, "speaker": "male_1", "text": "Xin chào"},
  {"id": 2, "text": "[female_2] Vâng, tôi vừa tới"}
]
```

Voice selection order:

1. Exact reference, such as `male_2`.
2. Same-gender fallback to `male_1` or `female_1`.
3. Default reference voice.
4. VoxCPM2 generation without reference if no reference is available.

Speaker tags are removed before TTS and restored in exported dubbed subtitles.

## Jobs, outputs and resume

Every job is stored under `jobs/<job_id>/`:

```text
jobs/<job_id>/
├── uploads/
├── work/
│   ├── 00_whisper.srt
│   ├── 00_whisper_tagged.srt
│   ├── 02_segments_initial.json
│   ├── 03_segments_translated.json
│   ├── 04_tts_raw/
│   ├── 05_tts_trimmed/
│   ├── 06_tts_fitted/
│   ├── 07_dub_track.wav
│   ├── 08_final_audio.wav
│   ├── 09_segments_final.json
│   ├── 10_dub_subtitle_actual.srt
│   ├── 10_dub_subtitle_original.srt
│   ├── manual_review.srt
│   └── timeline_report.json
├── output_dub.mp4
├── pipeline.log
└── run_config.safe.json
```

Resume modes:

- `auto`: select the latest reusable stage.
- `translate`: reload initial segments and rerun translation.
- `tts`: reuse translated segments and rerun missing/failed TTS work.
- `mix`: reuse TTS results and rerun mix/mux.
- `mux`: reuse final audio and only mux the video.

The `jobs` bind mount must be backed up if outputs matter. `docker compose down` keeps it; deleting the host directory does not.

## Tests

```bash
python -m unittest discover -s tests -v
node --check static/app.js
```

Docker configuration validation:

```bash
docker compose config
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config
```

## Troubleshooting

### `cannot import name 'OpenAI' from 'openai'`

An unrelated legacy `genai` package can force `openai<0.28`. Remove it and install project requirements:

```bash
python -m pip uninstall -y genai google-generativeai
python -m pip install -U -r requirements.txt
```

### Invalid `~rotobuf` distribution / protobuf has no RECORD

This indicates an interrupted pip uninstall. In a disposable environment, recreating the virtualenv is safest:

```bash
deactivate 2>/dev/null || true
rm -rf .venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip setuptools wheel
python -m pip install -r requirements.txt
```

The project pins `protobuf>=5,<7` for compatibility with `opentelemetry-proto`.

### Docker cannot access NVIDIA GPU

Check the host first:

```bash
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

Then start with both Compose files. Without NVIDIA Container Toolkit, use the base Compose file and select Edge/custom TTS.

### CLIProxyAPI works on host but not from the app container

Do not use `127.0.0.1` between containers. The Compose deployment uses:

```text
http://cli-proxy-api:8317/v1
```

The `/api/runtime-config` endpoint automatically applies this value to the UI unless the browser has a custom non-local URL.

### Edge TTS returns `No audio was received`

Increase request delay/retry delay, choose the other Vietnamese fallback voice, or switch to VoxCPM2/custom TTS.

### Job stops when the container is recreated

Intermediate files remain under `jobs/`. Start the new container, open **Job history**, load the job, then choose the appropriate resume stage.

## Security notes

- The UI has no built-in authentication or per-user isolation.
- Keep `APP_BIND_IP=127.0.0.1` unless an authenticated reverse proxy is configured.
- Keep CLIProxyAPI bound to loopback unless remote access is deliberately secured.
- Replace the example CLIProxyAPI client key before any network exposure.
- Never commit `.env`, `docker/cliproxy/config.yaml`, `docker/cliproxy/auths/`, job uploads or logs.
- Uploaded video/audio/subtitle data is stored unencrypted under `jobs/`.
- Reference voices saved with **Save settings** are stored unencrypted in this browser's IndexedDB until **Clear saved** is used or browser site data is cleared.
- Review the usage terms of every model, voice, API and source video before publishing generated media.

## Project layout

```text
.
├── app.py
├── dub_pipeline_web.py
├── static/
├── tests/
├── Dockerfile
├── docker-compose.yml
├── docker-compose.gpu.yml
├── docker/cliproxy/
├── .github/workflows/ci.yml
├── CONTRIBUTING.md
├── SECURITY.md
├── LICENSE
├── requirements.txt
├── .env.example
├── .dockerignore
└── .gitignore
```

## Before publishing as open source

- Replace any placeholder repository/image metadata with the final project URL.
- Confirm that no job data, API keys, OAuth files, reference voices or model weights are tracked by Git.
- Enable GitHub private vulnerability reporting and replace the placeholder owner contact method in `SECURITY.md` if needed.

## Upstream projects

- [OpenBMB/VoxCPM](https://github.com/OpenBMB/VoxCPM)
- [openbmb/VoxCPM2 model](https://huggingface.co/openbmb/VoxCPM2)
- [router-for-me/CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI)
- [FFmpeg](https://ffmpeg.org/)
- [FastAPI](https://fastapi.tiangolo.com/)

This project is not affiliated with those upstream projects. Their software, models and services retain their respective licenses and terms.

## License

DubWeaver Studio's original source code is released under the permissive [Zero-Clause BSD license](LICENSE). It allows use, copying, modification and distribution for any purpose without requiring attribution.

Third-party libraries, models and services, including VoxCPM2 and CLIProxyAPI, retain their own licenses and terms. The project license does not grant rights to reference voices, uploaded media, model weights or generated content.

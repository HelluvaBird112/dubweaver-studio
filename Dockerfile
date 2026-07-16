# syntax=docker/dockerfile:1.7

ARG BASE_IMAGE=nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04
FROM ${BASE_IMAGE}

ARG APP_UID=1000
ARG APP_GID=1000
ARG INSTALL_DEMUCS=false

LABEL org.opencontainers.image.title="VoxCPM2 Dubbing Studio" \
      org.opencontainers.image.description="FastAPI UI for subtitle translation, multi-speaker VoxCPM2 TTS, timeline fitting and video muxing"

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/home/app/.cache/huggingface \
    XDG_CACHE_HOME=/home/app/.cache

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      build-essential \
      ffmpeg \
      git \
      libgomp1 \
      libsndfile1 \
      python3 \
      python3-dev \
      python3-pip \
      python3-venv \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m pip install --upgrade pip setuptools wheel

WORKDIR /app

COPY requirements.txt ./
RUN python3 -m pip install -r requirements.txt \
    && if [[ "${INSTALL_DEMUCS}" == "true" ]]; then python3 -m pip install demucs; fi

RUN groupadd --gid "${APP_GID}" app \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --create-home --shell /bin/bash app \
    && mkdir -p /app/jobs /home/app/.cache/huggingface \
    && chown -R app:app /app /home/app

COPY --chown=app:app app.py dub_pipeline_web.py ./
COPY --chown=app:app static ./static

USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" || exit 1

CMD ["python3", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]

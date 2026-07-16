# Contributing

Contributions are welcome once this repository is published.

## Development setup

1. Fork and clone the repository.
2. Create a Python 3.10–3.12 virtual environment.
3. Install `ffmpeg`/`ffprobe` and project dependencies.
4. Create a focused feature branch.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip setuptools wheel
python -m pip install -r requirements.txt
```

Run the application:

```bash
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

## Tests

Before submitting a pull request:

```bash
python -m unittest discover -s tests -v
node --check static/app.js
docker compose config --quiet
docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
```

Tests that require a real GPU, model download or paid API must be optional and clearly documented. Unit tests should not contact external services.

## Pull requests

- Keep each pull request focused on one problem.
- Explain user-visible behavior, compatibility impact and manual test steps.
- Add or update tests for parser, API and pipeline changes.
- Update README/config examples when adding settings or dependencies.
- Preserve compatibility with existing `jobs/<job_id>` metadata where practical.
- Never include uploaded media, generated jobs, OAuth credentials, model weights, API keys or private logs.
- Do not include personal email addresses, usernames, private hostnames or absolute local paths such as `C:\Users\<name>`, `/Users/<name>` or `/home/<name>`.
- Use a GitHub noreply address or a non-personal project identity for Git author metadata.

## Code style

- Prefer standard-library solutions when they remain readable.
- Keep backend secrets out of URLs, command lines and logs.
- Treat subtitle text, filenames and uploaded JSON as untrusted input.
- Keep the browser UI usable on desktop and mobile.
- Use UTF-8 for text, JSON and subtitle fixtures.

## Reporting bugs

Include the application version, operating system, Python/Docker version, FFmpeg version, selected provider/TTS backend, relevant redacted logs and a minimal reproduction. Use the private security process in `SECURITY.md` for vulnerabilities.

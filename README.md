# Synaptiq

Synaptiq is a private study workspace for importing course materials, creating
flashcards with Gemini, and scheduling reviews with a spaced-repetition model.
The web app and desktop app share the same study engine.

The website's review history shows lifetime review count, recall accuracy, study
days, and daily activity for the past week. Its feature navigation links directly
to the study session, course library, progress, and AI/export tools.

## Requirements

- Python 3.10 or later
- Tk support for your Python installation (`python-tk` on some Linux distributions)
- A Gemini API key for card generation, scanned PDFs, images, and audio/video.
  Plain-text documents, searchable PDFs, DOCX, and PPTX can be imported without a key.

## Run the website locally

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
export SYNAPTIQ_PASSWORD="choose-a-private-password"
export SYNAPTIQ_SESSION_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export GEMINI_API_KEY="your-api-key"
uvicorn synaptiq.webapp:app --reload
```

Open `http://127.0.0.1:8000` and sign in with `SYNAPTIQ_PASSWORD`. Keep the
Gemini key and session secret in the server environment; they are never sent to
the browser. Uploaded materials are processed on the server.

## Deploy the website

The Render Blueprint configures the full web app, private password login, and
SQLite storage. Deploy this repository with Render:

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Regan2327/study1)

Set `SYNAPTIQ_PASSWORD` and `GEMINI_API_KEY` when Render prompts for them; the
session secret is generated automatically. The configured free service uses
ephemeral storage, so its database and imported study data can be lost when
Render restarts or redeploys the service. GitHub Pages forwards to the full
Render app rather than publishing the old interactive demo.

## Run the desktop app

```bash
export GEMINI_API_KEY="your-api-key"
synaptiq
```

Alternatively, run `python -m synaptiq.main`. The desktop app also reads a key
from the operating system keychain when the environment variable is not set.
Its SQLite database is stored at `~/.synaptiq/synaptiq.db`.

Version tags (`v*`) build downloadable desktop app packages for Windows,
macOS, and Linux and publish them as GitHub Releases. Extract the package for
your operating system and launch the Synaptiq application inside.

## Tests

```bash
python -m pytest
```

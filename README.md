# Juli Bot

Discord bot with a local, open-source Piper TTS engine. The first catalog entry is **Daniela**, a high-quality Argentine Spanish voice (`es_AR`).

## Features in this foundation

- `/join`: connect to the voice channel you're in.
- `/leave`: disconnect.
- `/voices`: list configured Piper voices.
- `/voice`: select a voice for the current server.
- `/speak`: synthesize text locally with Piper and play it in Discord.
- Automatic first-use download of the ONNX model and its JSON configuration.
- SHA-256 verification of the model before it is cached.
- Model files stay outside Git, under `JULI_DATA_DIR/voices`.

## Run locally

Requirements: Python 3.11+, FFmpeg, and a Discord application with a bot token.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `DISCORD_TOKEN` in your shell or load it from your local environment manager, then run:

```bash
python bot.py
```

Do not commit `.env` or paste the token into source files, issues, or logs. Enable the bot's applications.commands scope when inviting it. The current slash commands do not require Message Content Intent.

## GitHub and hosting

GitHub Actions in this repository only validates the code. It does **not** keep a Discord bot online: hosted Actions runners are temporary jobs, not an always-on server. Do not use a workflow loop as bot hosting.

For 24/7 operation, deploy the Dockerfile as a persistent **worker/background service** on a hosting provider. Configure:

- Secret/environment variable: `DISCORD_TOKEN` (the bot token).
- `JULI_DATA_DIR`: the mount path of a persistent disk, for example `/var/data`.
- Optional `PIPER_VOICE`: defaults to `es_AR-daniela-high`.

Attach persistent storage at the configured data directory so the ~114 MB voice model is downloaded once and survives restarts. The bot can run without a web server; it connects outbound to Discord.

For a later GitHub Actions deployment workflow, add only the hosting provider's deployment token as a GitHub Actions secret. The Discord bot token belongs in the hosting service's environment settings, not in the repository.

## Voice source and licensing

The Daniela model and its configuration are fetched from the public [Piper voices repository](https://huggingface.co/rhasspy/piper-voices). The catalog pins the model revision and checks the ONNX file's SHA-256 before use. The model card identifies the voice dataset and license; review that card before redistributing or adding another voice.

Piper's engine is distributed under GPL-3.0-or-later. Voice model licenses are separate and can vary by model. See the [Piper engine](https://github.com/OHF-Voice/piper1-gpl), [Piper licensing notes](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md), and the [Daniela model card](https://huggingface.co/rhasspy/piper-voices/tree/main/es/es_AR/daniela/high).

## Current scope

This is the first TTS foundation. It currently reads text through `/speak`; automatic reading of every channel message, persistent per-server preferences, queues, and a separate TTS service/API are intentionally left for later stages.

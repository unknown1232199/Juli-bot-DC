from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("JULI_DATA_DIR", str(ROOT / "data")))
VOICE_DIR = DATA_DIR / "voices"
OUTPUT_DIR = Path(tempfile.gettempdir()) / "juli-tts"
CATALOG_PATH = ROOT / "voices.json"
DEFAULT_VOICE = os.getenv("PIPER_VOICE", "es_AR-daniela-high")
PIPER_BIN = os.getenv("PIPER_BIN", "piper")
MAX_TEXT_LENGTH = 1200

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("juli-bot")

with CATALOG_PATH.open("r", encoding="utf-8") as catalog_file:
    VOICES = json.load(catalog_file)["voices"]

download_lock = threading.Lock()
guild_voices: dict[int, str] = {}


def get_voice(voice_id: str) -> dict:
    voice = VOICES.get(voice_id)
    if voice is None:
        raise ValueError(f"Voz no disponible: {voice_id}")
    return voice


def download_file(url: str, destination: Path, expected_sha256: str | None = None) -> None:
    import urllib.request

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    digest = hashlib.sha256()

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "JuliBot/0.1 (Piper voice downloader)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
        if expected_sha256 and digest.hexdigest().lower() != expected_sha256.lower():
            raise RuntimeError(f"SHA-256 incorrecto para {destination.name}")
        if destination.suffix == ".json":
            parsed = json.loads(temporary.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                raise RuntimeError("Configuración de voz inválida")
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def ensure_voice_files(voice_id: str) -> tuple[Path, Path]:
    voice = get_voice(voice_id)
    model_path = VOICE_DIR / f"{voice_id}.onnx"
    config_path = VOICE_DIR / f"{voice_id}.onnx.json"

    with download_lock:
        if not model_path.is_file():
            log.info("Descargando modelo Piper: %s", voice_id)
            download_file(voice["model_url"], model_path, voice.get("sha256"))
        if not config_path.is_file():
            log.info("Descargando configuración Piper: %s", voice_id)
            download_file(voice["config_url"], config_path)

    return model_path, config_path


def synthesize(text: str, voice_id: str, output_path: Path) -> None:
    model_path, _ = ensure_voice_files(voice_id)
    executable = shutil.which(PIPER_BIN)
    if executable is None:
        raise RuntimeError("No se encontró Piper. Comprueba la instalación de piper-tts.")

    result = subprocess.run(
        [executable, "--model", str(model_path), "--output_file", str(output_path)],
        input=text,
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )
    if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        details = (result.stderr or result.stdout or "Error desconocido de Piper")[-1200:]
        output_path.unlink(missing_ok=True)
        raise RuntimeError(f"Piper no pudo generar el audio: {details}")


class JuliBot(commands.Bot):
    async def setup_hook(self) -> None:
        await self.tree.sync()
        log.info("Comandos de aplicación sincronizados.")


intents = discord.Intents.default()
bot = JuliBot(command_prefix="!", intents=intents)


@bot.event
async def on_ready() -> None:
    log.info("Conectado como %s (%s)", bot.user, bot.user.id if bot.user else "sin ID")


@bot.tree.command(name="join", description="Conecta Juli al canal de voz en el que estás.")
async def join(interaction: discord.Interaction) -> None:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("Este comando solo funciona dentro de un servidor.", ephemeral=True)
        return

    channel = interaction.user.voice.channel if interaction.user.voice else None
    if channel is None:
        await interaction.response.send_message("Primero tienes que entrar a un canal de voz.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    try:
        current = interaction.guild.voice_client
        if current and current.is_connected():
            await current.move_to(channel)
        else:
            await channel.connect()
        await interaction.followup.send(f"Conectado a **{channel.name}**.")
    except discord.DiscordException as error:
        log.exception("No se pudo conectar al canal de voz")
        await interaction.followup.send(f"No pude conectarme: {error}")


@bot.tree.command(name="leave", description="Desconecta Juli del canal de voz.")
async def leave(interaction: discord.Interaction) -> None:
    voice_client = interaction.guild.voice_client if interaction.guild else None
    if voice_client and voice_client.is_connected():
        await voice_client.disconnect()
        await interaction.response.send_message("Me desconecté del canal de voz.", ephemeral=True)
    else:
        await interaction.response.send_message("No estoy conectado a un canal de voz.", ephemeral=True)


@bot.tree.command(name="voices", description="Muestra las voces Piper disponibles.")
async def voices(interaction: discord.Interaction) -> None:
    lines = []
    for voice_id, voice in VOICES.items():
        lines.append(
            f"**{voice['display_name']}** — {voice['language']} · {voice['quality']} "
            f"· `{voice_id}`"
        )
    embed = discord.Embed(
        title="Voces Piper disponibles",
        description="\n".join(lines) or "No hay voces configuradas.",
        color=discord.Color.blurple(),
    )
    embed.set_footer(text="Los modelos se descargan automáticamente al usarlos por primera vez.")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="voice", description="Selecciona la voz que Juli usará en este servidor.")
@app_commands.describe(voice_id="Identificador de la voz Piper")
async def voice(interaction: discord.Interaction, voice_id: str) -> None:
    if voice_id not in VOICES:
        await interaction.response.send_message("Esa voz no está en el catálogo.", ephemeral=True)
        return
    if not interaction.guild:
        await interaction.response.send_message("Este comando solo funciona dentro de un servidor.", ephemeral=True)
        return
    guild_voices[interaction.guild.id] = voice_id
    await interaction.response.send_message(
        f"Voz seleccionada: **{VOICES[voice_id]['display_name']}**.",
        ephemeral=True,
    )


@bot.tree.command(name="speak", description="Lee un texto en el canal de voz de Juli.")
@app_commands.describe(text="Texto que quieres convertir en voz")
async def speak(interaction: discord.Interaction, text: app_commands.Range[str, 1, MAX_TEXT_LENGTH]) -> None:
    if not interaction.guild:
        await interaction.response.send_message("Este comando solo funciona dentro de un servidor.", ephemeral=True)
        return

    voice_client = interaction.guild.voice_client
    if not voice_client or not voice_client.is_connected():
        await interaction.response.send_message("Usa primero `/join` para conectarme a un canal de voz.", ephemeral=True)
        return
    if voice_client.is_playing() or voice_client.is_paused():
        await interaction.response.send_message("Estoy reproduciendo otro audio. Inténtalo cuando termine.", ephemeral=True)
        return

    voice_id = guild_voices.get(interaction.guild.id, DEFAULT_VOICE)
    await interaction.response.defer(ephemeral=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{uuid.uuid4().hex}.wav"

    try:
        await asyncio.to_thread(synthesize, text, voice_id, output_path)
        if not voice_client.is_connected():
            output_path.unlink(missing_ok=True)
            await interaction.followup.send("Me desconecté antes de terminar el audio.")
            return

        loop = asyncio.get_running_loop()

        def cleanup(error: Exception | None) -> None:
            if error:
                log.error("Error durante la reproducción: %s", error)
            loop.call_soon_threadsafe(lambda: output_path.unlink(missing_ok=True))

        voice_client.play(discord.FFmpegPCMAudio(str(output_path)), after=cleanup)
        await interaction.followup.send(f"Leyendo con **{VOICES[voice_id]['display_name']}**.")
    except (RuntimeError, OSError, subprocess.SubprocessError, discord.DiscordException) as error:
        output_path.unlink(missing_ok=True)
        log.exception("Falló la generación o reproducción TTS")
        await interaction.followup.send(f"No pude generar el audio: {str(error)[:900]}")


def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Falta la variable de entorno DISCORD_TOKEN.")
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()

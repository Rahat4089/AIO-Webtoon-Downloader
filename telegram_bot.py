#!/usr/bin/env python3
"""
Pyrofork Telegram bot UI for aio-dl.py.

Environment variables required:
  - API_ID
  - API_HASH
  - BOT_TOKEN
Optional:
  - AIO_OUTPUT_DIR
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Deque, Dict, List, Optional

try:
    from pyrofork import Client, filters
    from pyrofork.types import InlineKeyboardButton, InlineKeyboardMarkup
except ImportError:
    # Fallback for environments where pyrofork exposes pyrogram namespace.
    from pyrogram import Client, filters
    from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup


REPO_DIR = Path(__file__).resolve().parent
AIO_DL = REPO_DIR / "aio-dl.py"
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

MIN_QUALITY = 1
MAX_QUALITY = 100
MIN_SCALING = 1
MAX_SCALING = 100


@dataclass
class ChatConfig:
    urls: List[str] = field(default_factory=list)
    chapters: str = "all"
    fmt: str = "epub"
    epub_layout: str = "vertical"
    language: str = "en"
    quality: int = 85
    scaling: int = 100
    output_dir: str = field(default_factory=lambda: os.getenv("AIO_OUTPUT_DIR", "comics"))
    cookies: str = ""
    group: str = ""
    split: str = ""
    jobs: int = 1

    save_params: bool = True
    keep_chapters: bool = True
    keep_images: bool = False
    mix_by_upvote: bool = False
    no_partials: bool = False
    no_processing: bool = False
    verbose: bool = True
    debug: bool = False

    awaiting_field: Optional[str] = None


@dataclass
class DownloadJob:
    process: asyncio.subprocess.Process
    status_message_id: int
    task: asyncio.Task
    logs: Deque[str] = field(default_factory=lambda: deque(maxlen=18))


SESSIONS: Dict[int, ChatConfig] = {}
JOBS: Dict[int, DownloadJob] = {}


def session_for(chat_id: int) -> ChatConfig:
    if chat_id not in SESSIONS:
        SESSIONS[chat_id] = ChatConfig()
    return SESSIONS[chat_id]


def mark(value: bool) -> str:
    return "ON" if value else "OFF"


def trim_for_message(text: str, limit: int = 3900) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 40] + "\n\n... output truncated ..."


def format_panel_text(cfg: ChatConfig, running: bool) -> str:
    urls_preview = "\n".join(f"- {u}" for u in cfg.urls[:3]) if cfg.urls else "- (no URLs set)"
    if len(cfg.urls) > 3:
        urls_preview += f"\n- ... and {len(cfg.urls) - 3} more"

    status = "RUNNING" if running else "IDLE"
    return (
        "AIO Downloader Bot\n"
        f"Status: {status}\n\n"
        "Current Setup:\n"
        f"- URLs: {len(cfg.urls)}\n"
        f"- Chapters: {cfg.chapters}\n"
        f"- Format: {cfg.fmt}\n"
        f"- EPUB layout: {cfg.epub_layout}\n"
        f"- Language: {cfg.language}\n"
        f"- Quality: {cfg.quality}\n"
        f"- Scaling: {cfg.scaling}\n"
        f"- Jobs: {cfg.jobs}\n"
        f"- Output dir: {cfg.output_dir}\n\n"
        "Flags:\n"
        f"- save_params: {mark(cfg.save_params)}\n"
        f"- keep_chapters: {mark(cfg.keep_chapters)}\n"
        f"- keep_images: {mark(cfg.keep_images)}\n"
        f"- mix_by_upvote: {mark(cfg.mix_by_upvote)}\n"
        f"- no_partials: {mark(cfg.no_partials)}\n"
        f"- no_processing: {mark(cfg.no_processing)}\n"
        f"- verbose: {mark(cfg.verbose)}\n"
        f"- debug: {mark(cfg.debug)}\n\n"
        "URLs Preview:\n"
        f"{urls_preview}\n"
    )


def top_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("New Download", callback_data="menu:setup")],
            [InlineKeyboardButton("Help", callback_data="menu:help"), InlineKeyboardButton("Reset", callback_data="menu:reset")],
        ]
    )


def setup_keyboard(cfg: ChatConfig, running: bool) -> InlineKeyboardMarkup:
    fmt_row = [
        InlineKeyboardButton(("✅ " if cfg.fmt == "epub" else "") + "EPUB", callback_data="set:fmt:epub"),
        InlineKeyboardButton(("✅ " if cfg.fmt == "pdf" else "") + "PDF", callback_data="set:fmt:pdf"),
        InlineKeyboardButton(("✅ " if cfg.fmt == "cbz" else "") + "CBZ", callback_data="set:fmt:cbz"),
    ]

    layout_row = [
        InlineKeyboardButton(("✅ " if cfg.epub_layout == "vertical" else "") + "Vertical", callback_data="set:layout:vertical"),
        InlineKeyboardButton(("✅ " if cfg.epub_layout == "page" else "") + "Page", callback_data="set:layout:page"),
    ]

    quality_row = [
        InlineKeyboardButton("Q -5", callback_data="set:q:minus"),
        InlineKeyboardButton(f"Q {cfg.quality}", callback_data="noop"),
        InlineKeyboardButton("Q +5", callback_data="set:q:plus"),
    ]

    scaling_row = [
        InlineKeyboardButton("S -5", callback_data="set:s:minus"),
        InlineKeyboardButton(f"S {cfg.scaling}", callback_data="noop"),
        InlineKeyboardButton("S +5", callback_data="set:s:plus"),
    ]

    toggle_row_1 = [
        InlineKeyboardButton(f"save_params {mark(cfg.save_params)}", callback_data="toggle:save_params"),
        InlineKeyboardButton(f"keep_ch {mark(cfg.keep_chapters)}", callback_data="toggle:keep_chapters"),
    ]
    toggle_row_2 = [
        InlineKeyboardButton(f"keep_img {mark(cfg.keep_images)}", callback_data="toggle:keep_images"),
        InlineKeyboardButton(f"no_proc {mark(cfg.no_processing)}", callback_data="toggle:no_processing"),
    ]
    toggle_row_3 = [
        InlineKeyboardButton(f"verbose {mark(cfg.verbose)}", callback_data="toggle:verbose"),
        InlineKeyboardButton(f"debug {mark(cfg.debug)}", callback_data="toggle:debug"),
    ]
    toggle_row_4 = [
        InlineKeyboardButton(f"mix_vote {mark(cfg.mix_by_upvote)}", callback_data="toggle:mix_by_upvote"),
        InlineKeyboardButton(f"no_partials {mark(cfg.no_partials)}", callback_data="toggle:no_partials"),
    ]

    input_row_1 = [
        InlineKeyboardButton("Set URLs", callback_data="ask:urls"),
        InlineKeyboardButton("Set Chapters", callback_data="ask:chapters"),
    ]
    input_row_2 = [
        InlineKeyboardButton("Set Language", callback_data="ask:language"),
        InlineKeyboardButton("Set Group", callback_data="ask:group"),
    ]
    input_row_3 = [
        InlineKeyboardButton("Set Output Dir", callback_data="ask:output_dir"),
        InlineKeyboardButton("Set Split", callback_data="ask:split"),
    ]
    input_row_4 = [
        InlineKeyboardButton("Set Cookies", callback_data="ask:cookies"),
        InlineKeyboardButton("Set Jobs", callback_data="ask:jobs"),
    ]

    action_row = (
        [InlineKeyboardButton("Stop Download", callback_data="job:stop")]
        if running
        else [InlineKeyboardButton("Start Download", callback_data="job:start")]
    )

    bottom_row = [InlineKeyboardButton("Main Menu", callback_data="menu:main")]

    return InlineKeyboardMarkup(
        [
            fmt_row,
            layout_row,
            quality_row,
            scaling_row,
            toggle_row_1,
            toggle_row_2,
            toggle_row_3,
            toggle_row_4,
            input_row_1,
            input_row_2,
            input_row_3,
            input_row_4,
            action_row,
            bottom_row,
        ]
    )


def build_command(cfg: ChatConfig) -> List[str]:
    cmd: List[str] = [sys.executable, str(AIO_DL)]
    cmd.extend(cfg.urls)

    cmd.extend(["--chapters", cfg.chapters])
    cmd.extend(["--format", cfg.fmt])
    cmd.extend(["--language", cfg.language])
    cmd.extend(["--quality", str(cfg.quality)])
    cmd.extend(["--scaling", str(cfg.scaling)])
    cmd.extend(["--output-dir", cfg.output_dir])

    if cfg.fmt == "epub":
        cmd.extend(["--epub-layout", cfg.epub_layout])
    if cfg.cookies:
        cmd.extend(["--cookies", cfg.cookies])
    if cfg.group:
        for g in [x.strip() for x in cfg.group.split(",") if x.strip()]:
            cmd.extend(["--group", g])
    if cfg.split:
        cmd.extend(["--split", cfg.split])
    if len(cfg.urls) > 1 and cfg.jobs > 1:
        cmd.extend(["--jobs", str(cfg.jobs)])

    if cfg.save_params:
        cmd.append("--save-params")
    if cfg.keep_chapters:
        cmd.append("--keep-chapters")
    if cfg.keep_images:
        cmd.append("--keep-images")
    if cfg.mix_by_upvote:
        cmd.append("--mix-by-upvote")
    if cfg.no_partials:
        cmd.append("--no-partials")
    if cfg.no_processing:
        cmd.append("--no-processing")
    if cfg.verbose:
        cmd.append("--verbose")
    if cfg.debug:
        cmd.append("--debug")
    return cmd


async def render_setup(client: Client, chat_id: int, message_id: int) -> None:
    cfg = session_for(chat_id)
    running = chat_id in JOBS
    try:
        await client.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=format_panel_text(cfg, running),
            reply_markup=setup_keyboard(cfg, running),
        )
    except Exception:
        await client.send_message(
            chat_id,
            format_panel_text(cfg, running),
            reply_markup=setup_keyboard(cfg, running),
        )


async def safe_refresh_setup(client: Client, chat_id: int) -> None:
    cfg = session_for(chat_id)
    running = chat_id in JOBS
    await client.send_message(
        chat_id,
        format_panel_text(cfg, running),
        reply_markup=setup_keyboard(cfg, running),
    )


def update_quality(cfg: ChatConfig, direction: str) -> None:
    delta = 5 if direction == "plus" else -5
    cfg.quality = max(MIN_QUALITY, min(MAX_QUALITY, cfg.quality + delta))


def update_scaling(cfg: ChatConfig, direction: str) -> None:
    delta = 5 if direction == "plus" else -5
    cfg.scaling = max(MIN_SCALING, min(MAX_SCALING, cfg.scaling + delta))


async def stream_download_output(client: Client, chat_id: int) -> None:
    job = JOBS[chat_id]
    cfg = session_for(chat_id)
    proc = job.process
    last_update = 0.0
    loop = asyncio.get_running_loop()

    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        decoded = line.decode("utf-8", errors="replace").rstrip()
        if decoded:
            job.logs.append(decoded)
        now = loop.time()
        if now - last_update >= 2.5:
            last_update = now
            preview = "\n".join(job.logs) or "(waiting for output)"
            text = trim_for_message(
                "Download running...\n\n"
                f"Format: {cfg.fmt} | Chapters: {cfg.chapters}\n"
                f"URLs: {len(cfg.urls)}\n\n"
                "Recent logs:\n"
                f"{preview}"
            )
            try:
                await client.edit_message_text(
                    chat_id=chat_id,
                    message_id=job.status_message_id,
                    text=text,
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("Stop Download", callback_data="job:stop")]]
                    ),
                )
            except Exception:
                pass

    rc = await proc.wait()
    logs_tail = "\n".join(job.logs) or "(no output captured)"
    result = "SUCCESS" if rc == 0 else f"FAILED (code {rc})"
    final_text = trim_for_message(
        f"Download finished: {result}\n\n"
        "Last logs:\n"
        f"{logs_tail}"
    )

    try:
        await client.edit_message_text(
            chat_id=chat_id,
            message_id=job.status_message_id,
            text=final_text,
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("Open Setup Panel", callback_data="menu:setup")]]
            ),
        )
    except Exception:
        await client.send_message(chat_id, final_text)

    JOBS.pop(chat_id, None)


async def start_download(client: Client, chat_id: int) -> str:
    if chat_id in JOBS:
        return "A download is already running."

    cfg = session_for(chat_id)
    if not cfg.urls:
        return "Set at least one URL first."

    cmd = build_command(cfg)
    status = await client.send_message(
        chat_id,
        "Preparing download process...",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Stop Download", callback_data="job:stop")]]
        ),
    )

    process = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(REPO_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    JOBS[chat_id] = DownloadJob(
        process=process,
        status_message_id=status.id,
        task=asyncio.create_task(asyncio.sleep(0)),
    )
    JOBS[chat_id].task = asyncio.create_task(stream_download_output(client, chat_id))
    return "Download started."


async def stop_download(chat_id: int) -> str:
    job = JOBS.get(chat_id)
    if not job:
        return "No running download."
    if job.process.returncode is None:
        job.process.terminate()
    return "Stopping download..."


def toggle_field(cfg: ChatConfig, field_name: str) -> None:
    current = getattr(cfg, field_name)
    setattr(cfg, field_name, not current)


def set_waiting(cfg: ChatConfig, field_name: str) -> str:
    cfg.awaiting_field = field_name
    hints = {
        "urls": "Send one or more URLs (one per line).",
        "chapters": "Send chapters value (examples: all, 1-10, 5-, -30, 1,3,5-7).",
        "language": "Send language code (example: en).",
        "group": "Send preferred groups separated by commas.",
        "output_dir": "Send output directory path (relative or absolute).",
        "split": "Send split value (examples: 10ch, 400MB).",
        "cookies": "Send cookie string.",
        "jobs": "Send jobs value (1-8).",
    }
    return hints.get(field_name, "Send value.")


def apply_waiting_input(cfg: ChatConfig, text: str) -> str:
    field_name = cfg.awaiting_field
    if not field_name:
        return "No pending field."

    value = text.strip()
    if not value:
        cfg.awaiting_field = None
        return "Input cancelled (empty text)."

    try:
        if field_name == "urls":
            urls = [u for u in URL_RE.findall(text) if u]
            if not urls:
                cfg.awaiting_field = None
                return "No valid URL found."
            cfg.urls = urls
            msg = f"Saved {len(urls)} URL(s)."
        elif field_name == "chapters":
            cfg.chapters = value
            msg = f"Chapters set to: {value}"
        elif field_name == "language":
            cfg.language = value
            msg = f"Language set to: {value}"
        elif field_name == "group":
            cfg.group = value
            msg = "Group preference saved."
        elif field_name == "output_dir":
            cfg.output_dir = value
            msg = f"Output dir set to: {value}"
        elif field_name == "split":
            cfg.split = value
            msg = f"Split set to: {value}"
        elif field_name == "cookies":
            cfg.cookies = value
            msg = "Cookies updated."
        elif field_name == "jobs":
            jobs = int(value)
            if jobs < 1 or jobs > 8:
                raise ValueError("jobs out of range")
            cfg.jobs = jobs
            msg = f"Jobs set to: {jobs}"
        else:
            msg = "Unknown field."
    except Exception:
        msg = "Invalid value."

    cfg.awaiting_field = None
    return msg


def reset_session(cfg: ChatConfig) -> None:
    cfg.urls = []
    cfg.chapters = "all"
    cfg.fmt = "epub"
    cfg.epub_layout = "vertical"
    cfg.language = "en"
    cfg.quality = 85
    cfg.scaling = 100
    cfg.output_dir = os.getenv("AIO_OUTPUT_DIR", "comics")
    cfg.cookies = ""
    cfg.group = ""
    cfg.split = ""
    cfg.jobs = 1
    cfg.save_params = True
    cfg.keep_chapters = True
    cfg.keep_images = False
    cfg.mix_by_upvote = False
    cfg.no_partials = False
    cfg.no_processing = False
    cfg.verbose = True
    cfg.debug = False
    cfg.awaiting_field = None


def create_bot() -> Client:
    api_id = os.getenv("API_ID")
    api_hash = os.getenv("API_HASH")
    bot_token = os.getenv("BOT_TOKEN")

    if not api_id or not api_hash or not bot_token:
        raise RuntimeError("Missing API_ID/API_HASH/BOT_TOKEN environment variables.")
    if not AIO_DL.exists():
        raise RuntimeError(f"aio-dl.py not found at: {AIO_DL}")

    return Client(
        name="aio_downloader_bot",
        api_id=int(api_id),
        api_hash=api_hash,
        bot_token=bot_token,
        workdir=str(REPO_DIR / ".bot_session"),
    )


app = create_bot()


@app.on_message(filters.command("start"))
async def on_start(client: Client, message):
    chat_id = message.chat.id
    session_for(chat_id)
    text = (
        "Welcome to AIO Downloader Bot.\n\n"
        "Use the button UI to configure a download, then press Start Download.\n"
        "Powered by Pyrofork + aio-dl.py"
    )
    await client.send_message(chat_id, text, reply_markup=top_menu_keyboard())


@app.on_message(filters.command("help"))
async def on_help(client: Client, message):
    help_text = (
        "Commands:\n"
        "/start - Open menu\n"
        "/help - Show help\n"
        "/setup - Open setup panel\n\n"
        "Flow:\n"
        "1) Set URLs\n"
        "2) Adjust format/options via buttons\n"
        "3) Start Download\n"
        "4) Watch live logs and stop if needed"
    )
    await client.send_message(message.chat.id, help_text, reply_markup=top_menu_keyboard())


@app.on_message(filters.command("setup"))
async def on_setup(client: Client, message):
    chat_id = message.chat.id
    cfg = session_for(chat_id)
    await client.send_message(
        chat_id,
        format_panel_text(cfg, chat_id in JOBS),
        reply_markup=setup_keyboard(cfg, chat_id in JOBS),
    )


@app.on_message(filters.text & ~filters.command(["start", "help", "setup"]))
async def on_text_input(client: Client, message):
    chat_id = message.chat.id
    cfg = session_for(chat_id)
    text = message.text or ""

    if cfg.awaiting_field:
        result = apply_waiting_input(cfg, text)
        await client.send_message(chat_id, result)
        await safe_refresh_setup(client, chat_id)
        return

    urls = URL_RE.findall(text)
    if urls:
        cfg.urls = urls
        await client.send_message(chat_id, f"Captured {len(urls)} URL(s).")
        await safe_refresh_setup(client, chat_id)
        return

    await client.send_message(
        chat_id,
        "Use /setup or press New Download to open the button UI.",
        reply_markup=top_menu_keyboard(),
    )


@app.on_callback_query()
async def on_callback(client: Client, callback_query):
    chat_id = callback_query.message.chat.id
    message_id = callback_query.message.id
    data = callback_query.data or ""
    cfg = session_for(chat_id)

    if data == "noop":
        await callback_query.answer()
        return

    if data == "menu:main":
        await client.edit_message_text(
            chat_id,
            message_id,
            "Main Menu",
            reply_markup=top_menu_keyboard(),
        )
        await callback_query.answer()
        return

    if data == "menu:help":
        await client.edit_message_text(
            chat_id,
            message_id,
            "Use New Download to open setup.\nUse buttons to tune options.\nPress Start Download when ready.",
            reply_markup=top_menu_keyboard(),
        )
        await callback_query.answer()
        return

    if data == "menu:reset":
        reset_session(cfg)
        await client.edit_message_text(
            chat_id,
            message_id,
            "Session reset completed.",
            reply_markup=top_menu_keyboard(),
        )
        await callback_query.answer("Reset done.")
        return

    if data == "menu:setup":
        await render_setup(client, chat_id, message_id)
        await callback_query.answer()
        return

    if data.startswith("set:fmt:"):
        cfg.fmt = data.split(":")[-1]
        await render_setup(client, chat_id, message_id)
        await callback_query.answer("Format updated.")
        return

    if data.startswith("set:layout:"):
        cfg.epub_layout = data.split(":")[-1]
        await render_setup(client, chat_id, message_id)
        await callback_query.answer("Layout updated.")
        return

    if data.startswith("set:q:"):
        update_quality(cfg, data.split(":")[-1])
        await render_setup(client, chat_id, message_id)
        await callback_query.answer("Quality updated.")
        return

    if data.startswith("set:s:"):
        update_scaling(cfg, data.split(":")[-1])
        await render_setup(client, chat_id, message_id)
        await callback_query.answer("Scaling updated.")
        return

    if data.startswith("toggle:"):
        field_name = data.split(":", 1)[1]
        if hasattr(cfg, field_name):
            toggle_field(cfg, field_name)
            await render_setup(client, chat_id, message_id)
            await callback_query.answer("Toggled.")
            return

    if data.startswith("ask:"):
        field_name = data.split(":", 1)[1]
        prompt = set_waiting(cfg, field_name)
        await callback_query.answer()
        await client.send_message(chat_id, prompt)
        return

    if data == "job:start":
        result = await start_download(client, chat_id)
        await callback_query.answer(result, show_alert=False)
        await safe_refresh_setup(client, chat_id)
        return

    if data == "job:stop":
        result = await stop_download(chat_id)
        await callback_query.answer(result, show_alert=False)
        return

    await callback_query.answer("Unknown action.")


if __name__ == "__main__":
    app.run()

# Flash Download Manager (FlashDM) — High-Speed Desktop Transfer Suite

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A modern, lightweight, 16-connection desktop media and file download manager built with Python, CustomTkinter, `yt-dlp`, `ffmpeg`, and `aria2c`.

---

## Features

- **16x Turbo Multi-Connection Engine (`aria2c`)**:
  - Accelerates both YouTube streams and direct file transfers by splitting files into 16 concurrent segments (`-s 16 -x 16 -k 1M`).
  - Automatic graceful fallback to native downloaders when a server or stream does not support byte ranges.
  - Real-time 16-Segment Turbo Stream Visualizer in the Active Task Card.
- **YouTube Media & Playlist Engine (`yt-dlp` + FFmpeg)**:
  - **Video Mode**: Customizable resolution (360p, 480p, 720p, 1080p, 1440p, 2160p/4K) and target frame rate (30 fps vs 60 fps).
  - **Audio-Only Mode**: Extracts high-bitrate MP3 audio (up to 320 kbps) with embedded cover thumbnails and metadata tags.
  - **Selective Playlist Downloading**: Range syntax (`1-10, 15, 20-80`) and interactive video checklist modal.
  - **Subtitles / CC**: Optional automatic extraction and conversion of subtitles to `.srt`.
- **Direct Link Downloader (`aria2c` / `requests`)**:
  - Handles arbitrary direct links (MP4, MP3, ZIP, EXE, ISO, etc.).
  - Pause & Resume support via `.aria2` control files and HTTP `Range` headers.
- **Browser Extension & Authenticated Local HTTP Bridge**:
  - Includes a Manifest V3 Chrome/Chromium extension (`extension/`) communicating with FlashDM over `127.0.0.1:6880`.
  - Secured with strict extension `Origin` validation (rejecting web origins with `403`) and a per-installation random bearer token (`X-FlashDM-Token`).
- **Power-User Desktop Capabilities**:
  - Sequential FIFO Download Queue, Bandwidth Speed Limiter, Background Clipboard URL Sniffer, and 60s Auto-Shutdown on queue completion.

---

## Prerequisites & Installation

### 1. Python Environment
Python **3.11+** is required (tested on Python 3.13).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> **Keeping YouTube extraction up to date:** YouTube frequently updates its player scripts. Refresh `yt-dlp` whenever extractions fail:
> ```powershell
> pip install -U "yt-dlp[default]"
> ```

### 2. External System Tools

- **aria2 (`aria2c`) — 16x Turbo Acceleration**:
  - Windows: `winget install aria2`
  - macOS: `brew install aria2`
  - Linux: `sudo apt install aria2`
- **FFmpeg (`ffmpeg` and `ffprobe`) — HD Stream Merging & MP3 Extraction**:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux: `sudo apt install ffmpeg`
- **JavaScript Runtime (`deno`) — YouTube Signature Challenge Solver**:
  - Windows: `winget install DenoLand.Deno`

*Alternative:* Place `aria2c.exe`, `ffmpeg.exe`, `ffprobe.exe`, and `deno.exe` in the project root or `bin/` folder.

---

## Running Flash Download Manager

### Launching the Graphical Interface
```powershell
python main.py
```

### Browser Extension & Local HTTP Bridge Setup (1-Step Pairing)
When FlashDM launches, it starts an authenticated local HTTP bridge on `http://127.0.0.1:6880` and generates a per-installation random token stored in:
- **Windows:** `%APPDATA%\FlashDM\FlashDownloadManager\bridge_token`
- **macOS / Linux:** `~/.config/FlashDownloadManager/bridge_token` (or platform config dir, mode `0600`)

To pair the Chrome/Edge extension:
1. Open `chrome://extensions`, enable **Developer mode**, and click **Load unpacked** pointing to the `extension/` folder.
2. Open the **FlashDM** extension popup, paste the token from your `bridge_token` file into **Bridge Auth Token**, and click **Save**.

All `POST /download` requests require the `X-FlashDM-Token` header and reject untrusted web `Origin` headers (`http://` / `https://`) with HTTP `403`.

### Building the Standalone Portable Package
```powershell
pyinstaller --noconfirm FlashDownloadManager.spec
Compress-Archive -Path "dist\FlashDownloadManager\*" -DestinationPath "FlashDownloadManager_v3.zip" -Force
```

---

## Running Tests & Linter

```powershell
# Run unit and integration tests (excluding live network tests)
python -m pytest -q -m "not network"

# Run linter
ruff check .
```

---

## Configuration & Logs

- **Settings Storage**:
  - Windows: `%APPDATA%\FlashDM\FlashDownloadManager\settings.json`
- **Bridge Auth Token**:
  - Windows: `%APPDATA%\FlashDM\FlashDownloadManager\bridge_token`
- **Application Logs**:
  - Windows: `%LOCALAPPDATA%\FlashDM\FlashDownloadManager\Logs\flashdm.log`

---

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

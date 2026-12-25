# voicePCController

A lightweight desktop chat app that connects a **local Ollama LLM** to [`windows-mcp`](https://github.com/cursortouch/windows-mcp) (included as a Git submodule) with a **draggable, always-on-top touch overlay** to return to the app whenever it is minimized or behind other windows.

## Features

- **Hands-free voice input (enabled by default)** powered locally by **NVIDIA Parakeet TDT 0.6B v3 (`int8`)** via `onnx-asr` + `sounddevice` — fast on CPU, strong across diverse global accents, with automatic echo suppression while TTS is speaking (and selectable Whisper/Parakeet models in **Settings**).
- **Built-in Text-to-Speech (`Speak` toggle)** using native Windows SAPI so model responses are read out loud automatically.
- **Text-box chat UI** split into two independently resizable halves (upper **Model Responses**, lower **Your Prompt**) with live **Thinking** toggle, **tokens/sec** speed readout, tool-call logs, and a **Stop** button.
- **Playwright MCP (Microsoft Edge) + Windows-MCP**: uses Microsoft's `@playwright/mcp --browser=msedge` for navigating, reading, clicking, and typing inside websites, alongside `windows-mcp`, `OpenEdge`, and `ListWindows` for desktop apps, files, and PowerShell.
- **Floating touch overlay (`AI` button)**: stays on top of all windows, can be dragged anywhere on screen (position is remembered), lights up cyan when hearing your voice and pulses amber while running tools, and restores/focuses the app with a single tap.
- **Auto-minimize while running** (optional toggle) so `windows-mcp` has an unobstructed desktop while executing commands.
- **Built-in Ollama + MCP Settings**: auto-detects installed Ollama models, configures `num_ctx`, enabled tools, Playwright browser (`msedge`/`chrome`/`chromium`/`firefox`), and supports both `stdio` and `streamable-http`.

## Prerequisites (Windows 10 / 11)

1. **Python 3.14+** (required by `windows-mcp`) — install from https://www.python.org/downloads/ with **Add python.exe to PATH** checked.
2. **`uv`** (Python package manager):
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
3. **Ollama** — install from https://ollama.com/download and pull a tool-calling model:
   ```powershell
   ollama pull qwen3:8b
   ```

## Cloning This Repository (with Submodules)

Use `--recurse-submodules` so `windows-mcp` is cloned automatically alongside this repo:

```bash
git clone --recurse-submodules https://github.com/manavjeetsingh/voicePCController.git
cd voicePCController
```

### Already cloned without `--recurse-submodules`?

Initialize and fetch the submodule inside the repository:

```bash
git submodule update --init --recursive
```

*(Alternatively, running either update script below will initialize and fetch `windows-mcp` automatically.)*

## Quick Install & Run on Windows 10 / 11

After cloning with `--recurse-submodules`, run the Windows installer script in PowerShell. It automatically installs `uv`, Python 3.14, and all dependencies for both this app and `windows-mcp`, then lists your locally installed Ollama models and lets you choose which one to use (if no models are installed yet, it prompts you to download one and re-run):

```powershell
powershell -ExecutionPolicy Bypass -File .\install_windows.ps1
```

Optional flag:
- Add a clickable Desktop shortcut: `powershell -ExecutionPolicy Bypass -File .\install_windows.ps1 -CreateDesktopShortcut`

Then launch the app:

```powershell
.\run_app.ps1
```

*(If PowerShell's execution policy blocks local scripts: `powershell -ExecutionPolicy Bypass -File .\run_app.ps1`, or run `uv run voice-pc-controller` directly.)*

### Using the Floating Touch Overlay

- Click **Minimize to Overlay** (or minimize the window normally, or enable **Auto-minimize while running**).
- Drag the floating **AI** circle anywhere on screen; its position is saved automatically.
- **Tap** the floating **AI** circle at any time to restore the app and focus the text box.

## Pulling the Latest `windows-mcp` Updates

Use the update script for your platform to fetch and pull the latest changes from the `windows-mcp` `main` branch.

### Windows (PowerShell)

```powershell
.\update_windows_mcp.ps1
```

If PowerShell's execution policy blocks local scripts:

```powershell
powershell -ExecutionPolicy Bypass -File .\update_windows_mcp.ps1
```

### macOS / Linux (Bash)

```bash
./update_windows_mcp.sh
```

### Saving the Updated Submodule Commit

When the script pulls new commits into `windows-mcp`, commit the updated submodule pointer in `voicePCController` so other devices get the new version:

```bash
git add windows-mcp
git commit -m "Update windows-mcp submodule"
git push
```

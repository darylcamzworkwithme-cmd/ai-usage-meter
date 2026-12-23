# AI Usage Meter (Claude + OpenAI Codex)

A tiny, animated usage meter for **Claude Code** and **OpenAI Codex** on Windows. It shows your 5-hour and weekly limits at a glance on your **desktop**, in your **taskbar tray**, and on the built-in **screen of compatible keyboards**. One switch flips everything between the two AIs: numbers, colours and mascot.

- **Uses what you have:** with only Claude Code or only Codex installed, it shows that one and hides the switch.
- **Works for everyone:** the desktop widget and tray icon need no special hardware.
- **macOS:** an experimental, untested, Claude-only menu bar version is on the [`macos-experimental`](https://github.com/darylcamzworkwithme-cmd/ai-usage-meter/tree/macos-experimental) branch (see its `docs/MACOS.md`). Mac testers wanted.
- **Keyboard screens:** RK N99 supported today, with more keyboards and brands on the roadmap (see [Keyboard compatibility](#keyboard-compatibility)).

> **Unofficial.** Not affiliated with, endorsed by, or supported by Anthropic, OpenAI or Royal Kludge. "Claude" and the Claude pixel mascot are Anthropic's; "OpenAI", "Codex" and the Codex mascot are OpenAI's; "Royal Kludge"/"RK" are Royal Kludge's. Used here for identification only.
>
> ⚠️ **Use at your own risk.** The keyboard feature writes to your keyboard screen's memory using a reverse-engineered protocol. The authors aren't liable for any damage to your keyboard, computer, data or accounts. Read the full **[Disclaimer](DISCLAIMER.md)** before using it.

**Desktop widget** (docked, floating and expanded card), with Claude or OpenAI selected:

![Desktop widget showing Claude on the left and OpenAI on the right](docs/images/desktop-widget.png)

| Keyboard knob screen | Tray icon |
|---|---|
| ![Keyboard knob screen for Claude and OpenAI](docs/images/keyboard-screen.png) | ![Tray icon for Claude and OpenAI](docs/images/tray-icon.png) |

*Example numbers. The blue robot is this project's own stand-in for OpenAI; with the Codex app installed, the meter shows Codex's own mascot instead.*

## Features

- **One switch, two AIs**: click the switch on the pill or card, pick a row in the tray menu, or press `Ctrl+Alt+S`. The widget, card, tray icon and keyboard screen all follow, and on the widget one mascot evolves into the other while the keyboard updates.
- **Desktop widget**: a slim pill docked on the taskbar or floating anywhere. Click it to open a `/usage`-style card with every plan limit, reset times, today's tokens, and a 5-hour activity graph. Works with multiple monitors.
- **Tray icon**: a walking mascot that alternates with your usage %. Hover for details; right-click for the menu.
- **Keyboard screen**: a meter on your keyboard's built-in display (animated mascot, thinking spinner, usage ring, keyboard battery). Currently the RK N99's round knob screen; see compatibility below.
- **Alerts**: Windows notifications at 75% / 90% and when your session resets, for each AI.
- **Hotkeys**: `Ctrl+Alt+W` shows or hides the widget; `Ctrl+Alt+C` shows the meter on the keyboard; `Ctrl+Alt+S` switches AI.

## Keyboard compatibility

The desktop widget and tray icon work on any Windows PC. Keyboard-screen support is per model:

| Status | Keyboards | Notes |
|---|---|---|
| ✅ **Supported (tested)** | **Royal Kludge RK N99** | Round 240×240 knob screen, over the USB cable |
| 🟡 **Possible, help wanted** | Royal Kludge **S98**, **S85**, **N80**, **M87** | These have screens, but RK uses a different protocol on them; RK's own web driver can upload to them, so they're portable |
| 🟢 **Recommended next brand** | **SteelSeries** Apex Pro / Apex 7 (OLED) | Official **GameSense SDK**: no reverse engineering, no risk to the keyboard |
| 🟡 **Possible via community tools** | Ajazz / Epomaker **AK820 Pro**, Ajazz **AKS075**, Yunzii **AL80**, Zuoya **GMK87**, XVX **S-K80** | Independent open-source screen tools exist and could be wrapped as modules |
| 🛠️ **DIY** | QMK/KMK/ESP32 boards with screens or knobs (SmartKnob, HelloWord, …) | You control the firmware, so add a usage screen directly |

Only the RK N99 has been tested; everything else is untested, so use it at your own risk. Details, IDs, screen sizes and sources: **[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)**. To check what you have, run `python tools/detect.py` (read-only). Want to add your keyboard? See [docs/PROMPTS.md](docs/PROMPTS.md) (prompt 4) and open a pull request.

## Build or customize it with an AI coding tool

The whole project was made with Claude Code. [docs/PROMPTS.md](docs/PROMPTS.md) has copy-paste prompts to install it, restyle it, wire up real usage numbers, or adapt it to your own keyboard's screen safely.

## Requirements

- Windows 10/11, Python 3.10+
- Claude Code and/or the OpenAI Codex app, installed and signed in
- Optional: a [compatible keyboard](#keyboard-compatibility) for the keyboard-screen feature (currently the RK N99: USB cable for the screen, Bluetooth for battery level)

## Install

```powershell
git clone https://github.com/darylcamzworkwithme-cmd/ai-usage-meter.git
cd ai-usage-meter
pip install -r requirements.txt
pythonw app.py
```

To start it at login, press `Win+R`, type `shell:startup`, and add a shortcut to:
`"<path-to>\pythonw.exe" "<path-to>\ai-usage-meter\app.py"`

## Where the numbers come from

Both AIs are read through their own official apps, using their own logins. This app never reads, stores or sends a login token.

| | First choice | If that isn't available |
|---|---|---|
| **Claude** | Claude Code's own `/usage` command, run in the background every 5 minutes. It's answered locally: no model call and no usage. If a run ever reports a cost, the app stops using it for 24 hours. | `statusline.py` as your Claude Code status line, then a rough estimate from local logs (labelled "estimated") |
| **OpenAI** | The Codex app's own limits query (no model call) | The last limits Codex saved in its session files |

- The OpenAI side covers **Codex**. Ordinary ChatGPT chats have separate limits that aren't shown.
- Today's token counts and the activity graph come from each app's local logs.
- Choose which AIs to show with `PROVIDERS` in `config.py` (default: whatever is installed).

### If the meter says "refreshing..." or "sign in needed"

- **"refreshing..."** is normal after sleep or a restart. It retries by itself.
- **"sign in needed"** appears when Claude Code reports you're signed out, or its usage can't be read for 45 minutes. Click the widget pill, or right-click the tray icon and choose **Sign in to Claude...**. It runs `claude auth login` and opens your browser; the app never sees your credentials.
- You get one Windows notification when a sign-in is needed, and a heads-up 3 days before your login ends.
- Status changes are logged (no tokens) in `~/.claude/ai-usage-events.log`.
- Sign-in options (SSO, email) are in `config.py` (`SIGN_IN_ARGS`).
- For Codex, sign in from the Codex app.

### Adding another AI

Add a module to `providers/` with `ID`, `NAME`, `available()` and `snapshot()`, list it in `providers/__init__.py`, and give it a colour and mascot in `themes.py`. `providers/codex.py` is a good example. The AI needs an official, local way to read its limits; please don't add ones that scrape websites or copy login tokens.

## Keyboard screens: read this first (RK N99)

- The screen is a separate USB device. It can only be updated **over the USB cable**; Bluetooth and the 2.4 GHz dongle can't carry screen data. On wireless, the screen keeps showing the last meter.
- Uploading replaces the screen's **custom GIF slot**. Back up your own GIF first; you can restore the factory animation with RK's official software.
- Uploads write to the screen's flash memory, so the app uploads at most every 30 minutes, and only when something visible changes. Switching AI is the exception: it uploads once, right after you switch (about 9 seconds with a loading screen; see `KEYBOARD_FRAMES` in `config.py`).
- **Use at your own risk.** The protocol was reverse-engineered for interoperability; see [docs/PROTOCOL.md](docs/PROTOCOL.md). Other RK models aren't tested.

## Files

| File | What it does |
|---|---|
| `app.py` | The app: tray, widget, keyboard sync, alerts |
| `widget.py` / `tray.py` / `meter.py` | Desktop widget, tray icon, and keyboard updater (each can also run alone) |
| `render.py` | Draws the round keyboard meter |
| `rk_screen.py` | RK N99 screen protocol: ID check, upload, show (new keyboards go in modules next to it) |
| `tools/detect.py` | Read-only: lists connected RK keyboards and whether they're supported |
| `providers/` | One module per AI: `claude.py`, `codex.py` |
| `themes.py` | Colours, mascots and wording per AI |
| `evolve.py` | The mascot animation when you switch AI |
| `codex_app.py` | Finds your installed Codex app and loads its mascot from there (nothing is copied or bundled) |
| `usage.py` / `statusline.py` | Local Claude Code logs and the status line source |
| `tests/` | `python -m unittest discover tests`; `preview.py` draws every screen into one picture; `readme_images.py` redraws the pictures above |
| `battery.py` | Keyboard battery over Bluetooth LE (read-only) |
| `tools/hidlog.js` | Optional WebHID logger for studying other RK keyboards |

## License and disclaimer

[MIT](LICENSE). Provided as is, without warranty; see [DISCLAIMER.md](DISCLAIMER.md).

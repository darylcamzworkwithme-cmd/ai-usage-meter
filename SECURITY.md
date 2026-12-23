# Security

## How your logins are handled

- The app never asks for, reads, stores, sends or logs passwords, API keys or tokens.
- **Claude:** it runs Claude Code's own `/usage` command. Claude Code uses its own login and talks to Anthropic itself.
- **OpenAI:** it asks the installed Codex app for your limits over a local pipe. Codex uses its own login and talks to OpenAI itself.
- The "Sign in to Claude" button runs `claude auth login`, which opens your browser. The sign-in happens between you, your browser and Anthropic.
- `~/.claude/ai-usage-claude.json` caches usage percentages and reset times. `~/.claude/ai-usage-events.log` records timestamps and status changes. Neither contains tokens.

## What the app touches on your PC

- Reads Claude Code logs in `~/.claude/projects` and Codex session files in `~/.codex/sessions` to count tokens (local only).
- Reads the mascot picture from your installed Codex app (never saved or shared).
- Talks to the RK keyboard over USB HID (screen) and Bluetooth LE (battery, read-only).
- Registers three global hotkeys.
- Has no telemetry and makes no network calls of its own.

## Reporting a vulnerability

Please open a private **Security Advisory** on this repository (Security → Report a vulnerability) instead of a public issue.

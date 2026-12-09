# Security

## How your Claude login is handled

- The app never asks for, stores, or logs passwords, API keys, or tokens.
- With `USE_USAGE_API = True` (off by default), it reads the access token Claude Code already saved in `~/.claude/.credentials.json` and sends it **only** to `https://api.anthropic.com/api/oauth/usage`, the same request Claude Code's `/usage` makes. It never writes the token anywhere and never sends it to any other host.
- To avoid rate limits, responses are cached in `~/.claude/rk-usage-api.json` (usage percentages and reset times only, no token).
- Turn it off at any time by setting `USE_USAGE_API = False`.
- To keep the 8-hour token fresh, the app runs Claude Code's own `claude auth status` shortly before it ends (no prompt, no usage). **Claude Code** renews the token; this app never refreshes, rotates or stores tokens itself.
- The "Sign in to Claude" button runs `claude auth login`, which opens your browser. The sign-in happens between you, your browser and Anthropic; this app never sees your password or the new token.
- `~/.claude/rk-usage-events.log` records timestamps and renewal results only, never tokens.

## What the app touches on your PC

- Reads Claude Code logs in `~/.claude/projects` to count tokens (local only).
- Talks to the RK keyboard over USB HID (screen) and Bluetooth LE (battery, read-only).
- Registers two global hotkeys.
- Has no telemetry and makes no other network calls.

## Reporting a vulnerability

Please open a private **Security Advisory** on this repository (Security → Report a vulnerability) instead of a public issue.

# Voice / `--ui` runbook

Operational notes for starting, verifying, and stopping the V-Model UI when
using real Hume/ElevenLabs voice. Written 2026-09-05 after diagnosing a dead
backend (stray process tree) that was silently breaking Hume while ElevenLabs
kept working. Not architecture — just the correct sequence of commands.

## HOW TO START

Windows (PowerShell):

```powershell
cd <repo>
$env:ELIANA_UI_HUME_CLM_PORT = "8765"
.venv\Scripts\python.exe executor.py --ui
```

macOS / Linux:

```bash
cd <repo>
ELIANA_UI_HUME_CLM_PORT=8765 .venv/bin/python executor.py --ui
```

`ELIANA_UI_HUME_CLM_PORT = "8765"` is required whenever the ngrok tunnel is
configured to forward to port 8765 (the "companion CLM" workflow — see
CLAUDE.md §10). Without it, nothing listens on 8765, ngrok gets nothing to
forward to, and Hume gets a 502 even though the UI itself (port 8770) looks
fine. Leave the window open — it prints live `[VOICE]` / `[CLM ...]` / `[UI]`
logs useful while testing.

ngrok itself is started separately and is not part of this app's lifecycle:

```powershell
ngrok http 8765
```

The Hume EVI dashboard's Custom-LM URL must match ngrok's current public URL
+ `/chat/completions`. A free-tier ngrok URL changes every restart — if it
changed, update the dashboard before testing Hume.

## Verify before testing voice in the browser

```powershell
curl http://127.0.0.1:8770/
curl http://127.0.0.1:8765/health
curl https://<your-ngrok-subdomain>.ngrok-free.dev/health
```

All three must return `200` before Hume voice can work end-to-end. If the
tunnel 502s, check 8765 first — a 502 with a healthy 8765 means a stale
dashboard URL; a 502 with a dead 8765 means the companion CLM never started.

## HOW TO KILL

### macOS / Linux

`Ctrl+C` in the terminal is enough — a `python -m venv` interpreter is a single
process. Confirm the ports are free before the next launch:

```bash
lsof -iTCP:8770 -sTCP:LISTEN; lsof -iTCP:8765 -sTCP:LISTEN
```

Both should print nothing. If something is still listening, `kill <pid>` from
the `lsof` output.

### Windows — IMPORTANT: kill the whole process tree, not one PID

`.venv` here was created with the third-party `virtualenv` package. On
Windows, `virtualenv`'s `Scripts\python.exe` is a small redirector **stub**,
not a real copy of the interpreter — every launch is actually TWO OS
processes:

```
.venv\Scripts\python.exe executor.py --ui       <- stub, 0 CPU, idle, just waits
  └─ Python312\python.exe executor.py --ui      <- the REAL server; this one
                                                     binds 8770/8765 and writes
                                                     eliana_memory/*.jsonl
```

This is normal `virtualenv`-on-Windows behavior, not a bug in this project —
confirmed by hash-comparing the two binaries and grepping the whole repo for
`subprocess`/`Popen`/`sys.executable`/`os.execv` (nothing in `executor.py` or
`eliana_ui.py` spawns anything).

The danger: `Stop-Process` does **not** cascade to child processes on
Windows. Killing only the stub (or only the child) can leave the other one
running — a detached, invisible server still holding the ports and still
writing to shared session/memory files. This is exactly what caused the
"Hume silently stopped responding" incident on 2026-09-04/05: two live
processes, neither actually serving.

Always stop with a tree kill:

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python' } |
  ForEach-Object { taskkill /PID $_.ProcessId /T /F }
```

Then confirm nothing is left:

```powershell
Get-Process | Where-Object { $_.ProcessName -match 'python' }
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
  Where-Object { $_.LocalPort -in 8770,8765 }
```

Both should come back empty. Plain Ctrl+C in the terminal window may also
work (it's supposed to propagate to the child) — but verify with the two
commands above rather than assuming it worked, especially before relying on
port 8770/8765 being free for the next launch.

## Known-good current state (2026-09-05)

- Hume EVI end-to-end: confirmed working.
- ElevenLabs end-to-end: confirmed working, fast.
- Hume / ElevenLabs / Off transitions: confirmed working.
- Self-echo filtering (both providers): confirmed working.
- `ui/app.js` `graceMs`: raised 1000ms -> 1500ms (endpointing was firing on
  incomplete phrases — "Can you.", "I want to talk about.", "Talk about.").
  Retested at 1500ms (Hume + ElevenLabs, natural pauses, short answers,
  barge-in) — confirmed good. Voice frozen here; only revisit adaptive
  end-of-turn timing if a regression shows up later.

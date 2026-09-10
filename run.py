#!/usr/bin/env python3
"""
run.py — one-command launcher for Eliana-JARVIS.

    ./run.sh   [mode] [flags]        macOS / Linux   (or: python3 run.py ...)
    run.cmd    [mode] [flags]        Windows         (or: py -3 run.py ...)

It does the boring setup so a fresh clone starts with one command, and says
what it is doing at every step:

  1. finds a Python 3.11+ and builds .venv if there isn't one
  2. installs requirements.txt (again only when the file changes)
  3. creates .env from .env.example on first run, then reports which
     providers have keys — names only, never values
  4. makes sure the ports it needs are free
  5. starts the mode you asked for and tells you when it is actually serving

Modes
  ui       the browser interface on http://127.0.0.1:8770     (default)
  cli      typed conversation in the terminal
  voice    CLI Hume voice (local CLM + EVI microphone client)
  clm      CLM endpoint only, for first-time Hume dashboard setup
  test     run every test_*.py / test_*.js and print a scoreboard
  loop     install a generated expression clip:  ./run.sh loop clip.mp4 [--state warm]
  doctor   check the machine and stop

Flags
  --debug       verbose launcher, Hume CLM payload logging, latency traces
  --open        open the browser once the UI is up
  --model X     conversational preset for executor.py (see eliana_prompts.py)
  --reinstall   force a fresh pip install
  --no-clm      ui mode: don't mount the companion CLM on :8765
  -- ...        anything after a bare -- goes straight to executor.py

Only the standard library is used in this file on purpose: it has to run
before the venv exists. The app itself always runs on the venv interpreter.
"""
import argparse
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import List, Optional

REPO = Path(__file__).resolve().parent
WIN = sys.platform == "win32"
VENV = REPO / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if WIN else "bin/python")
DEPS_STAMP = VENV / ".deps-stamp"      # sha256 of the requirements.txt last installed
TEST_LOGS = REPO / ".test-logs"
UI_PORT, CLM_PORT = 8770, 8765
MIN_PY = (3, 11)

DEBUG = False
_t0 = time.monotonic()


# ── how the launcher talks ─────────────────────────────────────────────────
# Plain ASCII prefixes so the Windows console never chokes; colour only on a
# real terminal. Every line starts with [eliana] so it stands apart from the
# app's own output once executor.py is running.
if WIN:
    os.system("")   # switches the console into VT mode so the colours below render
_COLOR = sys.stdout.isatty()


def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _COLOR else s


def say(msg: str) -> None:
    print(f"[eliana] {msg}", flush=True)


def step(msg: str) -> None:
    say(_c("36", "...  ") + msg)


def ok(msg: str) -> None:
    say(_c("32", "ok   ") + msg)


def warn(msg: str) -> None:
    say(_c("33", "warn ") + msg)


def fail(msg: str) -> None:
    say(_c("31", "FAIL ") + msg)


def dbg(msg: str) -> None:
    if DEBUG:
        say(_c("90", f"dbg  +{time.monotonic() - _t0:6.2f}s ") + msg)


def hr(title: str) -> None:
    print(_c("1", f"\n== {title} " + "=" * max(0, 60 - len(title))), flush=True)


# ── python + venv ──────────────────────────────────────────────────────────
def _version_of(argv: List[str]):
    """(major, minor) of the interpreter `argv` starts, or None if it won't run."""
    try:
        out = subprocess.run(argv + ["-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
                             capture_output=True, text=True, timeout=20)
        if out.returncode == 0:
            major, minor = out.stdout.split()
            return int(major), int(minor)
    except Exception:
        pass
    return None


def find_python() -> Optional[List[str]]:
    """An interpreter new enough to build the venv with. The one running this
    file is preferred; otherwise we look for a versioned python on PATH, and
    on Windows fall back to the `py` launcher."""
    if sys.version_info >= MIN_PY:
        return [sys.executable]
    for name in ("python3.13", "python3.12", "python3.11"):
        exe = shutil.which(name)
        if exe:
            ver = _version_of([exe])
            if ver and ver >= MIN_PY:
                return [exe]
    if WIN and shutil.which("py"):
        for v in ("3.13", "3.12", "3.11"):
            argv = ["py", f"-{v}"]
            ver = _version_of(argv)
            if ver and ver >= MIN_PY:
                return argv
    # last resort: whatever "python3"/"python" is, if it happens to be new enough
    for name in ("python3", "python"):
        exe = shutil.which(name)
        if exe:
            ver = _version_of([exe])
            if ver and ver >= MIN_PY:
                return [exe]
    return None


def ensure_venv() -> None:
    if VENV_PY.exists():
        ver = _version_of([str(VENV_PY)])
        if ver and ver >= MIN_PY:
            ok(f"venv ready  ({VENV_PY.relative_to(REPO)}, Python {ver[0]}.{ver[1]})")
            return
        warn(f"existing .venv is Python {ver} — too old, rebuilding it")
        shutil.rmtree(VENV)
    py = find_python()
    if py is None:
        fail(f"no Python {MIN_PY[0]}.{MIN_PY[1]}+ found on this machine. "
             "Install one from https://www.python.org/downloads/ and run this again.")
        sys.exit(1)
    step(f"creating .venv with {' '.join(py)}  (one-time)")
    subprocess.check_call(py + ["-m", "venv", str(VENV)])
    subprocess.call([str(VENV_PY), "-m", "pip", "install", "--upgrade", "pip", "-q"])
    ok("venv created")


def ensure_deps(force: bool) -> None:
    req = REPO / "requirements.txt"
    digest = hashlib.sha256(req.read_bytes()).hexdigest()
    if not force and DEPS_STAMP.exists() and DEPS_STAMP.read_text().strip() == digest:
        ok("dependencies up to date")
        return
    why = "forced" if force else ("first install" if not DEPS_STAMP.exists() else "requirements.txt changed")
    step(f"installing dependencies ({why}) — the first time takes a few minutes")
    cmd = [str(VENV_PY), "-m", "pip", "install", "-r", str(req)]
    if not DEBUG:
        cmd.append("-q")
    dbg("pip: " + " ".join(cmd))
    rc = subprocess.call(cmd)
    if rc:
        fail("pip install failed. Rerun with --debug to see pip's output.")
        sys.exit(rc)
    DEPS_STAMP.write_text(digest)
    ok("dependencies installed")


# ── .env + provider keys ───────────────────────────────────────────────────
def _read_env_file(path: Path) -> dict:
    """Minimal KEY=VALUE reader (comments, blank lines, quotes, and a
    `# trailing comment` after a space). We only need to know which keys are
    set; the app itself loads .env properly through python-dotenv."""
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #", 1)[0].strip().strip('"').strip("'")
        if v:
            out[k.strip()] = v
    return out


def ensure_env() -> dict:
    env_file, example = REPO / ".env", REPO / ".env.example"
    if not env_file.exists():
        if example.exists():
            shutil.copy(example, env_file)
            warn(".env did not exist — created it from .env.example. Add your API keys there.")
        else:
            warn("no .env and no .env.example — the app will only see keys from your shell environment")
    keys = {**_read_env_file(env_file), **{k: v for k, v in os.environ.items() if v}}

    have = lambda *names: all(keys.get(n) for n in names)   # noqa: E731
    chat = [label for key, label in (("XAI_API_KEY", "Grok"), ("OPENAI_API_KEY", "OpenAI"),
                                     ("ANTHROPIC_API_KEY", "Anthropic")) if have(key)]
    if chat:
        ok("chat providers with keys: " + ", ".join(chat))
    else:
        warn("no chat provider key found — the UI will load, but every reply will fail. "
             "Grok is the default; set XAI_API_KEY in .env")
    if not have("XAI_API_KEY") and chat and not any(k in keys for k in
                                                  ("ELIANA_DEFAULT_MODEL", "ELIANA_VOICE_MODEL")):
        warn("you have an OpenAI/Anthropic key but no XAI_API_KEY, and the default preset is Grok. "
             "Set ELIANA_DEFAULT_MODEL (e.g. terra or sonnet) in .env or pass --model")
    if not have("OPENAI_API_KEY"):
        say("     embeddings: no OPENAI_API_KEY, memory retrieval uses the lexical fallback")
    voices = []
    if have("HUME_API_KEY", "HUME_SECRET_KEY", "HUME_CONFIG_ID"):
        voices.append("Hume EVI")
    if have("ELEVEN_LABS_API_KEY", "ELEVEN_LABS_VOICE_ID_1_MIA"):
        voices.append("ElevenLabs")
    say("     voice providers configured: " + (", ".join(voices) if voices else "none (text only)"))
    if DEBUG:
        eliana_vars = sorted(k for k in keys if k.startswith("ELIANA_") or k.startswith("HUME_CLM"))
        dbg("ELIANA_* / HUME_CLM_* overrides in effect: " + (", ".join(eliana_vars) or "none"))
    return keys


# ── ports ──────────────────────────────────────────────────────────────────
def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_ports(ports: List[int]) -> None:
    busy = [p for p in ports if port_busy(p)]
    if not busy:
        ok("ports free: " + ", ".join(str(p) for p in ports))
        return
    hint = ("netstat -ano | findstr :{p}   then   taskkill /PID <pid> /T /F" if WIN
            else "lsof -iTCP:{p} -sTCP:LISTEN   then   kill <pid>")
    for p in busy:
        fail(f"port {p} is already in use — probably an Eliana server from earlier still running.")
        say("     find it with:  " + hint.format(p=p))
    sys.exit(1)


def wait_ports_free(ports: List[int], seconds: float = 6.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and any(port_busy(p) for p in ports):
        time.sleep(0.25)
    still = [p for p in ports if port_busy(p)]
    if still:
        warn("still listening after stop: " + ", ".join(map(str, still))
             + ("  (see VOICE_RUNBOOK.md — kill the process tree)" if WIN else ""))
    else:
        ok("ports released")


# ── running the app ────────────────────────────────────────────────────────
def _watch_ready(proc: subprocess.Popen, url: str, label: str, open_browser: bool) -> None:
    """Poll `url` until it answers, then announce. Runs on a thread so the
    child's own output streams through untouched."""
    started = time.monotonic()
    while proc.poll() is None and time.monotonic() - started < 90:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    ok(f"{label} is up after {time.monotonic() - started:.1f}s")
                    if open_browser:
                        webbrowser.open(url.rsplit("/api", 1)[0])
                    return
        except Exception:
            pass
        time.sleep(0.4)
    if proc.poll() is None:
        warn(f"{label} still not answering at {url} after 90s — check the log above")


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    step("stopping Eliana ...")
    if WIN:
        # kill the whole tree: a virtualenv-built python.exe is a stub whose
        # child holds the ports (VOICE_RUNBOOK.md). taskkill /T covers both.
        subprocess.call(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            proc.wait(timeout=8)      # it already got the Ctrl+C from the terminal
        except subprocess.TimeoutExpired:
            proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()


def launch(mode: str, passthrough: List[str], open_browser: bool, mount_clm: bool) -> int:
    exe_args = {"ui": ["--ui"], "cli": [], "voice": ["--voice"], "clm": ["--clm-server"]}[mode]
    env = os.environ.copy()
    env.setdefault("PYTHONUNBUFFERED", "1")
    if mode == "ui" and mount_clm:
        env.setdefault("ELIANA_UI_HUME_CLM_PORT", str(CLM_PORT))
    if DEBUG:
        env["ELIANA_TRACE"] = "1"
        env["HUME_CLM_DEBUG"] = "1"
    cmd = [str(VENV_PY), "executor.py", *exe_args, *passthrough]

    ports = {"ui": [UI_PORT] + ([CLM_PORT] if mount_clm else []), "voice": [CLM_PORT],
             "clm": [CLM_PORT], "cli": []}[mode]
    if ports:
        ensure_ports(ports)

    hr(f"starting Eliana ({mode})")
    say("command: " + " ".join(cmd))
    if mode == "ui":
        say(f"UI      http://127.0.0.1:{UI_PORT}")
        if mount_clm:
            say(f"CLM     http://127.0.0.1:{CLM_PORT}/chat/completions  (Hume needs a public tunnel to this)")
    if mode == "cli":
        say("type your message at the prompt, 'quit' to leave")
    say("Ctrl+C stops it cleanly\n")

    flags = subprocess.CREATE_NEW_PROCESS_GROUP if WIN else 0
    proc = subprocess.Popen(cmd, cwd=str(REPO), env=env, creationflags=flags)
    if mode == "ui":
        threading.Thread(target=_watch_ready, daemon=True,
                         args=(proc, f"http://127.0.0.1:{UI_PORT}/api/state", "UI", open_browser)).start()
    elif mode in ("voice", "clm"):
        threading.Thread(target=_watch_ready, daemon=True,
                         args=(proc, f"http://127.0.0.1:{CLM_PORT}/health", "CLM endpoint", False)).start()
    rc = 0
    try:
        rc = proc.wait()
        if rc not in (0, None):
            warn(f"Eliana exited with code {rc} — the error is above")
    except KeyboardInterrupt:
        print(flush=True)
        stop(proc)
        rc = 0
    if ports:
        wait_ports_free(ports)
    say("bye")
    return rc


# ── tests ──────────────────────────────────────────────────────────────────
def run_tests() -> int:
    ensure_ports([UI_PORT, CLM_PORT])   # the server tests bind these
    node = shutil.which("node")
    if not node:
        warn("node not found — the *.js tests will be skipped")
    TEST_LOGS.mkdir(exist_ok=True)
    files = sorted(REPO.glob("test_*.py")) + sorted(REPO.glob("test_*.js"))
    hr(f"running {len(files)} test scripts (logs in {TEST_LOGS.name}/)")
    env = os.environ.copy()
    env.setdefault("PYTHONUNBUFFERED", "1")
    results = []
    for f in files:
        if f.suffix == ".js" and not node:
            results.append((f.name, "skip", 0.0))
            continue
        cmd = [node if f.suffix == ".js" else str(VENV_PY), str(f)]
        log = TEST_LOGS / (f.stem + ".log")
        t = time.monotonic()
        with open(log, "w", encoding="utf-8") as fh:
            try:
                rc = subprocess.call(cmd, cwd=str(REPO), env=env, stdout=fh, stderr=subprocess.STDOUT, timeout=300)
            except subprocess.TimeoutExpired:
                rc = -1
        took = time.monotonic() - t
        text = log.read_text(encoding="utf-8", errors="replace")
        partial = "[SKIP]" in text or "skipped" in text.lower()
        status = "timeout" if rc == -1 else "FAIL" if rc else ("ok, parts skipped" if partial else "ok")
        results.append((f.name, status, took))
        colour = "32" if status.startswith("ok") else "31"
        say(_c(colour, f"{status:<18}") + f"{f.name:<40} {took:5.1f}s")
    failed = [n for n, s, _ in results if s in ("FAIL", "timeout")]
    hr("scoreboard")
    say(f"passed {len(results) - len(failed)} / {len(results)}"
        + (f"   FAILED: {', '.join(failed)}" if failed else ""))
    if any(s == "ok, parts skipped" for _, s, _ in results):
        say("'parts skipped' = a provider-backed or Windows-only section skipped itself; add keys to .env to run it")
    return 1 if failed else 0


# ── installing a generated expression loop ─────────────────────────────────
VIDEO_DIR = REPO / "ui" / "avatar" / "video"
LOOP_STATES = ["neutral", "warm", "amused", "curious", "proud", "sharp", "subdued", "unsettled"]


def _probe_duration(path: Path):
    """Clip length in seconds via ffprobe, or None when it isn't installed."""
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=20)
        return float(out.stdout.strip())
    except Exception:
        return None


def install_loop(src: Optional[str], state: str) -> int:
    """Put a generated clip where VideoPortraitRenderer expects it, re-encoding
    when ffmpeg is around and copying it as-is when it isn't."""
    hr("install an expression loop")
    if not src:
        fail("which file? usage:  ./run.sh loop path/to/clip.mp4 [--state warm]")
        say("     generate it image-to-video from ui/avatar/eliana_base.png — see")
        say("     ui/avatar/video/README.md for the prompt and settings")
        return 2
    source = Path(src).expanduser()
    if not source.exists():
        fail(f"no such file: {source}")
        return 2
    if state not in LOOP_STATES:
        warn(f"'{state}' is not one of the known states ({', '.join(LOOP_STATES)}) — "
             "installing it anyway, but nothing will select it")

    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    dur = _probe_duration(source)
    say(f"source   {source}  ({source.stat().st_size / 1e6:.1f} MB"
        + (f", {dur:.1f}s)" if dur else ")"))
    if dur and not (2.0 <= dur <= 8.0):
        warn(f"{dur:.1f}s is outside the 3-4s the loop is designed for — it will still "
             "play, but a long clip makes the seam more obvious")

    installed = []
    if shutil.which("ffmpeg"):
        step("re-encoding to 720p (webm for everything, mp4 for Safari)")
        jobs = [
            (VIDEO_DIR / f"{state}.webm",
             ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34", "-row-mt", "1"]),
            (VIDEO_DIR / f"{state}.mp4",
             ["-c:v", "libx264", "-crf", "24", "-pix_fmt", "yuv420p"]),
        ]
        for out, codec in jobs:
            cmd = (["ffmpeg", "-y", "-loglevel", "error", "-i", str(source),
                    "-vf", "scale=-2:720", "-an"] + codec + [str(out)])
            dbg(" ".join(cmd))
            if subprocess.call(cmd) == 0:
                installed.append(out)
                ok(f"{out.name}  ({out.stat().st_size / 1e6:.1f} MB)")
            else:
                fail(f"ffmpeg failed writing {out.name}")
    else:
        warn("ffmpeg not installed — copying the file as-is instead of re-encoding")
        say("     `brew install ffmpeg` to get a smaller file and an mp4 sibling for Safari")
        dest = VIDEO_DIR / (state + source.suffix.lower())
        shutil.copy(source, dest)
        installed.append(dest)
        ok(f"{dest.name}  ({dest.stat().st_size / 1e6:.1f} MB)")

    if not installed:
        fail("nothing was installed")
        return 1

    # point the manifest at whatever actually landed, preferring webm
    import json
    man_path = REPO / "ui" / "avatar" / "manifest.json"
    man = json.loads(man_path.read_text(encoding="utf-8"))
    chosen = next((f for f in installed if f.suffix == ".webm"), installed[0])
    man.setdefault("video_portrait", {}).setdefault("states", {})[state] = chosen.name
    man_path.write_text(json.dumps(man, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    ok(f"manifest: video_portrait.states.{state} -> {chosen.name}")

    have = sorted((man.get("video_portrait", {}).get("states") or {}).keys())
    say(f"     states with a loop: {', '.join(have)}")
    missing = [s for s in LOOP_STATES if s not in have]
    if missing:
        say(f"     still falling back to neutral: {', '.join(missing)}")

    hr("look at it")
    if man.get("kind") != "video-portrait":
        say("./run.sh --open      then add  ?renderer=video  to the URL")
        say("")
        say("Once it reads well, make it the default for good:")
        say('  set  "kind": "video-portrait"  at the top of ui/avatar/manifest.json')
    else:
        say("./run.sh --open      (video is already the default renderer)")
    return 0


# ── doctor ─────────────────────────────────────────────────────────────────
def doctor() -> int:
    hr("doctor")
    say(f"os          {sys.platform}  ({os.name})")
    say(f"repo        {REPO}")
    say(f"launcher py {sys.version.split()[0]}  ({sys.executable})")
    py = find_python()
    (ok if py else fail)("python 3.11+ available: " + (" ".join(py) if py else "NO"))
    if VENV_PY.exists():
        ver = _version_of([str(VENV_PY)])
        ok(f"venv        {VENV_PY}  Python {ver[0]}.{ver[1]}" if ver else f"venv        {VENV_PY} (broken — will rebuild)")
        req = REPO / "requirements.txt"
        fresh = DEPS_STAMP.exists() and DEPS_STAMP.read_text().strip() == hashlib.sha256(req.read_bytes()).hexdigest()
        (ok if fresh else warn)("dependencies " + ("match requirements.txt" if fresh else "not installed / out of date (run once to fix)"))
    else:
        warn("venv        missing (created on first run)")
    ensure_env()
    for p in (UI_PORT, CLM_PORT):
        (warn if port_busy(p) else ok)(f"port {p}   " + ("BUSY" if port_busy(p) else "free"))
    (ok if shutil.which("node") else warn)("node        " + (shutil.which("node") or "not found (only the JS tests need it)"))
    (ok if shutil.which("claude") else warn)("claude CLI  " + (shutil.which("claude") or "not found (Task mode can't execute without it)"))
    if sys.platform.startswith("linux"):
        import ctypes.util
        (ok if ctypes.util.find_library("portaudio") else warn)(
            "portaudio   " + ("found" if ctypes.util.find_library("portaudio") else "missing (CLI voice needs libportaudio2)"))
    return 0


# ── main ───────────────────────────────────────────────────────────────────
def main(argv: List[str]) -> int:
    global DEBUG
    if "--" in argv:
        cut = argv.index("--")
        argv, passthrough = argv[:cut], argv[cut + 1:]
    else:
        passthrough = []
    ap = argparse.ArgumentParser(prog="run", description="Eliana-JARVIS launcher",
                                 epilog="modes: ui (default) cli voice clm test doctor")
    ap.add_argument("mode", nargs="?", default="ui",
                    choices=["ui", "cli", "voice", "clm", "test", "doctor", "loop"])
    ap.add_argument("file", nargs="?", help="loop mode: the clip to install")
    ap.add_argument("--state", default="neutral", help="loop mode: which emotional state this clip is")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--open", action="store_true", help="open the browser once the UI is up")
    ap.add_argument("--model", help="conversational preset alias for executor.py")
    ap.add_argument("--reinstall", action="store_true")
    ap.add_argument("--no-clm", action="store_true", help="ui mode: don't mount the companion CLM on :8765")
    a = ap.parse_args(argv)
    DEBUG = a.debug
    if a.model:
        passthrough = ["--model", a.model, *passthrough]

    hr("Eliana-JARVIS launcher")
    say(f"{sys.platform} · launcher on Python {sys.version.split()[0]} · repo {REPO.name}")
    if DEBUG:
        dbg("debug on: verbose pip, ELIANA_TRACE=1, HUME_CLM_DEBUG=1")
    os.chdir(REPO)

    if a.mode == "doctor":
        return doctor()

    hr("environment")
    ensure_venv()
    ensure_deps(a.reinstall)
    ensure_env()

    if a.mode == "loop":
        return install_loop(a.file, a.state)
    if a.mode == "test":
        return run_tests()
    return launch(a.mode, passthrough, a.open, not a.no_clm)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print()
        sys.exit(130)

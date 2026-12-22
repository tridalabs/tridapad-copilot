#!/usr/bin/env python3
"""TridaPad for GitHub Copilot.

Connects GitHub Copilot CLI to your TridaPad, then runs the requests you send from
TridaPad's GitHub Copilot panel. Copy the command from the panel (Set up GitHub
Copilot); it looks like this:

    curl -fsSL https://raw.githubusercontent.com/tridalabs/tridapad-copilot/main/tridapad-copilot.py \\
      | python3 - --tridapad https://tridapad.example.com --mcp https://mcp.example.com/mcp

The first time, it asks for your TridaPad API key and checks it with TridaPad. It saves
the TridaPad connection in ~/.copilot/mcp-config.json (other servers there stay as they
are) and adds the TridaPad skills to ~/.copilot/skills. Then, and every time you run it
again, it waits for requests from the panel: keep the window open while you use the
panel, and press Ctrl+C to stop.

Each request runs in Copilot in the background, under your own Copilot plan. For these
requests Copilot may use the TridaPad tools only: no shell commands, no file changes,
no web access and none of Copilot's built-in MCP servers.

Needs Python 3.9 or later, and GitHub Copilot CLI, signed in (copilot login).
"""

import argparse
import getpass
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

# How often the runner checks in with TridaPad: the panel's green dot stays on while it does.
POLL_SECONDS = 3
# How long a check that the TridaPad MCP server answers is trusted.
TOOLS_OK_SECONDS = 60
# TridaPad gives up on a request after 15 minutes: stop Copilot a little before that.
RUN_LIMIT_SECONDS = 14 * 60
REPLY_LIMIT = 4000
HTTP_TIMEOUT_SECONDS = 10
KEY_ATTEMPTS = 3

# The MCP server's name in Copilot's MCP file. Copilot's permission rules name it too.
SERVER = "tridapad"
# Copilot keeps its settings here; COPILOT_HOME moves the whole folder.
COPILOT_DIR = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot")
# Where Copilot runs the requests: an empty folder, so no project's files or
# instructions come into them.
WORKSPACE = Path.home() / ".tridapad" / "copilot-runner"
# Copilot's own tools a request may never use. Deny rules win over every allow rule.
DENIED_TOOLS = ("shell", "write", "url", "memory")

# The TridaPad skills come from this repository. Each is installed as its own folder,
# named with this prefix, in Copilot's skills folder.
SKILLS_ARCHIVE = "https://codeload.github.com/tridalabs/tridapad-copilot/tar.gz/refs/heads/main"
ARCHIVE_LIMIT = 5 * 1024 * 1024
SKILL_PREFIX = "tridapad-"
# Marks a skill folder this script added, so running it again may replace the folder.
SKILL_MARKER = ".added-by-tridapad"

INSTALL_COMMAND = "curl -fsSL https://gh.io/copilot-install | bash"
RUN_AGAIN = "Run the command from TridaPad's GitHub Copilot panel again"
RUN_AGAIN_LOWER = "run the command from TridaPad's GitHub Copilot panel again"
_RUN_ID = re.compile(r"^[0-9a-f]{32}$")


class Problem(Exception):
    """Something the user has to fix before this can work. The message says what."""


def say(message):
    print(message, flush=True)


def log(message):
    """A line about a request, with the time, as the window may stay open for hours."""
    print(f"[{time.strftime('%H:%M')}] {message}", flush=True)


# --- Copilot --------------------------------------------------------------------------


def find_copilot():
    """The path of GitHub Copilot CLI."""
    path = shutil.which("copilot")
    if not path:
        fallback = Path.home() / ".local" / "bin" / "copilot"
        if not fallback.exists():
            raise Problem(f"GitHub Copilot CLI isn't installed. Install it with: {INSTALL_COMMAND}")
        path = str(fallback)
    # Windows runs .cmd, .bat and .ps1 files through a shell, which would read the
    # request's text as commands.
    if path.lower().endswith((".cmd", ".bat", ".ps1")):
        raise Problem("On Windows, run this and GitHub Copilot CLI inside WSL.")
    return path


def check_copilot(copilot):
    """Makes sure Copilot starts. It has no command that says whether you're signed in:
    a request run while you aren't fails with a message that says so."""
    try:
        result = subprocess.run(
            [copilot, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise Problem(f"Can't start GitHub Copilot CLI ({copilot}): {error}")
    if result.returncode != 0:
        raise Problem(f"GitHub Copilot CLI ({copilot}) didn't start. Update it with: copilot update")


# --- Copilot's MCP file ---------------------------------------------------------------


def read_config(mcp_file):
    """Copilot's MCP file as a dict: empty when the file doesn't exist yet."""
    try:
        config = json.loads(Path(mcp_file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise Problem(f"{mcp_file} isn't valid JSON, so it was left as it is. Fix it, or move it away, then {RUN_AGAIN_LOWER}.")
    except OSError as error:
        raise Problem(f"Can't read {mcp_file}: {error}")
    if not isinstance(config, dict):
        raise Problem(f"{mcp_file} isn't a Copilot MCP file, so it was left as it is.")
    return config


def saved_connection(mcp_file):
    """(MCP address, API key) of the TridaPad server in Copilot's MCP file; None for what's missing."""
    servers = read_config(mcp_file).get("mcpServers")
    server = servers.get(SERVER) if isinstance(servers, dict) else None
    if not isinstance(server, dict):
        return None, None
    url = server.get("url")
    url = url.strip() if isinstance(url, str) and url.strip() else None
    headers = server.get("headers")
    authorization = ""
    if isinstance(headers, dict):
        authorization = next((v for k, v in headers.items() if str(k).lower() == "authorization"), "")
    key = None
    if isinstance(authorization, str) and authorization.lower().startswith("key "):
        key = authorization[4:].strip()
    if not key or "<" in key or ">" in key:
        key = None
    return url, key


def tridapad_settings(mcp_file):
    """(MCP address, API key) from Copilot's MCP file, or Problem when either is missing."""
    url, key = saved_connection(mcp_file)
    if not url or not key:
        raise Problem(f'The "{SERVER}" server in {mcp_file} is missing or incomplete. {RUN_AGAIN}.')
    return url, key


def save_connection(mcp_file, mcp_url, key):
    """Writes the TridaPad server into Copilot's MCP file, keeping everything else in it."""
    mcp_file = Path(mcp_file)
    config = read_config(mcp_file)
    servers = config.get("mcpServers")
    if not isinstance(servers, dict):
        servers = config["mcpServers"] = {}
    # Copilot needs the transport and the tools it may load: all of them.
    servers[SERVER] = {"type": "http", "url": mcp_url, "headers": {"Authorization": f"Key {key}"}, "tools": ["*"]}
    # Write through a link to where the file really is, as one replace, readable by the
    # user only: it holds their API key.
    target = mcp_file.resolve() if mcp_file.is_symlink() else mcp_file
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(target.parent), prefix=".mcp-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(config, out, indent=2)
            out.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, str(target))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


# --- TridaPad -------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect is an answer to report, not a page to fetch: a sign-in page would
    # otherwise look like a success.
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def call(method, url, key, body=None, extra_headers=None):
    """Sends one request; returns (status, headers, text). Raises OSError when it can't connect."""
    headers = {"Authorization": f"Key {key}", "Content-Type": "application/json", "Accept": "application/json"}
    headers.update(extra_headers or {})
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with _opener.open(req, timeout=HTTP_TIMEOUT_SECONDS) as response:
            return response.status, response.headers, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read().decode("utf-8", "replace")


def check_key(tridapad_url, key):
    """"ok", "rejected" or "off" (Copilot turned off in this TridaPad). OSError when unreachable."""
    status, _, text = call("GET", f"{tridapad_url}/api/copilot/helper", key)
    if status == 200:
        return "ok"
    if status == 404 and "turned off" in text:
        return "off"
    return "rejected"


def ask_key(prompt):
    try:
        return getpass.getpass(prompt)
    except EOFError:
        raise Problem("Can't ask for your API key here. Run the command in a terminal window.")


def clean_key(text):
    key = (text or "").strip()
    if key.lower().startswith("key "):
        key = key[4:].strip()
    return key


def connect(tridapad_url, mcp_url, mcp_file, ask=ask_key, report=say):
    """Makes sure Copilot's MCP file holds TridaPad with a key TridaPad accepts; returns the key."""
    off = (
        "GitHub Copilot is turned off in this TridaPad. Ask your TridaPad admin to turn it on in"
        " Settings > GitHub Copilot."
    )
    saved_url, key = saved_connection(mcp_file)
    if key:
        result = check_key(tridapad_url, key)
        if result == "off":
            raise Problem(off)
        if result == "ok":
            if saved_url != mcp_url:
                save_connection(mcp_file, mcp_url, key)
            report("✓ Using your saved API key")
            return key
        report("TridaPad didn't accept the API key saved in Copilot's settings. It may have been regenerated.")
    else:
        # Fails here, before asking for a key, when TridaPad can't be reached.
        call("GET", f"{tridapad_url}/api/copilot/helper", "")
    for _ in range(KEY_ATTEMPTS):
        key = clean_key(ask("Paste your TridaPad API key: "))
        if not key:
            report("No key entered.")
            continue
        result = check_key(tridapad_url, key)
        if result == "off":
            raise Problem(off)
        if result == "ok":
            save_connection(mcp_file, mcp_url, key)
            report("✓ API key accepted")
            return key
        report("TridaPad didn't accept that key. Copy it again from your TridaPad profile page.")
    raise Problem(f"No API key was accepted. {RUN_AGAIN} when you have your key.")


def mcp_status(mcp_url, key):
    """The MCP server's answer to an MCP handshake with the user's key (200 when it works)."""
    status, headers, _ = call(
        "POST",
        mcp_url,
        key,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "tridapad-copilot", "version": "1"},
            },
        },
        {"Accept": "application/json, text/event-stream"},
    )
    session = headers.get("mcp-session-id") if headers else None
    if session:
        # Ends the session at once: the check runs every minute.
        try:
            call("DELETE", mcp_url, key, extra_headers={"mcp-session-id": session})
        except OSError:
            pass
    return status


# --- Skills ---------------------------------------------------------------------------


def local_skills():
    """The skills folder next to this script, when it runs from a copy of the repository."""
    here = Path(__file__)
    if here.name == "tridapad-copilot.py" and here.is_file():
        skills = here.resolve().parent / "skills"
        if skills.is_dir():
            return skills
    return None


def download_skills(into, url=SKILLS_ARCHIVE):
    """Unpacks the repository's skills folder into `into`; returns `into`."""
    req = urllib.request.Request(url, headers={"User-Agent": "tridapad-copilot"})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = response.read(ARCHIVE_LIMIT + 1)
    if len(data) > ARCHIVE_LIMIT:
        raise Problem("the download was larger than expected")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive.getmembers():
            # <repository>-<branch>/skills/<skill>/<file>: regular files only, and only
            # inside the skills folder.
            parts = PurePosixPath(member.name).parts
            if not member.isfile() or len(parts) < 4 or parts[1] != "skills":
                continue
            inside = parts[2:]
            if any(part in ("", ".", "..") or "/" in part or "\\" in part for part in inside):
                continue
            target = Path(into).joinpath(*inside)
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is not None:
                with source:
                    target.write_bytes(source.read())
    return Path(into)


def renamed(text, name):
    """The skill's text with the name in its front matter set to `name`."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            break
        if lines[index].startswith("name:"):
            lines[index] = f"name: {name}"
            break
    return "\n".join(lines)


def install_skills(source, skills_dir):
    """Copies each skill in `source` to `skills_dir`; returns (added, left alone)."""
    skills_dir = Path(skills_dir)
    skills_dir.mkdir(parents=True, exist_ok=True)
    added, left = [], []
    names = set()
    for folder in sorted(p for p in Path(source).iterdir() if (p / "SKILL.md").is_file()):
        name = SKILL_PREFIX + folder.name
        names.add(name)
        target = skills_dir / name
        if target.exists() and not (target / SKILL_MARKER).exists():
            # Not ours: someone made a skill with this name.
            left.append(target)
            continue
        staging = skills_dir / f".{name}.new"
        shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(str(folder), str(staging))
        skill = staging / "SKILL.md"
        skill.write_text(renamed(skill.read_text(encoding="utf-8"), name), encoding="utf-8")
        (staging / SKILL_MARKER).write_text(
            "Added by TridaPad for GitHub Copilot. Running it again replaces this folder.\n", encoding="utf-8"
        )
        shutil.rmtree(target, ignore_errors=True)
        staging.rename(target)
        added.append(name)
    # Skills TridaPad no longer has.
    for old in skills_dir.glob(SKILL_PREFIX + "*"):
        if old.name not in names and (old / SKILL_MARKER).exists():
            shutil.rmtree(old, ignore_errors=True)
    return added, left


def add_skills(skills_dir, skills_from=None, report=say):
    """Adds the TridaPad skills to Copilot. Copilot still works without them, so a failure only warns."""
    skills_dir = Path(skills_dir)
    had_them = any((folder / SKILL_MARKER).exists() for folder in skills_dir.glob(SKILL_PREFIX + "*"))
    with tempfile.TemporaryDirectory() as temporary:
        try:
            source = Path(skills_from) if skills_from else local_skills() or download_skills(temporary)
            added, left = install_skills(source, skills_dir)
        except (OSError, Problem, tarfile.TarError, shutil.Error) as error:
            report(f"Couldn't add the TridaPad skills ({error}). Copilot still works without them.")
            return
    if added and not had_them:
        report("✓ TridaPad skills added to GitHub Copilot")
    for folder in left:
        report(f"Left {folder} as it is: TridaPad didn't add it.")


# --- Running requests -----------------------------------------------------------------


def prepare_workspace(workspace=WORKSPACE):
    Path(workspace).mkdir(parents=True, exist_ok=True)


def copilot_command(copilot, prompt, skills_dir):
    """The `copilot` command that runs one request with the TridaPad tools only."""
    return [
        copilot,
        # One word with its option, so a request that starts with a dash is still the prompt.
        f"--prompt={prompt}",
        # Only the answer on standard output: no usage summary.
        "--silent",
        "--no-color",
        # No one is at the keyboard to answer a question form.
        "--no-ask-user",
        # The TridaPad tools run without asking. Anything else that would ask is refused,
        # as a run with no one at the keyboard can't ask.
        f"--allow-tool={SERVER}",
        *(f"--deny-tool={tool}" for tool in DENIED_TOOLS),
        # Not GitHub's own MCP server: a request acts in TridaPad only.
        "--disable-builtin-mcps",
        "--disallow-temp-dir",
        # The skills' reference files may be read.
        f"--add-dir={skills_dir}",
    ]


def outcome(returncode, stdout, stderr):
    """("done", Copilot's answer) or ("failed", why), from a finished `copilot --prompt` run."""
    reply = (stdout or "").strip()
    if returncode == 0 and reply:
        return "done", reply[:REPLY_LIMIT]
    text = f"{stderr} {stdout}".lower()
    if any(word in text for word in ("rate limit", "quota", "premium request", "usage limit", "exceeded your")):
        return "failed", "Your Copilot plan's usage limit was reached. Wait for it to reset, or check your plan."
    if any(word in text for word in ("copilot login", "/login", "not logged in", "not signed in", "authenticat")):
        return "failed", "GitHub Copilot isn't signed in on your computer. Run: copilot login"
    if "policy" in text or "disabled by your" in text or "not enabled" in text:
        return (
            "failed",
            "Your GitHub admin hasn't allowed Copilot CLI or MCP servers. Ask them to turn on those Copilot policies.",
        )
    return "failed", "GitHub Copilot could not finish. See the TridaPad for GitHub Copilot window."


def run_prompt(copilot, prompt, keep_alive, skills_dir, workspace=WORKSPACE, limit_seconds=RUN_LIMIT_SECONDS):
    """Runs the prompt in Copilot, checking in with TridaPad meanwhile."""
    command = copilot_command(copilot, prompt, skills_dir)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(command, cwd=str(workspace), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        started = time.monotonic()
        try:
            while True:
                try:
                    process.wait(timeout=POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() - started > limit_seconds:
                    stop(process)
                    return "failed", "GitHub Copilot took too long."
                keep_alive()
        except BaseException:
            stop(process)
            raise
        out.seek(0)
        err.seek(0)
        return outcome(
            process.returncode, out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
        )


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


class Runner:
    def __init__(self, tridapad_url, copilot, mcp_file, skills_dir, workspace=WORKSPACE):
        self.base = tridapad_url.rstrip("/")
        self.copilot = copilot
        self.mcp_file = Path(mcp_file)
        self.skills_dir = Path(skills_dir)
        self.workspace = workspace
        self.mcp_url, self.key = tridapad_settings(self.mcp_file)
        self.settings_read_at = self._mcp_file_changed_at()
        self.tools_ok_until = 0.0
        self.last_said = None

    def say(self, message):
        """Prints a state the user should see, once until it changes."""
        if message != self.last_said:
            say(message)
            self.last_said = message

    def _mcp_file_changed_at(self):
        try:
            return self.mcp_file.stat().st_mtime
        except OSError:
            return None

    def reload_settings(self):
        """Picks up a new API key or MCP address saved in Copilot's MCP file."""
        changed_at = self._mcp_file_changed_at()
        if changed_at == self.settings_read_at:
            return
        self.settings_read_at = changed_at
        self.mcp_url, self.key = tridapad_settings(self.mcp_file)
        self.tools_ok_until = 0.0

    def tools_problem(self):
        """Why Copilot couldn't use the TridaPad tools now, or None."""
        now = time.monotonic()
        if now < self.tools_ok_until:
            return None
        try:
            status = mcp_status(self.mcp_url, self.key)
        except OSError:
            return f"Can't reach the TridaPad MCP server at {self.mcp_url}. Requests wait until it's back."
        if status in (401, 403):
            return f"The TridaPad MCP server didn't accept your API key. Press Ctrl+C, then {RUN_AGAIN_LOWER}."
        if status != 200:
            return f"The TridaPad MCP server answered {status}. Requests wait until it works."
        self.tools_ok_until = now + TOOLS_OK_SECONDS
        return None

    def post(self, path, body):
        return call("POST", f"{self.base}{path}", self.key, body)

    def check_in(self, take):
        """Checks in with TridaPad; returns the request it hands over, or None."""
        status, _, text = self.post(
            "/api/copilot/helper/poll", {"surface": "terminal", **({} if take else {"take": False})}
        )
        if status == 404 and "turned off" in text:
            self.say("GitHub Copilot is turned off in this TridaPad. Ask your TridaPad admin to turn it on.")
            return None
        # A key TridaPad doesn't know makes it treat the call as a browser's, which it
        # refuses with 400 "The CSRF token is missing", or as nobody's (404).
        if status in (401, 403, 404) or (status == 400 and "CSRF" in text):
            self.say(f"TridaPad didn't accept your API key. Press Ctrl+C, then {RUN_AGAIN_LOWER}.")
            return None
        if status != 200:
            self.say(f"TridaPad answered {status}. Trying again…")
            return None
        try:
            run = json.loads(text).get("run")
        except (ValueError, AttributeError):
            return None
        if not take:
            return None
        self.say("✓ Connected. Send requests from TridaPad's GitHub Copilot panel, and keep this window open.")
        return run if isinstance(run, dict) and _RUN_ID.match(str(run.get("id", ""))) else None

    def report(self, run, status, message):
        body = {"status": status, "lease": run.get("lease"), ("reply" if status == "done" else "error"): message}
        try:
            self.post(f"/api/copilot/runs/{run['id']}", body)
        except OSError:
            self.say("Couldn't tell TridaPad the request finished. The panel shows it as failed after a while.")

    def handle(self, run):
        prompt = run.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            self.report(run, "failed", "The request was empty.")
            return
        log(f"Running: {prompt.strip().splitlines()[0][:80]}")

        def keep_alive():
            # Renews the request's lease, so TridaPad doesn't hand it to another runner.
            try:
                self.post(
                    "/api/copilot/helper/poll",
                    {"surface": "terminal", "take": False, "run_id": run["id"], "lease": run.get("lease")},
                )
            except OSError:
                pass

        try:
            status, message = run_prompt(self.copilot, prompt, keep_alive, self.skills_dir, self.workspace)
        except KeyboardInterrupt:
            self.report(run, "failed", "Stopped in TridaPad for GitHub Copilot.")
            raise
        except OSError as error:
            status, message = "failed", f"Couldn't start GitHub Copilot CLI: {error}"
        self.report(run, status, message)
        log("Done" if status == "done" else f"Failed: {message}")

    def step(self):
        """One check-in, and the request it hands over, if any."""
        try:
            self.reload_settings()
        except Problem as problem:
            self.say(str(problem))
            return
        problem = self.tools_problem()
        try:
            run = self.check_in(take=problem is None)
        except OSError:
            self.say(f"Can't reach TridaPad at {self.base}. Trying again…")
            return
        if problem:
            self.say(problem)
            return
        if run:
            self.handle(run)

    def loop(self):
        while True:
            self.step()
            time.sleep(POLL_SECONDS)


# --- Start ----------------------------------------------------------------------------


def web_address(text, what):
    url = (text or "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise Problem(f"{what} must be a web address starting with https:// or http://. {RUN_AGAIN}.")
    return url


def main(argv=None, ask=ask_key):
    parser = argparse.ArgumentParser(
        prog="tridapad-copilot",
        description="Connect GitHub Copilot CLI to TridaPad and run the requests you send from its panel.",
    )
    parser.add_argument("--tridapad", required=True, help="your TridaPad's address, as the GitHub Copilot panel shows it")
    parser.add_argument("--mcp", required=True, help="the TridaPad MCP server's address, ending in /mcp")
    # For testing: where Copilot's settings and the runner's workspace are, and a local
    # skills folder instead of downloading one.
    parser.add_argument("--copilot-dir", default=str(COPILOT_DIR), help=argparse.SUPPRESS)
    parser.add_argument("--workspace", default=str(WORKSPACE), help=argparse.SUPPRESS)
    parser.add_argument("--skills-from", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    copilot_dir = Path(args.copilot_dir)
    mcp_file = copilot_dir / "mcp-config.json"
    skills_dir = copilot_dir / "skills"
    print("TridaPad for GitHub Copilot (press Ctrl+C to stop)", flush=True)
    try:
        tridapad_url = web_address(args.tridapad, "The TridaPad address")
        mcp_url = web_address(args.mcp, "The MCP server address")
        copilot = find_copilot()
        check_copilot(copilot)
        try:
            connect(tridapad_url, mcp_url, mcp_file, ask=ask)
        except OSError as error:
            raise Problem(
                f"Can't reach TridaPad at {tridapad_url} ({error}). Check the address, and that you're on the right network or VPN."
            )
        add_skills(skills_dir, args.skills_from)
        prepare_workspace(args.workspace)
        runner = Runner(tridapad_url, copilot, mcp_file, skills_dir, args.workspace)
    except Problem as problem:
        print(f"TridaPad for GitHub Copilot: {problem}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
        return 130
    try:
        runner.loop()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

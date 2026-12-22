"""TridaPad for GitHub Copilot (tridapad-copilot.py), run against a fake `copilot`
program and a fake TridaPad: no Copilot account and no network.

Run: python3 -m unittest discover -s tests -p "test_*.py"
"""

import importlib.util
import io
import json
import os
import stat
import sys
import tarfile
import tempfile
import textwrap
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import TestCase, mock

SCRIPT = Path(__file__).resolve().parent.parent / "tridapad-copilot.py"
_spec = importlib.util.spec_from_file_location("tridapad_copilot", SCRIPT)
copilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(copilot)

RUN_ID = "a" * 32
KEY = "k3y"
MCP_URL = "http://mcp.test/mcp"
TRIDAPAD = "https://tridapad.test/org"
OFF = json.dumps({"message": "GitHub Copilot is turned off for this organization."})
NOBODY = json.dumps({"message": "Couldn't find resource. Please login and try again."})


def write_mcp_file(path, servers, **extra):
    Path(path).write_text(json.dumps({"mcpServers": servers, **extra}), encoding="utf-8")


def tridapad_server(key=KEY, url=MCP_URL):
    return {"tridapad": {"type": "http", "url": url, "headers": {"Authorization": f"Key {key}"}, "tools": ["*"]}}


class TemporaryHome(TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.home = Path(self.dir.name)
        self.mcp_file = self.home / "mcp-config.json"
        self.workspace = self.home / "workspace"
        self.messages = []


# --- Copilot's MCP file ---------------------------------------------------------------


class TestSavedConnection(TemporaryHome):
    def test_reads_the_mcp_address_and_key(self):
        write_mcp_file(self.mcp_file, {"other": {"url": "x"}, **tridapad_server()})
        self.assertEqual((MCP_URL, KEY), copilot.saved_connection(self.mcp_file))
        self.assertEqual((MCP_URL, KEY), copilot.tridapad_settings(self.mcp_file))

    def test_the_header_name_in_any_case(self):
        write_mcp_file(self.mcp_file, {"tridapad": {"url": MCP_URL, "headers": {"authorization": "key k3y"}}})
        self.assertEqual((MCP_URL, KEY), copilot.saved_connection(self.mcp_file))

    def test_what_is_missing_is_none(self):
        cases = [
            (None, (None, None)),
            ({"other": {"url": "x"}}, (None, None)),
            ({"tridapad": {"headers": {"Authorization": "Key k"}}}, (None, "k")),
            ({"tridapad": {"url": MCP_URL}}, (MCP_URL, None)),
            (tridapad_server(key="<YOUR_API_KEY>"), (MCP_URL, None)),
        ]
        for servers, expected in cases:
            if servers is None:
                self.mcp_file.unlink(missing_ok=True)
            else:
                write_mcp_file(self.mcp_file, servers)
            self.assertEqual(expected, copilot.saved_connection(self.mcp_file), servers)
            if expected != (MCP_URL, KEY):
                with self.assertRaises(copilot.Problem):
                    copilot.tridapad_settings(self.mcp_file)

    def test_a_file_that_is_not_json_is_left_alone(self):
        self.mcp_file.write_text("{ broken", encoding="utf-8")
        with self.assertRaises(copilot.Problem) as raised:
            copilot.save_connection(self.mcp_file, MCP_URL, KEY)
        self.assertIn("isn't valid JSON", str(raised.exception))
        self.assertEqual("{ broken", self.mcp_file.read_text(encoding="utf-8"))

    def test_a_file_that_is_not_an_object_is_left_alone(self):
        self.mcp_file.write_text("[]", encoding="utf-8")
        with self.assertRaises(copilot.Problem):
            copilot.save_connection(self.mcp_file, MCP_URL, KEY)
        self.assertEqual("[]", self.mcp_file.read_text(encoding="utf-8"))


class TestSaveConnection(TemporaryHome):
    def test_creates_the_file_and_its_folder(self):
        mcp_file = self.home / "new" / ".copilot" / "mcp-config.json"
        copilot.save_connection(mcp_file, MCP_URL, KEY)
        self.assertEqual({"mcpServers": tridapad_server()}, json.loads(mcp_file.read_text(encoding="utf-8")))

    def test_keeps_the_other_servers_and_settings(self):
        write_mcp_file(self.mcp_file, {"github": {"command": "gh-mcp"}, **tridapad_server(key="old")}, other=1)
        copilot.save_connection(self.mcp_file, "https://mcp.new/mcp", "n3w")
        saved = json.loads(self.mcp_file.read_text(encoding="utf-8"))
        self.assertEqual(
            {
                "mcpServers": {"github": {"command": "gh-mcp"}, **tridapad_server(key="n3w", url="https://mcp.new/mcp")},
                "other": 1,
            },
            saved,
        )

    def test_only_the_user_can_read_it(self):
        copilot.save_connection(self.mcp_file, MCP_URL, KEY)
        self.assertEqual(0o600, stat.S_IMODE(self.mcp_file.stat().st_mode))

    def test_writes_through_a_link_to_the_real_file(self):
        real = self.home / "dotfiles" / "mcp.json"
        real.parent.mkdir()
        write_mcp_file(real, {"github": {"command": "gh-mcp"}})
        self.mcp_file.symlink_to(real)
        copilot.save_connection(self.mcp_file, MCP_URL, KEY)
        self.assertTrue(self.mcp_file.is_symlink())
        self.assertIn("tridapad", json.loads(real.read_text(encoding="utf-8"))["mcpServers"])

    def test_leaves_no_temporary_file(self):
        copilot.save_connection(self.mcp_file, MCP_URL, KEY)
        self.assertEqual(["mcp-config.json"], sorted(p.name for p in self.home.iterdir()))


# --- TridaPad -------------------------------------------------------------------------


class TestCheckKey(TestCase):
    def test_answers(self):
        for answer, expected in (
            ((200, {}, '{"connected": false}'), "ok"),
            ((404, {}, OFF), "off"),
            ((404, {}, NOBODY), "rejected"),
            ((401, {}, ""), "rejected"),
            ((302, {}, ""), "rejected"),
        ):
            with mock.patch.object(copilot, "call", return_value=answer) as call:
                self.assertEqual(expected, copilot.check_key(TRIDAPAD, KEY), answer)
            self.assertEqual(("GET", f"{TRIDAPAD}/api/copilot/helper", KEY), call.call_args[0])

    def test_a_redirect_is_not_followed(self):
        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "/login")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Redirect)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        status, _, _ = copilot.call("GET", f"http://127.0.0.1:{server.server_port}/api/copilot/helper", KEY)
        self.assertEqual(302, status)


class TestConnect(TemporaryHome):
    def connect(self, answers, typed=()):
        """Runs connect() with TridaPad answering check_key from `answers` (key -> result)."""
        asked = list(typed)
        prompts = []

        def ask(prompt):
            prompts.append(prompt)
            if not asked:
                raise AssertionError("asked for a key once too often")
            return asked.pop(0)

        def call(method, url, key, *args, **kwargs):
            # The check that TridaPad answers, before asking for a key
            self.reached.append((method, url, key, len(prompts)))
            return 404, {}, NOBODY

        self.reached = []
        with mock.patch.object(
            copilot, "check_key", side_effect=lambda url, key: answers.get(key, "rejected")
        ), mock.patch.object(copilot, "call", call):
            key = copilot.connect(TRIDAPAD, MCP_URL, self.mcp_file, ask=ask, report=self.messages.append)
        return key, prompts

    def test_asks_for_the_key_the_first_time_and_saves_it(self):
        key, prompts = self.connect({KEY: "ok"}, typed=[f"  {KEY}\n"])
        self.assertEqual(KEY, key)
        self.assertEqual(1, len(prompts))
        self.assertEqual("Paste your TridaPad API key: ", prompts[0])
        self.assertEqual((MCP_URL, KEY), copilot.saved_connection(self.mcp_file))
        self.assertEqual("✓ API key accepted", self.messages[-1])
        # TridaPad was reached before the key was asked for
        self.assertEqual([("GET", f"{TRIDAPAD}/api/copilot/helper", "", 0)], self.reached)

    def test_a_pasted_authorization_value_works_too(self):
        self.connect({KEY: "ok"}, typed=[f"Key {KEY}"])
        self.assertEqual((MCP_URL, KEY), copilot.saved_connection(self.mcp_file))

    def test_uses_a_saved_key_tridapad_accepts_without_asking(self):
        write_mcp_file(self.mcp_file, tridapad_server())
        before = self.mcp_file.read_text(encoding="utf-8")
        key, prompts = self.connect({KEY: "ok"})
        self.assertEqual((KEY, []), (key, prompts))
        self.assertEqual(["✓ Using your saved API key"], self.messages)
        self.assertEqual([], self.reached)
        self.assertEqual(before, self.mcp_file.read_text(encoding="utf-8"))

    def test_a_new_mcp_address_is_saved_with_the_same_key(self):
        write_mcp_file(self.mcp_file, tridapad_server(url="http://localhost:8090/mcp"))
        _, prompts = self.connect({KEY: "ok"})
        self.assertEqual([], prompts)
        self.assertEqual((MCP_URL, KEY), copilot.saved_connection(self.mcp_file))

    def test_asks_again_when_the_saved_key_was_regenerated(self):
        write_mcp_file(self.mcp_file, tridapad_server(key="old"))
        key, prompts = self.connect({"n3w": "ok"}, typed=["n3w"])
        self.assertEqual(("n3w", 1), (key, len(prompts)))
        self.assertIn("may have been regenerated", self.messages[0])
        self.assertEqual((MCP_URL, "n3w"), copilot.saved_connection(self.mcp_file))

    def test_a_wrong_or_empty_key_is_asked_again(self):
        key, prompts = self.connect({KEY: "ok"}, typed=["", "wrong", KEY])
        self.assertEqual((KEY, 3), (key, len(prompts)))
        self.assertEqual(
            ["No key entered.", "TridaPad didn't accept that key. Copy it again from your TridaPad profile page."],
            self.messages[:2],
        )

    def test_gives_up_after_three_wrong_keys_and_saves_nothing(self):
        with self.assertRaises(copilot.Problem):
            self.connect({}, typed=["a", "b", "c"])
        self.assertFalse(self.mcp_file.exists())

    def test_copilot_turned_off(self):
        with self.assertRaises(copilot.Problem) as raised:
            self.connect({KEY: "off"}, typed=[KEY])
        self.assertIn("turned off", str(raised.exception))
        self.assertFalse(self.mcp_file.exists())

    def test_no_terminal_to_ask_in(self):
        with mock.patch.object(copilot.getpass, "getpass", side_effect=EOFError):
            with self.assertRaises(copilot.Problem) as raised:
                copilot.ask_key("key: ")
        self.assertIn("terminal", str(raised.exception))


# --- Skills ---------------------------------------------------------------------------


def make_skill(folder, name, body="Do the thing."):
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: A skill.\n---\n\n{body}\n", encoding="utf-8")


class TestSkills(TemporaryHome):
    def setUp(self):
        super().setUp()
        self.source = self.home / "source"
        make_skill(self.source / "build-dashboard", "build-dashboard")
        (self.source / "build-dashboard" / "chart-reference.md").write_text("charts", encoding="utf-8")
        make_skill(self.source / "set-up-alert", "set-up-alert")
        (self.source / "not-a-skill").mkdir()
        self.skills = self.home / "skills"

    def test_renames_only_the_front_matter_name(self):
        text = "---\nname: build-dashboard\ndescription: x\n---\nname: keep me\n"
        self.assertEqual(
            "---\nname: tridapad-build-dashboard\ndescription: x\n---\nname: keep me\n",
            copilot.renamed(text, "tridapad-build-dashboard"),
        )
        self.assertEqual("no front matter\nname: x", copilot.renamed("no front matter\nname: x", "y"))

    def test_adds_each_skill_under_a_tridapad_name(self):
        added, left = copilot.install_skills(self.source, self.skills)
        self.assertEqual((["tridapad-build-dashboard", "tridapad-set-up-alert"], []), (added, left))
        skill = (self.skills / "tridapad-build-dashboard" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: tridapad-build-dashboard\n", skill)
        self.assertEqual("charts", (self.skills / "tridapad-build-dashboard" / "chart-reference.md").read_text())
        self.assertTrue((self.skills / "tridapad-build-dashboard" / copilot.SKILL_MARKER).exists())

    def test_running_again_updates_them_and_removes_old_ones(self):
        copilot.install_skills(self.source, self.skills)
        make_skill(self.skills / "tridapad-old-skill", "tridapad-old-skill")
        (self.skills / "tridapad-old-skill" / copilot.SKILL_MARKER).write_text("", encoding="utf-8")
        (self.source / "build-dashboard" / "SKILL.md").write_text("---\nname: build-dashboard\n---\nNew text\n")
        copilot.install_skills(self.source, self.skills)
        self.assertIn("New text", (self.skills / "tridapad-build-dashboard" / "SKILL.md").read_text())
        self.assertFalse((self.skills / "tridapad-old-skill").exists())
        self.assertEqual([], [p.name for p in self.skills.iterdir() if p.name.startswith(".")])

    def test_leaves_the_users_own_skills_alone(self):
        make_skill(self.skills / "tridapad-build-dashboard", "tridapad-build-dashboard", body="Mine")
        make_skill(self.skills / "my-skill", "my-skill")
        added, left = copilot.install_skills(self.source, self.skills)
        self.assertEqual(["tridapad-set-up-alert"], added)
        self.assertEqual([self.skills / "tridapad-build-dashboard"], left)
        self.assertIn("Mine", (self.skills / "tridapad-build-dashboard" / "SKILL.md").read_text())
        self.assertTrue((self.skills / "my-skill" / "SKILL.md").exists())

    def test_downloads_only_the_skills_folder_from_the_repository(self):
        archive = self.home / "repo.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:

            def add(name, data=b"x", kind=tarfile.REGTYPE, link=""):
                info = tarfile.TarInfo(name)
                info.type = kind
                info.linkname = link
                info.size = len(data) if kind == tarfile.REGTYPE else 0
                tar.addfile(info, io.BytesIO(data) if kind == tarfile.REGTYPE else None)

            add("repo-main/skills/build-dashboard/SKILL.md", b"---\nname: build-dashboard\n---\n")
            add("repo-main/skills/build-dashboard/chart-reference.md", b"charts")
            add("repo-main/hooks/panel.ts")
            add("repo-main/skills/../../escape.md")
            add("repo-main/skills/evil/link", kind=tarfile.SYMTYPE, link="/etc/passwd")
        into = self.home / "unpacked"
        copilot.download_skills(into, url=archive.as_uri())
        found = sorted(str(p.relative_to(into)) for p in into.rglob("*") if p.is_file() or p.is_symlink())
        self.assertEqual(["build-dashboard/SKILL.md", "build-dashboard/chart-reference.md"], found)
        self.assertFalse((self.home / "escape.md").exists())

    def test_a_failure_only_warns(self):
        copilot.add_skills(self.skills, skills_from=self.home / "missing", report=self.messages.append)
        self.assertIn("Copilot still works without them", self.messages[-1])

    def test_uses_the_repositorys_own_skills_when_run_from_a_copy_of_it(self):
        self.assertEqual(SCRIPT.parent / "skills", copilot.local_skills())
        copilot.add_skills(self.skills, report=self.messages.append)
        self.assertTrue((self.skills / "tridapad-build-dashboard" / "SKILL.md").exists())
        self.assertIn("TridaPad skills", self.messages[-1])


# --- Running requests -----------------------------------------------------------------


class TestFindCopilot(TestCase):
    def test_refuses_a_windows_batch_file_or_script(self):
        for path in (r"C:\npm\copilot.cmd", r"C:\npm\copilot.ps1", r"C:\npm\copilot.bat"):
            with mock.patch.object(copilot.shutil, "which", return_value=path):
                with self.assertRaises(copilot.Problem) as raised:
                    copilot.find_copilot()
            self.assertIn("WSL", str(raised.exception), path)

    def test_says_how_to_install_it(self):
        with mock.patch.object(copilot.shutil, "which", return_value=None), mock.patch.object(
            copilot.Path, "home", return_value=Path("/nonexistent")
        ):
            with self.assertRaises(copilot.Problem) as raised:
                copilot.find_copilot()
        self.assertIn("gh.io/copilot-install", str(raised.exception))


class TestCommand(TestCase):
    def test_allows_the_tridapad_tools_and_denies_copilots_own(self):
        command = copilot.copilot_command("/bin/copilot", "-- starts with dashes", Path("/h/.copilot/skills"))
        self.assertEqual(
            [
                "/bin/copilot",
                "--prompt=-- starts with dashes",
                "--silent",
                "--no-color",
                "--no-ask-user",
                "--allow-tool=tridapad",
                "--deny-tool=shell",
                "--deny-tool=write",
                "--deny-tool=url",
                "--deny-tool=memory",
                "--disable-builtin-mcps",
                "--disallow-temp-dir",
                "--add-dir=/h/.copilot/skills",
            ],
            command,
        )
        # Never everything at once
        self.assertFalse([word for word in command if word.startswith(("--allow-all", "--yolo"))])


class TestOutcome(TestCase):
    def test_done_with_copilots_answer(self):
        self.assertEqual(("done", "Built Wheat Prices."), copilot.outcome(0, "\nBuilt Wheat Prices.\n", ""))

    def test_a_long_answer_is_cut(self):
        status, reply = copilot.outcome(0, "x" * 10000, "")
        self.assertEqual(("done", copilot.REPLY_LIMIT), (status, len(reply)))

    def test_failed_runs(self):
        cases = [
            (1, "", "Error: You have exceeded your premium request allowance", "usage limit"),
            (1, "", "Error: rate limit exceeded", "usage limit"),
            (1, "", "Error: No authentication information found. Run copilot login", "copilot login"),
            (1, "", "Copilot CLI is disabled by your organization's policy", "GitHub admin"),
            (1, "garbage", "boom", "could not finish"),
            # An empty answer is a failure, even when Copilot exits 0
            (0, "  \n", "", "could not finish"),
        ]
        for returncode, stdout, stderr, expected in cases:
            status, message = copilot.outcome(returncode, stdout, stderr)
            self.assertEqual("failed", status, stdout + stderr)
            self.assertIn(expected, message, stdout + stderr)


class FakeCopilot(TemporaryHome):
    """A `copilot` program that records its arguments and working folder, then answers."""

    def fake_copilot(self, body):
        path = self.home / "copilot"
        record = self.home / "call.json"
        path.write_text(
            f"#!{sys.executable}\n"
            + textwrap.dedent(
                f"""
                import json, os, sys, time
                json.dump({{"argv": sys.argv[1:], "cwd": os.getcwd()}}, open({str(record)!r}, "w"))
                """
            )
            + textwrap.dedent(body),
            encoding="utf-8",
        )
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return str(path), record


class TestRunPrompt(FakeCopilot):
    def setUp(self):
        super().setUp()
        copilot.prepare_workspace(self.workspace)
        self.skills = self.home / ".copilot" / "skills"

    def test_runs_the_prompt_in_copilot_in_the_workspace(self):
        program, record = self.fake_copilot("print('Built it.')\n")
        prompt = "-- a request that starts with dashes\n\nUse the TridaPad tools"
        self.assertEqual(
            ("done", "Built it."), copilot.run_prompt(program, prompt, lambda: None, self.skills, self.workspace)
        )
        call = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(copilot.copilot_command(program, prompt, self.skills)[1:], call["argv"])
        self.assertEqual(os.path.realpath(self.workspace), os.path.realpath(call["cwd"]))

    def test_checks_in_with_tridapad_while_copilot_works(self):
        program, _ = self.fake_copilot("time.sleep(0.5)\nprint('Done.')\n")
        keep_alive = mock.Mock()
        with mock.patch.object(copilot, "POLL_SECONDS", 0.05):
            self.assertEqual("done", copilot.run_prompt(program, "x", keep_alive, self.skills, self.workspace)[0])
        self.assertGreater(keep_alive.call_count, 2)

    def test_stops_copilot_when_it_takes_too_long(self):
        program, _ = self.fake_copilot("time.sleep(30)\n")
        started = time.monotonic()
        with mock.patch.object(copilot, "POLL_SECONDS", 0.05):
            result = copilot.run_prompt(program, "x", lambda: None, self.skills, self.workspace, limit_seconds=0.3)
        self.assertEqual(("failed", "GitHub Copilot took too long."), result)
        self.assertLess(time.monotonic() - started, 15)

    def test_a_failed_run_says_why(self):
        program, _ = self.fake_copilot("sys.stderr.write('Error: Not logged in. Run copilot login')\nsys.exit(1)\n")
        status, message = copilot.run_prompt(program, "x", lambda: None, self.skills, self.workspace)
        self.assertEqual("failed", status)
        self.assertIn("copilot login", message)


class FakeTridapad:
    """Answers calls as TridaPad and the MCP server would, and keeps them."""

    def __init__(self, poll=(200, {"run": None}), mcp=200, helper=(200, '{"connected": false}')):
        self.poll = poll
        self.mcp = mcp
        self.helper = helper
        self.calls = []

    def __call__(self, method, url, key, body=None, extra_headers=None):
        self.calls.append({"method": method, "url": url, "key": key, "body": body})
        if url == MCP_URL:
            return (self.mcp, {"mcp-session-id": "s1"} if self.mcp == 200 else {}, "")
        if url.endswith("/api/copilot/helper"):
            return self.helper[0], {}, self.helper[1]
        if url.endswith("/api/copilot/helper/poll"):
            status, answer = self.poll if (body or {}).get("take", True) else (200, {"run": None})
            return status, {}, json.dumps(answer) if isinstance(answer, dict) else answer
        if "/api/copilot/runs/" in url:
            return 200, {}, "{}"
        raise AssertionError(url)

    def to(self, path):
        return [c for c in self.calls if c["url"].endswith(path)]


class TestRunner(TemporaryHome):
    def setUp(self):
        super().setUp()
        write_mcp_file(self.mcp_file, tridapad_server())

    def make_runner(self, tridapad):
        patcher = mock.patch.object(copilot, "call", tridapad)
        patcher.start()
        self.addCleanup(patcher.stop)
        made = copilot.Runner(TRIDAPAD + "/", "/bin/copilot", self.mcp_file, self.home / "skills", self.workspace)
        made.say = self.messages.append
        return made

    def test_takes_a_request_runs_it_in_copilot_and_reports_back(self):
        tridapad = FakeTridapad(poll=(200, {"run": {"id": RUN_ID, "prompt": "Wheat by market", "lease": "L1"}}))
        made = self.make_runner(tridapad)
        with mock.patch.object(copilot, "run_prompt", return_value=("done", "Built Wheat Prices.")) as run_prompt:
            made.step()
        self.assertEqual("Wheat by market", run_prompt.call_args[0][1])
        poll = tridapad.to("/api/copilot/helper/poll")[0]
        self.assertEqual((f"{TRIDAPAD}/api/copilot/helper/poll", KEY), (poll["url"], poll["key"]))
        self.assertEqual({"surface": "terminal"}, poll["body"])
        report = tridapad.to(f"/api/copilot/runs/{RUN_ID}")[0]
        self.assertEqual({"status": "done", "lease": "L1", "reply": "Built Wheat Prices."}, report["body"])

    def test_shows_short_lines_for_a_request(self):
        tridapad = FakeTridapad(poll=(200, {"run": {"id": RUN_ID, "prompt": "Wheat by market\nas a bar chart"}}))
        made = self.make_runner(tridapad)
        del made.say  # print, as the real window does
        out = io.StringIO()
        with mock.patch.object(copilot, "run_prompt", return_value=("done", "Built.")), mock.patch.object(
            sys, "stdout", out
        ), mock.patch.object(copilot.time, "strftime", return_value="16:45"):
            made.step()
            tridapad.poll = (200, {"run": None})
            made.step()
        self.assertEqual(
            [
                "✓ Connected. Send requests from TridaPad's GitHub Copilot panel, and keep this window open.",
                "[16:45] Running: Wheat by market",
                "[16:45] Done",
            ],
            out.getvalue().splitlines(),
        )

    def test_keeps_the_lease_while_copilot_works(self):
        tridapad = FakeTridapad(poll=(200, {"run": {"id": RUN_ID, "prompt": "x", "lease": "L1"}}))
        made = self.make_runner(tridapad)

        def run_prompt(program, prompt, keep_alive, skills_dir, workspace):
            keep_alive()
            return "failed", "GitHub Copilot could not finish."

        with mock.patch.object(copilot, "run_prompt", run_prompt):
            made.step()
        renew = [c["body"] for c in tridapad.to("/api/copilot/helper/poll") if c["body"].get("take") is False]
        self.assertEqual([{"surface": "terminal", "take": False, "run_id": RUN_ID, "lease": "L1"}], renew)
        report = tridapad.to(f"/api/copilot/runs/{RUN_ID}")[0]["body"]
        self.assertEqual({"status": "failed", "lease": "L1", "error": "GitHub Copilot could not finish."}, report)

    def test_a_stopped_runner_reports_the_request_failed(self):
        tridapad = FakeTridapad(poll=(200, {"run": {"id": RUN_ID, "prompt": "x", "lease": "L1"}}))
        made = self.make_runner(tridapad)
        with mock.patch.object(copilot, "run_prompt", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                made.step()
        self.assertEqual("failed", tridapad.to(f"/api/copilot/runs/{RUN_ID}")[0]["body"]["status"])

    def test_takes_nothing_while_the_mcp_server_refuses_the_key(self):
        tridapad = FakeTridapad(poll=(200, {"run": {"id": RUN_ID, "prompt": "x", "lease": "L1"}}), mcp=401)
        made = self.make_runner(tridapad)
        with mock.patch.object(copilot, "run_prompt") as run_prompt:
            made.step()
        run_prompt.assert_not_called()
        # It still checks in, so the panel shows it, but takes nothing
        self.assertEqual({"surface": "terminal", "take": False}, tridapad.to("/api/copilot/helper/poll")[0]["body"])
        self.assertIn("didn't accept your API key", self.messages[-1])
        self.assertIn("run the command from TridaPad's GitHub Copilot panel again", self.messages[-1])

    def test_ends_each_mcp_check_and_repeats_it_only_after_a_while(self):
        tridapad = FakeTridapad()
        made = self.make_runner(tridapad)
        made.step()
        made.step()
        checks = [c for c in tridapad.calls if c["url"] == MCP_URL]
        self.assertEqual(["POST", "DELETE"], [c["method"] for c in checks])

    def test_says_why_tridapad_refused(self):
        for answer, message in (
            ((401, {"message": "no"}), "didn't accept your API key"),
            ((404, NOBODY), "didn't accept your API key"),
            ((400, "The CSRF token is missing."), "didn't accept your API key"),
            ((404, OFF), "GitHub Copilot is turned off"),
            ((500, {"message": "x"}), "answered 500"),
        ):
            made = self.make_runner(FakeTridapad(poll=answer))
            made.step()
            self.assertIn(message, self.messages[-1], answer)

    def test_ignores_a_run_id_that_is_not_tridapads(self):
        tridapad = FakeTridapad(poll=(200, {"run": {"id": "../../users", "prompt": "x", "lease": "L1"}}))
        made = self.make_runner(tridapad)
        with mock.patch.object(copilot, "run_prompt") as run_prompt:
            made.step()
        run_prompt.assert_not_called()

    def test_picks_up_a_new_key_saved_in_copilots_mcp_file(self):
        tridapad = FakeTridapad()
        made = self.make_runner(tridapad)
        made.step()
        write_mcp_file(self.mcp_file, tridapad_server(key="n3w"))
        later = time.time() + 5
        os.utime(self.mcp_file, (later, later))
        made.step()
        self.assertEqual("n3w", tridapad.calls[-1]["key"])


# --- Start ----------------------------------------------------------------------------


class TestMain(TemporaryHome):
    def run_main(self, *args, typed=(), tridapad=None):
        tridapad = tridapad or FakeTridapad()
        asked = list(typed)
        out, err = io.StringIO(), io.StringIO()
        argv = [
            "--copilot-dir",
            str(self.home / ".copilot"),
            "--workspace",
            str(self.workspace),
            "--skills-from",
            str(SCRIPT.parent / "skills"),
            *args,
        ]
        with mock.patch.object(copilot, "call", tridapad), mock.patch.object(
            copilot, "find_copilot", return_value="/bin/copilot"
        ), mock.patch.object(copilot, "check_copilot"), mock.patch.object(
            copilot.Runner, "loop", side_effect=KeyboardInterrupt
        ), mock.patch.object(
            sys, "stdout", out
        ), mock.patch.object(
            sys, "stderr", err
        ):
            code = copilot.main(argv, ask=lambda prompt: asked.pop(0))
        return code, out.getvalue(), err.getvalue()

    def test_sets_everything_up_then_waits_for_requests(self):
        code, out, err = self.run_main("--tridapad", TRIDAPAD + "/", "--mcp", MCP_URL, typed=[KEY])
        self.assertEqual((0, ""), (code, err))
        mcp_file = self.home / ".copilot" / "mcp-config.json"
        self.assertEqual((MCP_URL, KEY), copilot.saved_connection(mcp_file))
        self.assertEqual(tridapad_server(), json.loads(mcp_file.read_text(encoding="utf-8"))["mcpServers"])
        self.assertTrue((self.home / ".copilot" / "skills" / "tridapad-build-dashboard" / "SKILL.md").exists())
        self.assertTrue(self.workspace.is_dir())
        self.assertEqual(
            [
                "TridaPad for GitHub Copilot (press Ctrl+C to stop)",
                "✓ API key accepted",
                "✓ TridaPad skills added to GitHub Copilot",
                "",
                "Stopped.",
            ],
            out.splitlines(),
        )

    def test_the_next_time_it_asks_nothing(self):
        self.run_main("--tridapad", TRIDAPAD, "--mcp", MCP_URL, typed=[KEY])
        code, out, _ = self.run_main("--tridapad", TRIDAPAD, "--mcp", MCP_URL, typed=[])
        self.assertEqual(0, code)
        self.assertEqual(
            ["TridaPad for GitHub Copilot (press Ctrl+C to stop)", "✓ Using your saved API key", "", "Stopped."],
            out.splitlines(),
        )

    def test_needs_web_addresses(self):
        for args in (["--tridapad", "tridapad.test", "--mcp", MCP_URL], ["--tridapad", TRIDAPAD, "--mcp", "ftp://x/mcp"]):
            code, _, err = self.run_main(*args)
            self.assertEqual(1, code)
            self.assertIn("must be a web address", err)

    def test_says_when_tridapad_cant_be_reached(self):
        def unreachable(*args, **kwargs):
            raise OSError("connection refused")

        code, _, err = self.run_main("--tridapad", TRIDAPAD, "--mcp", MCP_URL, tridapad=unreachable)
        self.assertEqual(1, code)
        self.assertIn(f"Can't reach TridaPad at {TRIDAPAD}", err)
        self.assertFalse((self.home / ".copilot" / "mcp-config.json").exists())

    def test_copilot_turned_off(self):
        code, _, err = self.run_main(
            "--tridapad", TRIDAPAD, "--mcp", MCP_URL, typed=[KEY], tridapad=FakeTridapad(helper=(404, OFF))
        )
        self.assertEqual(1, code)
        self.assertIn("turned off", err)

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from agents import Claude, Codex
from i18n import save_language, saved_language
from native_terminal import NativeTerminal
from settings import bell_enabled
from teamstream import Team
from terminal import Display
import undo
from undo import Undo


class GitProject(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cwd = self.root / "project"
        self.cwd.mkdir()
        clean = patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"})
        clean.start()
        self.addCleanup(clean.stop)
        self.git("init", "-q")
        self.write("../outside.txt", "outside")
        self.write(".gitignore", "secret\nbuild/\n")
        self.write("edited.txt", "old")
        self.write("deleted.sh", "run")
        (self.cwd / "deleted.sh").chmod(0o755)
        self.git("add", ".")
        self.commit()
        self.write("edited.txt", "mine, not committed")
        self.write("untracked.txt", "mine")
        self.write("secret", "ignored")
        self.undo = Undo(self.cwd)
        self.addAsyncCleanup(self.undo.close)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.root, check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "t")

    def write(self, name, text):
        path = self.cwd / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read(self, name):
        return (self.cwd / name).read_text()


class UndoRequests(GitProject):
    async def settle(self):
        for task in tuple(self.undo.tasks):
            await task

    async def change(self, work, request="request"):
        span = await self.undo.begin(request)
        work()
        self.undo.end(span)
        await self.settle()

    def work(self):
        self.write("edited.txt", "by the AI")
        (self.cwd / "deleted.sh").unlink()
        (self.cwd / "untracked.txt").unlink()
        self.write("new/日本 語.txt", "new")

    async def test_a_request_is_undone_and_redone_without_touching_the_repository(self):
        before = self.git("status", "--porcelain"), self.git("count-objects")
        await self.change(self.work)
        _, done, kept = await self.undo.undo()
        self.assertEqual((len(done), kept), (4, []))
        self.assertEqual(self.read("edited.txt"), "mine, not committed")
        self.assertEqual(self.read("untracked.txt"), "mine")
        self.assertTrue(os.access(self.cwd / "deleted.sh", os.X_OK))
        self.assertFalse((self.cwd / "new").exists())
        self.assertEqual((self.git("status", "--porcelain"), self.git("count-objects")), before)
        _, done, kept = await self.undo.redo()
        self.assertEqual((len(done), kept), (4, []))
        self.assertEqual(self.read("new/日本 語.txt"), "new")
        self.assertFalse((self.cwd / "untracked.txt").exists())
        self.assertEqual(len(self.undo.spans), 1)

    async def test_files_changed_afterwards_are_left_alone(self):
        await self.change(self.work)
        self.write("edited.txt", "changed by the user")
        self.write("new/user.txt", "user")
        _, done, kept = await self.undo.undo()
        self.assertEqual(kept, ["edited.txt"])
        self.assertEqual(len(done), 3)
        self.assertEqual(self.read("edited.txt"), "changed by the user")
        self.assertEqual(self.read("new/user.txt"), "user")

    async def test_a_file_that_was_not_recorded_is_never_removed_or_replaced(self):
        def work():
            self.write(".gitignore", "")
            (self.cwd / "deleted.sh").unlink()

        with patch.object(undo, "LARGE_FILE", 10):
            self.write("large", "x" * 20)
            await self.change(lambda: (work(), self.write("large", "x")))
            # An ignored file now sits in a folder where a file has to come back.
            self.write("deleted.sh/secret", "user")
            _, done, kept = await self.undo.undo()
        self.assertEqual(done, [".gitignore"])
        self.assertEqual(set(kept), {"secret", "large", "deleted.sh"})
        self.assertEqual(self.read("secret"), "ignored")
        self.assertEqual(self.read("large"), "x")
        self.assertEqual(self.read("deleted.sh/secret"), "user")

    async def test_commits_stay_and_only_the_files_go_back(self):
        def work():
            self.work()
            self.git("add", ".")
            self.commit()

        head = self.git("rev-parse", "HEAD")
        await self.change(work)
        span, _, kept = await self.undo.undo()
        self.assertEqual(kept, [])
        self.assertNotEqual(span.before.head, span.after.head)
        self.assertNotEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.read("edited.txt"), "mine, not committed")

    async def test_overlapping_requests_share_a_span_and_later_ones_do_not(self):
        first = await self.undo.begin("one")
        second = await self.undo.begin("two")
        self.write("a", "1")
        self.undo.end(first)
        self.write("b", "1")
        self.undo.end(second)
        # The next turn may ask for its span before the last state was noted.
        third = await self.undo.begin("three")
        self.write("c", "1")
        self.undo.end(third)
        await self.settle()
        await self.change(lambda: None, "nothing")
        self.assertEqual([span.requests for span in self.undo.spans], [["one", "two"], ["three"]])
        await self.undo.undo()
        self.assertFalse((self.cwd / "c").exists())
        self.assertTrue((self.cwd / "b").exists())

    async def test_a_new_repository_without_any_known_file_is_recorded(self):
        fresh = self.root / "fresh"
        fresh.mkdir()
        self.git("init", "-q", cwd=fresh)
        (fresh / "a").write_text("mine")
        other = Undo(fresh)
        self.addAsyncCleanup(other.close)
        span = await other.begin("one")
        (fresh / "a").write_text("AI")
        other.end(span)
        await other.settled()
        await other.undo()
        self.assertEqual((fresh / "a").read_text(), "mine")

    async def test_without_a_repository_work_goes_on_and_nothing_is_recorded(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as plain:
            other = Undo(Path(plain))
            self.assertIsNone(await other.begin("one"))
            other.end(None)
            self.assertTrue(other.problem)
            self.assertIsNone(other.folder)

    async def test_the_command_shows_undoes_and_tells_the_ais(self):
        team = Team(self.cwd, Mock(), True, [("claude", Claude, []), ("codex", Codex, [])], self.root / "hook.sock")
        self.addAsyncCleanup(team.undo.close)
        self.undo = team.undo
        with patch("teamstream.show") as show:
            await team.manage_undo("")
            self.assertIn("取り消せる変更はありません", show.call_args.args[0])
            await self.change(self.work, "直して")
            await team.manage_undo("")
            for text in ("直して", "M edited.txt", "+by the AI", "/undo run"):
                self.assertIn(text, show.call_args.args[0])
            team.members["codex"].active = True
            await team.manage_undo("run")
            self.assertEqual(self.read("edited.txt"), "by the AI")
            team.members["codex"].active = False
            await team.manage_undo("run")
            self.assertEqual(self.read("edited.txt"), "mine, not committed")
            self.assertIn("edited.txt", team.members["claude"].take_shell_results())
            await team.manage_undo("redo")
            self.assertEqual(self.read("edited.txt"), "by the AI")

    async def test_turns_of_an_ai_are_recorded(self):
        team = Team(self.cwd, Mock(), True, [("claude", Claude, [])], self.root / "hook.sock")
        self.undo = team.undo
        member = team.members["claude"]

        async def nothing():
            pass

        async def prompt(_):
            self.work()
            member.agent.closed = True

        member.agent.open, member.agent.close, member.agent.prompt = nothing, nothing, prompt
        with patch("teamstream.show"):
            member.enqueue_prompt("直して")
            await member.run()
            await self.settle()
        self.assertEqual([span.requests for span in team.undo.spans], [["直して"]])
        self.assertIsNone(member.ticket)
        await team.close()
        self.assertFalse(team.undo.folder.exists())


class Notifications(unittest.TestCase):
    def test_the_bell_carries_a_safe_notification(self):
        terminal = NativeTerminal.__new__(NativeTerminal)
        terminal.output = Mock()
        terminal.bell("a;b\x1b\\c")
        self.assertEqual(terminal.output.write.call_args.args[0], "\x1b]777;notify;Teamstream;a b \\c\x1b\\\a")

    def test_the_bell_stays_off_and_keeps_the_language(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            team = Team(Path(folder), Mock(), True, [], Path(folder) / "hook.sock")
            display = Display(Mock())
            self.assertTrue(bell_enabled())
            save_language("en")
            with patch("teamstream.OUTPUT", display), patch("teamstream.show") as show:
                team.command("/bell off")
                display.bell("x")
                display.terminal.bell.assert_not_called()
                self.assertEqual((bell_enabled(), saved_language()), (False, "en"))
                team.command("/bell maybe")
                self.assertIn("/bell on", show.call_args.args[0])
                self.assertFalse(bell_enabled())
                team.command("/bell on")
                display.bell("x")
                display.terminal.bell.assert_called_once()
            self.assertTrue(bell_enabled())


if __name__ == "__main__":
    unittest.main()

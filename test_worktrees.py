import asyncio
from pathlib import Path
import sys
from unittest.mock import Mock, patch

from agents import Acp
from teamstream import Team
from test_undo import GitProject
from worktrees import Worktree


# An ACP agent that runs the Python after "RUN:" in its folder, and puts both sides of a conflict in a row.
AGENT = r'''
import json, os, re, sys
def send(**message): print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)
for line in sys.stdin:
    message = json.loads(line)
    method, params = message.get("method"), message.get("params") or {}
    result = {}
    if method == "initialize": result = {"protocolVersion": 1, "agentCapabilities": {}}
    if method == "session/new":
        os.chdir(params["cwd"])
        result = {"sessionId": "s"}
    if method == "session/prompt":
        text = "\n".join(part.get("text", "") for part in params["prompt"])
        if "<<<<<<<" in text:
            if not os.path.exists(os.environ.get("LAZY", "/nonexistent")):
                data = open("f.txt").read()
                open("f.txt", "w").write(re.sub(r"(?m)^(<{7}|={7}|>{7}).*\n", "", data))
        else:
            exec(text.partition("RUN:")[2].partition("\n\n")[0])
        send(method="session/update", params={"sessionId": "s", "update": {
            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "done"}}})
        result = {"stopReason": "end_turn"}
    if "id" in message: send(id=message["id"], result=result)
'''


class Copies(GitProject):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.write("f.txt", "1\n2\n3\n4\n5\n")
        self.folder = self.root / "state" / "worktrees"
        (self.root / ".git" / "info" / "exclude").write_text("/state/\n/worktrees/\n")

    async def copy(self):
        tree = await Worktree.create(self.cwd, self.folder, "claude", "request")
        self.addAsyncCleanup(tree.close)
        return tree

    async def test_both_sides_of_a_file_are_merged_and_uncommitted_work_comes_along(self):
        hook = self.root / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\ntouch '{self.root}/hook-ran'\n")
        hook.chmod(0o755)
        status = self.git("status", "--porcelain")
        tree = await self.copy()
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.assertFalse((self.root / "hook-ran").exists())
        self.assertEqual((tree.cwd / "edited.txt").read_text(), "mine, not committed")
        self.assertFalse((tree.cwd / "secret").exists())
        self.assertEqual(self.git("status", "--porcelain", cwd=tree.cwd), "")
        self.assertFalse(await tree.changed())
        self.write("f.txt", "1 user\n2\n3\n4\n5\n")
        (tree.cwd / "f.txt").write_text("1\n2\n3\n4\n5 AI\n")
        (tree.cwd / "untracked.txt").unlink()
        (tree.cwd / "new.txt").write_text("new")
        (tree.cwd / "build").mkdir()
        (tree.cwd / "build" / "out").write_text("ignored")
        self.assertTrue(await tree.changed())
        merge = await tree.merge()
        self.assertEqual((merge.done, merge.kept, merge.conflicts), (["f.txt", "new.txt", "untracked.txt"], [], []))
        self.assertEqual(self.read("f.txt"), "1 user\n2\n3\n4\n5 AI\n")
        self.assertFalse((self.cwd / "untracked.txt").exists() or (self.cwd / "build").exists())
        await tree.remove()
        self.assertFalse(tree.path.exists() or tree.record.exists())
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    async def test_a_conflict_only_reaches_the_copy(self):
        tree = await self.copy()
        self.write("f.txt", "user\n2\n3\n4\n5\n")
        self.write("other.txt", "user")
        (tree.cwd / "f.txt").write_text("AI\n2\n3\n4\n5\n")
        merge = await tree.merge()
        self.assertEqual((merge.done, merge.conflicts), ([], ["f.txt"]))
        self.assertEqual(self.read("f.txt"), "user\n2\n3\n4\n5\n")
        # A later start of Teamstream finds the same state.
        again = Worktree.load(self.cwd, self.folder)[tree.number]
        self.addAsyncCleanup(again.close)
        self.assertEqual(again.unresolved(), ["f.txt"])
        self.assertEqual((again.cwd / "other.txt").read_text(), "user")
        (again.cwd / "f.txt").write_text("user and AI\n2\n3\n4\n5\n")
        self.assertEqual(again.unresolved(), [])
        merge = await again.merge()
        self.assertEqual((merge.done, merge.conflicts), (["f.txt"], []))
        self.assertEqual(self.read("f.txt"), "user and AI\n2\n3\n4\n5\n")

    async def test_a_file_that_is_ignored_in_the_project_is_not_overwritten(self):
        tree = await self.copy()
        (tree.cwd / ".gitignore").write_text("")
        (tree.cwd / "secret").write_text("AI")
        merge = await tree.merge()
        self.assertEqual((merge.done, merge.kept), ([".gitignore"], ["secret"]))
        self.assertEqual(self.read("secret"), "ignored")

    def make_team(self):
        team = Team(self.cwd, Mock(), True, [("ai", Acp, [sys.executable, "-c", AGENT])], self.root / "hook.sock")
        self.addAsyncCleanup(team.close)
        return team

    async def request(self, team, code, during=lambda: None):
        team.command(f"/worktree @ai RUN:{code}")
        task = next(iter(team.command_tasks))
        while not any(member.worktree and member.ready for member in team.members.values()):
            await asyncio.sleep(0.01)
        during()
        (self.root / "go").touch()
        await asyncio.wait_for(task, 20)

    WAIT = "import time\nwhile not os.path.exists(os.environ['GO']): time.sleep(0.01)\n"

    async def test_a_request_runs_next_to_the_project_and_is_merged_and_undone(self):
        with patch.dict("os.environ", {"GO": str(self.root / "go")}), patch("teamstream.show") as show:
            team = self.make_team()
            await self.request(team, self.WAIT + "open('f.txt', 'w').write('AI\\n2\\n3\\n4\\n5\\n')",
                               lambda: (self.write("f.txt", "user\n2\n3\n4\n5\n"), self.assertEqual(
                                   [member.name for member in team.connected()], ["ai"])))
            shown = "\n".join(str(call.args[0]) for call in show.call_args_list)
            self.assertIn("ai-w1 が別フォルダで直します", shown)
            self.assertEqual(self.read("f.txt"), "user\nAI\n2\n3\n4\n5\n")
            self.assertEqual(list(team.members), ["ai"])
            self.assertEqual(Worktree.load(self.cwd, team.worktrees_folder), {})
            self.assertIn("f.txt", team.members["ai"].take_shell_results())
            self.assertFalse(team.turn_lock.locked())
            await team.manage_undo("run")
            self.assertEqual(self.read("f.txt"), "user\n2\n3\n4\n5\n")

    async def test_unfinished_work_is_kept_and_can_be_merged_or_dropped(self):
        lazy = self.root / "lazy"
        lazy.touch()
        code = self.WAIT + "open('f.txt', 'w').write('AI\\n2\\n3\\n4\\n5\\n')"
        with patch.dict("os.environ", {"GO": str(self.root / "go"), "LAZY": str(lazy)}), patch("teamstream.show") as show:
            team = self.make_team()
            await self.request(team, code, lambda: self.write("f.txt", "user\n2\n3\n4\n5\n"))
            self.assertEqual(self.read("f.txt"), "user\n2\n3\n4\n5\n")
            tree = Worktree.load(self.cwd, team.worktrees_folder)[1]
            team.command("/worktree")
            self.assertIn(str(tree.path), show.call_args.args[0])
            (tree.cwd / "f.txt").write_text("both\n2\n3\n4\n5\n")
            await tree.close()
            team.command("/worktree merge 1")
            await asyncio.wait_for(next(iter(team.command_tasks)), 20)
            self.assertEqual(self.read("f.txt"), "both\n2\n3\n4\n5\n")
            self.assertFalse(tree.path.exists())

    async def test_stopping_keeps_changes_and_removes_an_empty_copy(self):
        with patch.dict("os.environ", {"GO": str(self.root / "never")}), patch("teamstream.show"):
            team = self.make_team()
            for number, code in ((1, "open('n', 'w').write('x')\n"), (2, "")):
                team.command(f"/worktree @ai RUN:{code}{self.WAIT}")
                task = next(iter(team.command_tasks))
                while not (number == 1 and (team.worktrees_folder / "1/project/n").exists()
                           or number == 2 and any(member.active for member in team.members.values())):
                    await asyncio.sleep(0.01)
                next(member for member in team.members.values() if member.worktree).agent.process.kill()
                await asyncio.wait_for(task, 20)
                self.assertEqual(list(Worktree.load(self.cwd, team.worktrees_folder)), [1])
            self.assertEqual(list(team.members), ["ai"])
            team.command("/worktree drop 1")
            await asyncio.wait_for(next(iter(team.command_tasks)), 20)
            self.assertFalse((team.worktrees_folder / "1").exists())


if __name__ == "__main__":
    import unittest
    unittest.main()

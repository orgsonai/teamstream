"""Requests that survive a restart, and work that moves on when an AI has used up its allowance."""
import asyncio
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from agents import Claude, Codex, Agy, ProtocolError
from quotas import claude_quota, claude_resets, codex_resets, limit_reached
import saved_queue
from teamstream import CONTINUE_GUIDE, ParallelTurn, PriorityTurn, Team
from work_scopes import WorkScope
from workspace import Workspace

LIMIT = "You've hit your usage limit. Try again at 18:00."


class Queue(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        state = patch.dict(os.environ, {"XDG_STATE_HOME": str(self.path / "state")})
        state.start()
        self.addCleanup(state.stop)
        self.shown = []
        show = patch("teamstream.show", side_effect=lambda text, *_, **__: self.shown.append(text))
        show.start()
        self.addCleanup(show.stop)
        self.calls = []
        self.teams = []
        self.team = self.make_team()

    async def asyncTearDown(self):
        for team in self.teams:
            for task in (*team.member_tasks.values(), *team.command_tasks):
                task.cancel()
            await asyncio.gather(*team.member_tasks.values(), *team.command_tasks, return_exceptions=True)

    def make_team(self, names=(("claude", Claude), ("codex", Codex), ("agy", Agy))):
        workspace = Workspace(self.path, self.path / "memo.md")
        configuration = [(name, adapter, []) for name, adapter in names]
        workspace.begin(configuration, True)
        book = Mock(path=self.path / "memo.md", recent=[])
        book.record.return_value = None
        team = Team(self.path, book, True, configuration, self.path / "hook.sock", workspace)
        self.teams.append(team)
        return team

    def connect(self, name, *replies, team=None):
        """Let an AI answer with these texts. An exception ends its turn, and no more replies keep it busy."""
        team = team or self.team
        member = team.members[name]
        replies = iter(replies)

        async def prompt(text):
            self.calls.append((name, text))
            reply = next(replies, None)
            if reply is None:
                await asyncio.Event().wait()
            if isinstance(reply, Exception):
                raise reply
            if callable(reply):
                reply = reply()
            member.emit("final_text", (f"{name}{len(self.calls)}", reply))

        member.agent.open, member.agent.close = AsyncMock(), AsyncMock()
        member.agent.prompt = prompt
        team.start_member(member)
        return member

    async def until(self, check):
        async def wait():
            while not check():
                await asyncio.sleep(0.01)

        await asyncio.wait_for(wait(), 3)

    def names(self):
        return [name for name, _ in self.calls]

    async def restart(self, team=None):
        (team or self.team).save_queue(closing=True)
        self.calls.clear()
        team = self.make_team()
        team.load_queue()
        return team

    async def test_running_and_waiting_requests_come_back_in_order_only_on_request(self):
        self.connect("claude")
        self.team.command("@claude 一つ目")
        await self.until(lambda: self.calls)
        self.team.command("@codex 二つ目")
        (self.path / "src").mkdir()
        self.team.command("/parallel @agy src -- 三つ目")
        self.team.members["claude"].turn_reply = "半分まで"
        team = await self.restart()
        self.assertEqual([item["started"] for item in team.paused], [True, False, False])
        self.assertIn("3", team.status_lines("|")[0][0])
        await asyncio.sleep(0.05)
        self.assertFalse(self.calls)
        self.connect("claude", "一つ目の結果\n[[done]]", team=team)
        self.connect("codex", "二つ目の結果\n[[done]]", team=team)
        agy = self.connect("agy", "三つ目の結果", team=team)
        team.command("/queue run")
        self.assertIsInstance(agy.prompts[0], ParallelTurn)
        self.assertEqual(agy.prompts[0].scope, WorkScope((self.path / "src",)))
        await self.until(lambda: len(self.calls) == 3 and not any(m.has_work() for m in team.members.values()))
        texts = dict(self.calls)
        self.assertIn("一つ目", texts["claude"])
        self.assertIn(CONTINUE_GUIDE, texts["claude"])
        self.assertNotIn(CONTINUE_GUIDE, texts["codex"])
        team.save_queue()
        self.assertFalse(saved_queue.queue_path(self.path / "memo.md").exists())

    async def test_a_long_request_goes_on_with_the_turns_that_are_left(self):
        self.connect("claude", "一\n続けます", "二\n続けます")
        self.team.command("/long max=5 @claude 全部直して")
        await self.until(lambda: len(self.calls) == 3)
        team = await self.restart()
        item, = team.paused
        self.assertEqual((item["kind"], item["members"], item["long"], item["started"]), ("team", ["claude"], 3, True))
        self.connect("claude", *["続けます"] * 9, team=team)
        team.command("/queue run")
        await asyncio.wait_for(team.teamwork_task, 3)
        self.assertEqual(len(self.calls), 3)
        self.assertIn(CONTINUE_GUIDE, self.calls[0][1])
        self.assertNotIn(CONTINUE_GUIDE, self.calls[1][1])

    async def test_cancelled_work_is_not_kept(self):
        claude = self.connect("claude")
        claude.agent.interrupt = AsyncMock(return_value=True)
        self.team.command("/long @claude 全部直して")
        await self.until(lambda: self.calls)
        self.team.command("/team 待つ依頼")
        self.team.stop_all()
        self.assertFalse(self.team.waiting_requests())

    async def test_the_queue_can_be_given_to_another_ai_or_dropped(self):
        self.team.paused = [saved_queue.entry("message", ["gone"], "直して", started=True, report="途中の報告")]
        self.team.command("/queue run")
        self.assertEqual(len(self.team.paused), 1)
        self.team.command("/queue run @nobody")
        self.assertEqual(len(self.team.paused), 1)
        self.team.command("/queue run @codex")
        prompt = self.team.members["codex"].prompts[0]
        for part in ("直して", "@gone", "途中の報告"):
            self.assertIn(part, prompt)
        self.assertFalse(self.team.paused)
        self.team.paused = [saved_queue.entry("message", ["codex"], "直して")]
        self.team.command("/queue clear")
        self.assertFalse(self.team.paused)

    def test_a_damaged_file_is_ignored(self):
        path = self.path / "memo.md"
        for content in ("", "{}", "[1, {\"kind\": \"message\"}]",
                        '[{"kind": "team", "members": ["a"], "text": "x", "long": "much"}]'):
            saved_queue.queue_path(path).write_text(content)
            self.assertEqual(saved_queue.load(path), [])

    async def test_a_request_that_hits_the_limit_is_kept_with_those_behind_it(self):
        claude = self.connect("claude", ProtocolError(LIMIT))
        codex = self.connect("codex", *["終えました"] * 3)
        await self.until(lambda: codex.ready)
        claude.enqueue_prompt("一つ目")
        claude.enqueue_prompt(PriorityTurn("急ぎ"))
        claude.enqueue_prompt("二つ目")
        await self.until(lambda: self.team.paused)
        self.assertEqual(self.names(), ["claude"])
        self.assertEqual([item["text"] for item in self.team.paused], ["急ぎ", "一つ目", "二つ目"])
        self.assertTrue(any("/queue run @codex" in text for text in self.shown))
        self.team.command("/queue run @codex")
        await self.until(lambda: self.names().count("codex") == 3 and not codex.has_work())
        for (_, prompt), text in zip(self.calls[1:], ("急ぎ", "一つ目", "二つ目")):
            self.assertIn(text, prompt)

    async def test_team_work_moves_to_another_ai_at_the_limit(self):
        claude = self.connect("claude", "半分できた\n続けます", ProtocolError(LIMIT))
        self.connect("codex", "残りも完了\n[[done]]")
        self.team.command("/long @claude 全部直して")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertEqual(self.names(), ["claude", "claude", "codex"])
        for part in ("全部直して", "@claude", "半分できた"):
            self.assertIn(part, self.calls[2][1])
        self.assertFalse(self.team.paused)
        self.assertTrue(claude.limited())

    async def test_team_work_moves_between_turns_when_little_is_left(self):
        def nearly_used():
            self.team.members["claude"].emit("quota", {"5h": 93})
            return "半分できた\n続けます"

        self.connect("claude", nearly_used)
        self.connect("codex", "残りも完了\n[[done]]")
        self.team.command("/long @claude 全部直して")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertEqual(self.names(), ["claude", "codex"])
        self.assertIn("半分できた", self.calls[1][1])

    async def test_team_work_without_another_ai_waits_in_the_queue(self):
        self.team = self.make_team((("claude", Claude), ("second", Claude)))
        self.connect("claude", "一\n続けます", ProtocolError(LIMIT))
        self.connect("second")
        self.team.command("/long max=10 @claude 全部直して")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        # Both use the same account, so the second one could not go on either.
        self.assertEqual(self.names(), ["claude", "claude"])
        item, = self.team.paused
        self.assertEqual((item["kind"], item["long"], item["started"]), ("team", 9, True))

    async def test_a_fixed_step_is_taken_over(self):
        self.connect("claude", ProtocolError(LIMIT))
        self.connect("codex", "計画です", "実装しました")
        self.connect("agy", "問題なし")
        self.team.command("/team 直して")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertEqual(self.names(), ["claude", "codex", "agy", "codex"])

    async def test_other_errors_end_the_work_as_before(self):
        self.connect("claude", ProtocolError("rate limited, please retry"))
        self.connect("codex")
        self.team.command("/long @claude 全部直して")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertEqual(self.names(), ["claude"])
        self.assertFalse(self.team.paused)

    def test_the_warning_comes_once_and_old_figures_expire(self):
        claude = self.team.members["claude"]
        claude.emit("quota_resets", {"5h": time.time() + 60})
        for share in (80, 91, 95):
            claude.emit("quota", {"5h": share})
        self.assertEqual(len(self.shown), 1)
        self.assertTrue(claude.spent())
        with patch("teamstream.time.time", return_value=time.time() + 61):
            self.assertFalse(claude.spent())
        claude.emit("quota", {"5h": 3, "週": 95})
        self.assertFalse(claude.spent())

    def test_the_pause_lasts_until_the_full_window_starts_again(self):
        claude = self.team.members["claude"]
        now = time.time()
        claude.emit("quota_resets", {"5h": now + 600, "週": now + 400_000})
        claude.emit("quota", {"5h": 100, "週": 97})
        claude.hit_limit()
        self.assertAlmostEqual(claude.limited_until, now + 600, delta=1)

    def test_reports_of_the_clis(self):
        info = {"rateLimitType": "five_hour", "utilization": 1.02, "resetsAt": 1000,
                "unifiedWindows": {"seven_day": {"utilization": 0.5, "resetsAt": 2000}}}
        self.assertEqual(claude_quota(info), {"5h": 100, "週": 50})
        self.assertEqual(claude_resets(info), {"5h": 1000, "週": 2000})
        self.assertEqual(codex_resets({"rateLimits": {"primary": {"windowDurationMins": 300, "resetsAt": 5}}}), {"5h": 5})
        for text in (LIMIT, "You've hit your limit · resets 3pm", "Claude usage limit reached", "Quota exceeded for model"):
            self.assertTrue(limit_reached(text), text)
        for text in ("rate limited, please retry", "Conversation context limit reached", "CLI との接続が終了しました"):
            self.assertFalse(limit_reached(text), text)


if __name__ == "__main__":
    unittest.main()

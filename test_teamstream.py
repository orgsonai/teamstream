import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from agents import Acp, Agy, Claude, Codex, ProtocolError
from quotas import agy_quota, claude_quota, codex_quota
from terminal import wrap
from teamstream import NOTES_PER_TURN, Team
from workspace import Workspace


class SharedNotes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)
        self.socket = self.path / "hook.sock"
        self.book = Mock()
        self.team = Team(self.path, self.book, True, [
            ("editor", Codex, []), ("review", Agy, []),
            ("design", Claude, []), ("extra", Acp, []),
        ], self.socket)
        quiet = patch("teamstream.show")
        quiet.start()
        self.addCleanup(quiet.stop)

    async def stop_pump(self, pump):
        pump.cancel()
        with suppress(asyncio.CancelledError):
            await pump

    async def test_streamed_note_arrives_before_the_sending_turn_finishes(self):
        editor, review, design, extra = self.team.members.values()
        for member in (editor, review, design):
            member.ready = member.active = True
        editor.agent.thread = "thread"
        editor.agent.turn = "turn"
        review.agent.session = "review-session"
        editor_delivery, review_delivery = asyncio.Event(), asyncio.Event()

        async def codex_request(*_args, **_kwargs):
            editor_delivery.set()
            return {"turnId": "turn"}

        async def agy_request(*_args, **_kwargs):
            review_delivery.set()
            return {"stopReason": "end_turn"}

        editor.agent.request = AsyncMock(side_effect=codex_request)
        review.agent.request = AsyncMock(side_effect=agy_request)
        pump = asyncio.create_task(self.team.pump())
        self.addAsyncCleanup(self.stop_pump, pump)
        server = await asyncio.start_unix_server(self.team.claude_hook, path=self.socket)
        async with server:
            extra.active = True
            extra.agent.session = "extra-session"
            for chunk in ["[[me", "mo: 旧形式", "を維持]]"]:
                extra.agent.notification("session/update", {
                    "sessionId": "extra-session", "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": chunk},
                    },
                })
            self.book.record.assert_called_once()

            await asyncio.wait_for(editor_delivery.wait(), 2)
            await asyncio.wait_for(review_delivery.wait(), 2)
            self.assertTrue(extra.active)
            codex_method, codex_payload = editor.agent.request.await_args.args
            self.assertEqual(codex_method, "turn/steer")
            self.assertEqual(codex_payload["expectedTurnId"], "turn")
            self.assertIn("旧形式を維持", codex_payload["input"][0]["text"])
            agy_method, agy_payload = review.agent.request.await_args.args
            self.assertEqual(agy_method, "session/prompt")
            self.assertIn("旧形式を維持", agy_payload["prompt"][0]["text"])

            cli = Path(__file__).with_name("teamstream.py")
            hook = await asyncio.create_subprocess_exec(
                sys.executable, "-B", str(cli), "_claude_hook", str(self.socket), "design",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(hook.communicate(
                b'{"hook_event_name":"PostToolUse"}',
            ), 3)
            returned = json.loads(stdout)["hookSpecificOutput"]
            self.assertIn("旧形式を維持", returned["additionalContext"])
            self.assertEqual(len(extra.inbox), 0)

    async def test_share_off_discards_pending_and_rejects_incomplete_old_note(self):
        editor, review, *_ = self.team.members.values()
        self.team.publish("editor", "AIメモ", "review", "再現箇所を確認")
        self.assertEqual(len(review.inbox), 1)
        editor.text("item", "[[memo: 切り替え前")
        self.team.toggle(False)
        self.team.publish("editor", "AIメモ", None, "OFF中の投稿")
        self.team.command("/decide この判断はメモだけに保存")
        self.team.toggle(True)
        editor.text("item", "に作り始めた投稿]]")
        self.assertEqual(len(review.inbox), 0)
        self.assertEqual(self.book.record.call_count, 2)

    async def test_failed_in_flight_delivery_does_not_restore_after_off(self):
        editor = self.team.members["editor"]
        editor.active = True
        self.team.publish("review", "AIメモ", "editor", "作業箇所を確認")
        notes = editor.take()
        started, reject = asyncio.Event(), asyncio.Event()

        async def fail(_text):
            started.set()
            await reject.wait()
            raise ProtocolError("ターン終了")

        editor.agent.steer = fail
        steering = asyncio.create_task(editor.steer(notes, self.team.generation, 0))
        await asyncio.wait_for(started.wait(), 1)
        self.team.toggle(False)
        self.team.toggle(True)
        reject.set()
        await asyncio.wait_for(steering, 1)
        self.assertFalse(editor.inbox)

    async def test_user_decision_preempts_full_note_queue_and_normal_turn_budget(self):
        extra = self.team.members["extra"]
        extra.active = True
        extra.used = NOTES_PER_TURN
        for number in range(15):
            self.team.publish("editor", "AIメモ", "extra", f"観測 {number}")
        self.team.command("/decide 既存形式を維持する")
        self.assertEqual([note.text for note in extra.take()], ["既存形式を維持する"])
        self.assertEqual(extra.take(), [])
        self.team.command("/decide 一部だけ先に直す")
        extra.agent.prompt = AsyncMock()
        await extra.work("テストを確認")
        self.assertIn("一部だけ先に直す", extra.agent.prompt.await_args.args[0])
        self.assertFalse(extra.agent.can_steer)

    async def test_each_author_can_share_the_same_opinion(self):
        for author in ("editor", "review", "design", "editor"):
            self.team.publish(author, "AIメモ", None, "同じ意見")
        self.assertEqual([call.args[0].author for call in self.book.record.call_args_list],
                         ["editor", "review", "design"])

    async def test_public_reply_fallback_excludes_activity(self):
        editor = self.team.members["editor"]

        async def reply(_):
            editor.emit("activity", ("ツール結果", "[[memo: 内部ログ]]"))
            editor.emit("final_text", ("answer", "既存形式で問題ありません"))

        editor.agent.prompt = reply
        await editor.work("確認")
        self.book.record.assert_called_once()
        note = self.book.record.call_args.args[0]
        self.assertEqual(note.kind, "応答抜粋")
        self.assertEqual(note.text, "既存形式で問題ありません")

    async def test_steered_reply_can_arrive_after_primary_acknowledgement(self):
        review = self.team.members["review"]
        primary = asyncio.Event()

        async def acknowledge(_):
            review.steer_idle.clear()
            primary.set()

        review.agent.prompt = acknowledge
        work = asyncio.create_task(review.work("確認"))
        try:
            await asyncio.wait_for(primary.wait(), 1)
            self.assertTrue(review.active)
            review.emit("text", ("response", "[[memo: 追加情報を反映しました]]"))
            review.steer_idle.set()
            await asyncio.wait_for(work, 1)
            self.book.record.assert_called_once()
        finally:
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)

class StatusAndResume(unittest.TestCase):
    def test_only_reported_quota_windows_are_shown(self):
        self.assertEqual(codex_quota({"rateLimits": {
            "primary": {"windowDurationMins": 300, "usedPercent": 0},
            "secondary": {"windowDurationMins": 10080, "usedPercent": 80},
        }}), {"5h": 0, "週": 80})
        self.assertEqual(claude_quota({"rateLimitType": "seven_day", "utilization": 0.75,
                                      "unifiedWindows": {"five_hour": {"utilization": 0.25}}}),
                         {"5h": 25, "週": 75})
        self.assertEqual(agy_quota([{"name": "Gemini Models", "buckets": [
            {"window": "weekly", "remaining_fraction": 0.5},
        ]}], "gemini-test"), {"週": 50})

    def test_latest_resume_keeps_the_notebook_project_and_session_id(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            cwd = Path(folder)
            with patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                first = Workspace(cwd)
                first.begin([("editor", Codex, ["codex", "app-server"])], True)
                first.remember("editor", "session", "first-thread")
                both = [Workspace(cwd, resume=None), Workspace(None, resume=first.notebook)]
                for restored in both:
                    self.assertEqual(restored.cwd, cwd)
                    self.assertEqual(restored.notebook, first.notebook)
                    self.assertEqual(restored.data["participants"]["editor"]["session"], "first-thread")
                    self.assertTrue(restored.data["share"])
                with self.assertRaises(ValueError):
                    Workspace(Path("/tmp"), resume=first.notebook)

    def test_wrap_respects_japanese_cell_width(self):
        self.assertEqual(list(wrap("A共有メモ", 5)), ["A共有", "メモ"])


if __name__ == "__main__":
    unittest.main()

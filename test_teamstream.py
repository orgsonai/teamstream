import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from agents import Acp, Agy, Claude, Codex, ProtocolError
from chat_history import ChatHistory, PROMPT_PREAMBLE, recover_messages
from quotas import agy_quota, claude_quota, codex_quota
from questions import parse_questions
from terminal import Display, visible, wrap, wrap_model
from teamstream import NOTES_PER_TURN, Notebook, Team, claude_flags, model_overrides, participants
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

    async def test_plain_input_requests_work_and_note_does_not_start_a_turn(self):
        instruction = "プロジェクトの確認お願いします"
        self.team.command(instruction)
        for member in self.team.members.values():
            self.assertEqual(member.prompts.get_nowait(), instruction)
        self.book.record.assert_not_called()

        self.team.command("/note 確認範囲は設定だけ")
        self.assertEqual(self.book.record.call_args.args[0].text, "確認範囲は設定だけ")
        self.assertTrue(all(member.prompts.empty() for member in self.team.members.values()))

    async def test_finished_public_text_and_instruction_are_saved_outside_the_notebook(self):
        history = ChatHistory(self.path / "memo.md")
        self.team.history = history
        self.team.command("@editor 次を確認してください")
        editor = self.team.members["editor"]
        editor.active = True
        editor.emit("text", ("answer", "確認"))
        editor.emit("activity", ("ツール結果", "一時出力"))
        self.team.toggle(False)
        editor.emit("text", ("answer", "しました"))
        editor.boundary()
        messages = list(ChatHistory(self.path / "memo.md").recent())
        self.assertEqual([message.text for message in messages], ["次を確認してください", "確認しました"])
        self.assertEqual(messages[0].targets, ("editor",))
        self.book.record.assert_not_called()

    async def test_spinner_marks_work_and_stops_for_approval_or_idle(self):
        member = self.team.members["editor"]
        member.ready = member.active = True
        self.assertTrue(member.status("|").startswith("| [editor"))
        self.assertTrue(member.status("/").startswith("/ [editor"))
        self.assertIn("作業中", member.status())

        self.team.approval(member, "確認待ち", Mock())
        self.assertTrue(member.status("|").startswith("  [editor"))
        self.assertIn("承認待ち #1", member.status())
        self.team.remove_interactions(member)
        member.active = False
        self.assertEqual(member.status("|"), member.status("/"))

    async def test_pending_approval_can_be_redisplayed_and_answered(self):
        design = self.team.members["design"]
        respond = Mock()
        self.team.approval(design, "承認対象の操作", respond, "request-a", "Bash")
        self.team.approval(design, "重複", respond, "request-a", "Bash")
        self.assertEqual(self.team.approval_banner(), (
            "承認待ち #1 design Bash", "/allow 1  /deny 1  /approvals",
        ))
        with patch("teamstream.show") as display:
            self.team.command("/approvals")
            self.assertIn("承認対象の操作", display.call_args.args[0])
        self.team.command("/allow #")
        respond.assert_not_called()
        self.team.command("/allow")
        respond.assert_called_once_with(True)
        self.assertEqual(self.team.approval_banner(), ())

    async def test_multiple_approvals_require_a_number_and_cancel_individually(self):
        design = self.team.members["design"]
        first, second = Mock(), Mock()
        self.team.approval(design, "操作A", first, "req-1")
        self.team.approval(design, "操作B", second, "req-2")
        self.team.command("/allow")
        first.assert_not_called()
        second.assert_not_called()
        design.emit("interaction_cancel", "req-1")
        self.assertIn("#2", self.team.approval_banner()[0])
        self.team.command("/deny 2")
        second.assert_called_once_with(False)

    async def test_claude_questions_reply_to_the_same_turn_without_approvals(self):
        claude = self.team.members["design"]
        claude.agent.write = Mock()
        content = [
            {"question": "色は？", "options": [{"label": "青"}, {"label": "緑"}]},
            {"question": "項目は？", "multiSelect": True, "options": [{"label": "A"}, {"label": "B"}]},
        ]
        claude.agent.control_request({
            "request_id": "tool-1", "request": {
                "subtype": "can_use_tool", "tool_name": "AskUserQuestion", "input": {"questions": content},
            },
        })
        self.assertFalse(self.team.approvals)
        self.assertIn("Shift+左", self.team.question_banner()[0])
        self.team.command("/answer 1 2")
        claude.agent.write.assert_not_called()
        self.team.command("/answer 1 1,2")
        self.assertFalse(self.team.questions)
        response = claude.agent.write.call_args.args[0]["response"]
        self.assertEqual(response["request_id"], "tool-1")
        self.assertEqual(response["response"]["updatedInput"]["answers"], {"色は？": "緑", "項目は？": "A, B"})
        self.assertTrue(all(member.prompts.empty() for member in self.team.members.values()))

    async def test_question_cancel_does_not_submit_an_answer(self):
        editor = self.team.members["editor"]
        respond = Mock()
        questions = parse_questions([{"id": "lang", "question": "言語は？"}], "id")
        self.team.add_question(editor, questions, respond, "question-2")
        editor.emit("interaction_cancel", "question-2")
        self.team.command("/answer 1 Python")
        respond.assert_not_called()
        self.assertFalse(self.team.questions)

    async def test_context_uses_current_window_and_not_cumulative_totals(self):
        editor, review, design, _ = self.team.members.values()
        editor.agent.thread = "t"
        editor.agent.notification("thread/tokenUsage/updated", {
            "threadId": "t", "tokenUsage": {
                "last": {"totalTokens": 82300}, "total": {"totalTokens": 950000}, "modelContextWindow": 200000,
            },
        })
        self.assertIn("Ctx 82.3k/200k", editor.status("|"))
        self.assertIn("Ctx 82,300/200,000", editor.status())
        review.agent.session = "a"
        review.agent.notification("session/update", {
            "sessionId": "a", "update": {"sessionUpdate": "usage_update", "used": 1200, "size": 1000000},
        })
        self.assertIn("Ctx 1.2k/1M", review.status("|"))
        design.agent.receive({"type": "assistant", "message": {
            "model": "sonnet", "usage": {"input_tokens": 1000, "cache_read_input_tokens": 6000,
                                        "cache_creation_input_tokens": 100, "output_tokens": 300},
        }})
        design.agent.receive({"type": "result", "subtype": "success", "modelUsage": {
            "sonnet": {"contextWindow": 200000, "inputTokens": 999999},
        }})
        self.assertIn("Ctx 7.4k/200k", design.status("|"))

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
                sys.executable, "-B", str(cli), "_claude_hook", str(self.socket), design.hook_id,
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

    async def test_kick_stops_just_that_agent_and_discards_approvals(self):
        editor, review, *_ = self.team.members.values()
        working = asyncio.Event()

        async def prompt(_text):
            working.set()
            await asyncio.Future()

        editor.agent.open = review.agent.open = AsyncMock()
        editor.agent.close = AsyncMock()
        review.agent.close = AsyncMock()
        review.agent.prompt = prompt
        self.team.start_member(editor)
        self.team.start_member(review)
        self.addAsyncCleanup(self.team.close)
        self.team.command("@review 修正案を確認")
        await asyncio.wait_for(working.wait(), 1)
        self.team.approval(review, "確認待ち", Mock())
        task = self.team.member_tasks["review"]
        self.team.command("/kick review")
        self.assertNotIn("review", self.team.members)
        self.assertFalse(self.team.approvals)
        review.emit("text", ("stale", "[[memo: 終了直前の出力]]"))
        self.book.record.assert_not_called()
        await asyncio.gather(task, return_exceptions=True)
        review.agent.close.assert_awaited_once()
        self.assertTrue(editor.ready)
        editor.agent.close.assert_not_called()

    async def test_join_gets_recent_public_notes_and_persists_empty_roster(self):
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.path)}):
            workspace = Workspace(self.path)
            workspace.begin([], True)
            workspace.notebook.touch()
            team = Team(self.path, self.book, True, [], self.socket, workspace)
            self.addAsyncCleanup(team.close)
            team.command("/decide 既存形式を維持")
            with patch.object(Claude, "open", new_callable=AsyncMock):
                team.command("/join reviewer=claude sonnet")
                reviewer = team.members["reviewer"]
                self.assertEqual(reviewer.agent.requested_model, "sonnet")
                self.assertIn("既存形式を維持", [note.text for note in reviewer.inbox])
                team.command("/kick reviewer")
            resumed = Workspace(self.path, resume=None)
            args = SimpleNamespace(agent=[], all=False, acp=[])
            self.assertEqual(participants(args, resumed, {}), [])
            self.assertEqual(resumed.data["participants"]["reviewer"]["requested_model"], "sonnet")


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
                first.notebook.touch()
                first.remember("editor", "session", "first-thread")
                both = [Workspace(cwd, resume=None), Workspace(None, resume=first.notebook)]
                for restored in both:
                    self.assertEqual(restored.cwd, cwd)
                    self.assertEqual(restored.notebook, first.notebook)
                    self.assertEqual(restored.data["participants"]["editor"]["session"], "first-thread")
                    self.assertTrue(restored.data["share"])
                with self.assertRaises(ValueError):
                    Workspace(Path("/tmp"), resume=first.notebook)

    def test_resume_can_find_previous_notebook_after_stale_latest_pointer(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            path = Path(folder)
            with patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                first = Workspace(path)
                first.begin([], True)
                first.notebook.touch()
                first.latest.write_text('{"notebook":"/tmp/missing-teamstream-memo.md"}')
                self.assertEqual(Workspace(path, resume=None).notebook, first.notebook)

    def test_resume_keeps_legacy_notes_after_many_restarts(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            path = Path(folder)
            memo = path / "legacy.md"
            memo.write_text("# Teamstream 共有メモ\n\n- 11:00:00 [利用者 / メモ] 最初のメモ\n"
                            + "\n再開 2026-01-01\n" * 30, encoding="utf-8")
            with patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                workspace = Workspace(path, resume=memo)
                self.assertTrue(workspace.legacy)
                notebook = Notebook(memo, resume=True)
                try:
                    self.assertEqual(list(notebook.recent), ["11:00:00 [利用者 / メモ] 最初のメモ"])
                finally:
                    notebook.file.close()

    def test_legacy_provider_history_only_imports_user_requests_and_public_replies(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            root = Path(folder)
            codex = root / "sessions" / "rollout-on-codex-session.jsonl"
            claude = root / "projects" / "workspace" / "claude-session.jsonl"
            codex.parent.mkdir(parents=True)
            claude.parent.mkdir(parents=True)
            codex.write_text("\n".join(json.dumps({
                "timestamp": f"2026-01-01T10:00:0{number}Z", "type": "response_item",
                "payload": {"type": "message", "role": role, "content": content},
            }) for number, (role, content) in enumerate([
                ("developer", [{"type": "input_text", "text": "内部の指示"}]),
                ("user", [{"type": "input_text", "text": "<environment_context>ignored"},
                          {"type": "input_text", "text": PROMPT_PREAMBLE + "\n設定\n\n利用者の依頼"}]),
                ("assistant", [{"type": "output_text", "text": "Codexの公開応答"}]),
            ])), encoding="utf-8")
            claude.write_text("\n".join(json.dumps({
                "timestamp": f"2026-01-01T10:01:0{number}Z", "type": "assistant",
                "message": {"model": "sonnet", "content": [content]},
            }) for number, content in enumerate([
                {"type": "thinking", "text": "内部推論"},
                {"type": "tool_use", "name": "Read"},
                {"type": "text", "text": "Claudeの公開応答"},
            ])), encoding="utf-8")
            with patch.dict(os.environ, {"CODEX_HOME": folder, "CLAUDE_CONFIG_DIR": folder}):
                restored = recover_messages({
                    "editor": {"type": "codex", "session": "codex-session"},
                    "design": {"type": "claude", "session": "claude-session"},
                })
            self.assertEqual([item.text for item in restored], [
                "利用者の依頼", "Codexの公開応答", "Claudeの公開応答",
            ])

    def test_wrap_respects_japanese_cell_width(self):
        self.assertEqual(list(wrap("A共有メモ", 5)), ["A共有", "メモ"])

    def test_status_text_removes_escape_sequences(self):
        self.assertEqual(visible("\x1b[2m時刻\x1b[0m \x1b[31mERROR\x1b[0m"), "時刻 ERROR")

    def test_model_color_only_covers_the_header_model_even_on_wrapped_rows(self):
        model = "claude-sonnet"
        text = f"時刻 [claude · {model}] 本文にも {model}\nコード本文"
        for width in (12, 48):
            lines = list(wrap_model(text, width, 2, model))
            colored = [line[start:end] for line, span in lines if span is not None
                       for start, end, _ in [span]]
            self.assertEqual("".join(colored), model)

    def test_screen_highlights_only_the_model_cells(self):
        screen = Mock()
        curses = Mock()
        curses.color_pair.return_value = 128
        display = Display(screen, curses)
        (text, highlight), = wrap_model("[claude · sonnet] 文章", 50, 2, "sonnet")
        display.draw(0, text, highlight)
        self.assertEqual([call.args for call in screen.addstr.call_args_list], [
            (0, 0, "[claude · sonnet] 文章", 0),
            (0, 10, "sonnet", 128),
        ])

    def test_approval_actions_stay_below_scrolling_output(self):
        screen = Mock()
        screen.getmaxyx.return_value = (16, 42)
        curses = Mock()
        curses.has_colors.return_value = False
        display = Display(screen, curses)
        for number in range(30):
            display.write(f"作業ログ {number}")
        display.scroll(10)
        display.paint(
            [("共有 ON", 0, None), ("[claude · sonnet] 承認待ち #2", 2, "sonnet")],
            "", 0, ("承認待ち #2 claude Bash", "/allow 2  /deny 2  /approvals"),
        )
        rows = {text: row for row, column, text, _ in (call.args for call in screen.addstr.call_args_list)
                if column == 0}
        self.assertGreater(rows["承認待ち #2 claude Bash"],
                           max(row for text, row in rows.items() if text.startswith("作業ログ")))
        self.assertEqual(rows["/allow 2  /deny 2  /approvals"] + 1, rows["> "])

    def test_scrolling_holds_the_view_during_streaming(self):
        curses = Mock()
        curses.has_colors.return_value = False
        display = Display(Mock(), curses)
        for number in range(1, 11):
            display.write(f"line {number}")
        display.delta("editor", "reply", "[editor]", "first", 0, kind="message")
        display.scroll(3)
        expected = [(f"line {i}", None, False) for i in range(8, 11)]
        self.assertEqual(list(display.log_window(40, 3)), expected)

        display.delta("editor", "reply", "[editor]", "\nsecond\nthird", 0, kind="message")
        display.write("latest")
        self.assertEqual(list(display.log_window(40, 3)), expected)

        display.scroll(-100)
        self.assertEqual([line for line, _, _ in display.log_window(40, 3)], ["third", "", "latest"])
        display.write("new latest")
        self.assertEqual(list(display.log_window(40, 3))[-1], ("new latest", None, False))

    def test_chat_has_turn_headings_and_keeps_tool_logs_in_full_view(self):
        curses = Mock()
        curses.has_colors.return_value = False
        display = Display(Mock(), curses)
        display.write("ツールの出力", kind="activity")
        display.write("既存の形式を維持", kind="note", heading="[利用者 / 判断]")
        display.delta("editor", "reply", "[editor · sonnet] 返信",
                      "## 結果\n本文\n\n~~~python\n# コメント\n~~~", 2, "sonnet", "message")
        rows = list(display.log_window(50, 20))
        self.assertEqual([line for line, _, _ in rows], [
            "[利用者 / 判断]", "既存の形式を維持", "", "[editor · sonnet] 返信", "結果", "本文", "",
            "~~~python", "# コメント", "~~~", "",
        ])
        self.assertTrue(rows[0][2] and rows[3][2] and rows[4][2])
        self.assertFalse(rows[8][2])
        self.assertEqual(rows[3][1], (10, 16, 2))
        display.set_view("all")
        self.assertEqual(next(display.log_window(50, 20))[0], "ツールの出力")


class LaunchSelection(unittest.TestCase):
    def test_claude_defaults_to_native_auto(self):
        socket = Path("/tmp/hook.sock")
        flags = claude_flags(socket, "test")
        self.assertEqual(flags[flags.index("--permission-mode") + 1], "auto")
        self.assertNotIn("--permission-mode", claude_flags(socket, "test", auto=False))

    def test_terminal_picker_only_adds_selected_providers(self):
        workspace = SimpleNamespace(data={"participants": {}}, resume=False, cwd=Path("/tmp"))
        args = SimpleNamespace(agent=[], all=False, acp=[])
        models = {}
        with patch("teamstream.sys.stdin.isatty", return_value=True), \
                patch("teamstream.sys.stdout.isatty", return_value=True), \
                patch("builtins.input", side_effect=["2 3", "sonnet", ""]), patch("builtins.print"):
            chosen = participants(args, workspace, models)
        self.assertEqual([name for name, _, _ in chosen], ["claude", "agy"])
        self.assertEqual(models, {"claude": "sonnet"})

    def test_launch_and_resume_keep_explicit_participants_and_models(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            cwd = Path(folder)
            with patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                first = Workspace(cwd)
                first.begin([("claude", Claude, ["claude"]), ("codex", Codex, ["codex"])], True)
                first.notebook.touch()
                first.remember("codex", "session", "codex-thread")
                args = SimpleNamespace(agent=["claude"], all=False, acp=[])
                requested = model_overrides(["claude=sonnet"])
                first.begin(participants(args, first, requested), True, requested)
                resumed = Workspace(cwd, resume=None)
                args.agent = []
                self.assertEqual([name for name, _, _ in participants(args, resumed, {})], ["claude"])
                self.assertEqual(resumed.data["participants"]["claude"]["requested_model"], "sonnet")
                self.assertEqual(resumed.data["participants"]["codex"]["session"], "codex-thread")

    def test_model_argument_requires_a_selected_name(self):
        workspace = SimpleNamespace(data={"participants": {}}, resume=False, cwd=Path("/tmp"))
        args = SimpleNamespace(agent=["review=claude"], all=False, acp=[])
        with self.assertRaisesRegex(ValueError, "claude"):
            participants(args, workspace, model_overrides(["claude=opus"]))


class ModelSelection(unittest.IsolatedAsyncioTestCase):
    async def test_codex_model_is_passed_on_thread_resume(self):
        agent = Codex([], Path("/tmp"), Mock())
        agent.previous_session = "saved"
        agent.requested_model = "chosen-model"
        agent.write = Mock()
        agent.request = AsyncMock(side_effect=[{}, {"thread": {"id": "saved"}, "model": "chosen-model"}])
        await agent.initialize()
        agent.request.assert_awaited_with("thread/resume", {
            "cwd": "/tmp", "threadId": "saved", "model": "chosen-model",
        }, timeout=30)

    async def test_agy_model_variant_is_passed_to_acp(self):
        agent = Agy([], Path("/tmp"), Mock())
        agent.requested_model = "example-low"
        agent.request = AsyncMock(side_effect=[
            {"protocolVersion": 1},
            {"sessionId": "test", "models": {"availableModels": [{"modelId": "example-low"}]}},
            {},
        ])
        await agent.initialize()
        agent.request.assert_awaited_with("session/set_model", {
            "sessionId": "test", "modelId": "example-low",
        }, timeout=15)
        agent.emit.assert_called_with("model", "example-low")

    async def test_standard_acp_can_select_from_a_group(self):
        agent = Acp([], Path("/tmp"), Mock())
        agent.requested_model = "example"
        agent.session = "test"
        agent.request = AsyncMock(return_value={"configOptions": [
            {"category": "model", "id": "activeModel", "currentValue": "example"},
        ]})
        await agent.select_model({"configOptions": [{
            "category": "model", "id": "activeModel", "currentValue": "old",
            "options": [{"group": "Provider", "options": [{"value": "example"}]}],
        }]})
        agent.request.assert_awaited_with("session/set_config_option", {
            "sessionId": "test", "configId": "activeModel", "value": "example",
        }, timeout=15)


if __name__ == "__main__":
    unittest.main()

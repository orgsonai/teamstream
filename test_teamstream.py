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

from agents import Acp, Agy, Claude, Codex, ProtocolError, TurnInterrupted
from chat_history import ChatHistory, Message, PROMPT_PREAMBLE, TEAM_RULES_CONTEXT, recover_messages, user_text
from console_input import InputRecall, MentionCompletion
from native_terminal import Key
from quotas import agy_quota, claude_quota, codex_quota
from questions import parse_questions, text_questions
from terminal import Display, Line, editor_rows, visible, wrap, wrap_model
from teamstream import (
    COMPACT, NOTES_PER_TURN, Notebook, Team, claude_flags, model_overrides, participants, screen_console, show,
)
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

    async def test_plain_input_with_one_ai_requests_work_and_note_does_not_start_a_turn(self):
        editor = self.team.members["editor"]
        self.team.members = {editor.name: editor}
        instruction = "プロジェクトの確認お願いします"
        self.team.command(instruction)
        self.assertEqual(editor.prompts.popleft(), instruction)
        self.book.record.assert_not_called()

        self.team.command("/note 確認範囲は設定だけ")
        self.assertEqual(self.book.record.call_args.args[0].text, "確認範囲は設定だけ")
        self.assertFalse(editor.prompts)

    def connect(self, name, prompt, *, close=None):
        member = self.team.members[name]
        member.agent.open = AsyncMock()
        member.agent.close = AsyncMock(side_effect=close)
        member.agent.prompt = AsyncMock(side_effect=prompt)
        self.team.start_member(member)
        self.addAsyncCleanup(self.team.close)
        return member

    async def test_addressed_memo_starts_an_idle_agent_once_and_leaves_its_report_passive(self):
        sending = asyncio.Event()
        release = asyncio.Event()
        completed = asyncio.Event()

        async def delegate(_):
            for chunk in ("```\n[[memo @editor: 書式例]]\n```\n", "[[memo @editor: 二本指の\n",
                          "調査をお願いします]", "]\n[[memo @editor: 二本指の 調査をお願いします]]"):
                design.emit("text", ("reply", chunk))
            sending.set()
            await release.wait()

        async def investigate(prompt):
            self.assertIn("参加者 @design", prompt)
            self.assertIn("二本指の 調査をお願いします", prompt)
            editor.emit("final_text", ("result", "[[memo @design: 調査結果]]"))
            completed.set()

        design = self.connect("design", delegate)
        editor = self.connect("editor", investigate)
        self.team.command("@design editor に原因を調べてもらってください")
        await asyncio.wait_for(sending.wait(), 1)
        self.assertEqual(len(editor.prompts), 1)
        editor.agent.prompt.assert_not_awaited()
        release.set()
        await asyncio.wait_for(completed.wait(), 1)
        design.agent.prompt.assert_awaited_once()
        editor.agent.prompt.assert_awaited_once()
        self.assertEqual([call.args[0].kind for call in self.book.record.call_args_list], ["AI依頼", "AIメモ"])
        self.assertEqual(design.inbox[-1].text, "調査結果")

    async def test_disabling_sharing_cancels_queued_ai_work_and_keeps_user_work(self):
        sending = asyncio.Event()
        release = asyncio.Event()
        invoked = asyncio.Event()

        async def delegate(_):
            design.emit("final_text", ("reply", "[[memo @editor: 調査してください]]"))
            sending.set()
            await release.wait()

        async def investigate(prompt):
            self.assertIn("利用者の別の依頼", prompt)
            invoked.set()

        design = self.connect("design", delegate)
        editor = self.connect("editor", investigate)
        self.team.command("@design 代理で依頼してください")
        await asyncio.wait_for(sending.wait(), 1)
        self.team.command("@editor 利用者の別の依頼")
        self.team.command("/share off")
        self.team.command("/share on")
        self.assertEqual(list(editor.prompts), ["利用者の別の依頼"])
        release.set()
        await asyncio.wait_for(invoked.wait(), 1)
        editor.agent.prompt.assert_awaited_once()

    async def test_user_priority_interrupts_the_target_and_leaves_pending_requests(self):
        started, interrupted, finished = (asyncio.Event() for _ in range(3))
        calls = []

        async def prompt(text):
            calls.append(text.split("\n\n")[-1])
            if len(calls) == 1:
                started.set()
                await interrupted.wait()
                raise TurnInterrupted()
            if len(calls) == 3:
                finished.set()

        async def interrupt():
            interrupted.set()
            return True

        editor = self.connect("editor", prompt)
        editor.agent.interrupt = AsyncMock(side_effect=interrupt)
        self.team.command("@editor 実行中の依頼")
        await asyncio.wait_for(started.wait(), 1)
        self.team.command("@editor 先に保留した依頼")
        self.team.command("/interrupt @editor 至急の依頼")
        await asyncio.wait_for(finished.wait(), 1)
        editor.agent.interrupt.assert_awaited_once()
        self.assertEqual(calls, ["実行中の依頼", "至急の依頼", "先に保留した依頼"])

    async def test_user_priority_passes_a_request_already_waiting_for_the_workspace(self):
        held, release, finished = (asyncio.Event() for _ in range(3))
        calls = []

        async def hold(_):
            held.set()
            await release.wait()

        async def prompt(text):
            calls.append(text.split("\n\n")[-1])
            if len(calls) == 2:
                finished.set()

        self.connect("design", hold)
        editor = self.connect("editor", prompt)
        self.team.command("@design 作業先を使用中")
        await asyncio.wait_for(held.wait(), 1)
        self.team.command("@editor 先に保留した依頼")
        await asyncio.sleep(0)
        self.assertTrue(editor.waiting_for_workspace)
        self.team.command("/interrupt @editor 至急の依頼")
        release.set()
        await asyncio.wait_for(finished.wait(), 1)
        self.assertEqual(calls, ["至急の依頼", "先に保留した依頼"])

    async def test_teamwork_passes_plan_to_reviewers_and_both_opinions_to_the_owner(self):
        calls = []
        self.team.enabled = False
        self.team.members.pop("extra")

        def reply_as(name, *replies):
            answers = iter(replies)

            async def prompt(text):
                calls.append((name, text))
                self.team.members[name].emit("final_text", ("reply", next(answers)))

            return prompt

        self.connect("design", reply_as("design", "互換レイヤーを使う計画", "レビューを反映して完了"))
        self.connect("editor", reply_as("editor", "旧設定の読み込みを確認"))
        self.connect("review", reply_as("review", "新しい設定の手順を更新"))

        self.team.command("/team @design 設定を変更してください")
        await asyncio.wait_for(self.team.teamwork_task, 1)

        self.assertEqual([name for name, _ in calls], ["design", "editor", "review", "design"])
        for _, prompt in calls[1:3]:
            self.assertIn("担当 @design の計画\n互換レイヤーを使う計画", prompt)
            self.assertIn("読み取りのみ", prompt)
        self.assertIn("@editor のレビュー\n旧設定の読み込みを確認", calls[-1][1])
        self.assertIn("@review のレビュー\n新しい設定の手順を更新", calls[-1][1])
        self.assertIn("設定を変更してください", calls[-1][1])
        self.assertIsNone(self.team.teamwork_task)

    async def test_teamwork_waits_for_a_text_question_and_continues_with_the_answer(self):
        self.team.enabled = False
        self.team.members = {name: self.team.members[name] for name in ("editor", "design")}
        question_shown = asyncio.Event()
        calls = []

        async def edit(prompt):
            calls.append(prompt)
            text = ["[[question: 旧設定を残しますか？]]", "旧設定を残す計画", "完了しました"][len(calls) - 1]
            editor.emit("final_text", ("reply", text))
            question_shown.set()

        async def review(prompt):
            design.emit("final_text", ("reply", "旧形式の読込を確認してください"))

        editor = self.connect("editor", edit)
        design = self.connect("design", review)
        self.team.command("設定の変更をお願いします")
        task = self.team.teamwork_task
        await asyncio.wait_for(question_shown.wait(), 1)
        self.assertEqual(len(self.team.questions), 1)
        design.agent.prompt.assert_not_called()
        self.team.command("/decide 既存ユーザーの移行は行わない")
        self.team.command("/answer 1 残してください")
        await asyncio.wait_for(task, 1)

        self.assertIn("回答 残してください", calls[1])
        self.assertIn("既存ユーザーの移行は行わない", calls[1])
        self.assertIn("旧設定を残す計画", design.agent.prompt.call_args.args[0])
        self.assertIn("旧形式の読込を確認してください", calls[-1])

    async def test_teamwork_does_not_implement_when_reviews_fail(self):
        self.team.members = {name: self.team.members[name] for name in ("editor", "design")}

        async def plan(_):
            editor.emit("final_text", ("reply", "設定を維持する計画"))

        async def review(_):
            raise ProtocolError("レビューを続けられません")

        editor = self.connect("editor", plan)
        self.connect("design", review)
        self.team.command("/all 変更を相談してください")
        await asyncio.wait_for(self.team.teamwork_task, 1)
        editor.agent.prompt.assert_awaited_once()

    async def test_direct_work_waits_until_a_kicked_agent_finishes_closing(self):
        entered = asyncio.Event()
        closing = asyncio.Event()
        closed = asyncio.Event()
        next_started = asyncio.Event()

        async def first(_):
            entered.set()
            await asyncio.Future()

        async def close():
            closing.set()
            await closed.wait()

        async def second(_):
            next_started.set()

        self.connect("editor", first, close=close)
        self.connect("design", second)
        try:
            self.team.command("@editor 一つ目の変更")
            await asyncio.wait_for(entered.wait(), 1)
            self.team.command("@design 二つ目の変更")
            await asyncio.sleep(0)
            self.assertIn("作業順待ち", self.team.members["design"].status())
            self.team.kick("editor")
            await asyncio.wait_for(closing.wait(), 1)
            self.assertFalse(next_started.is_set())
        finally:
            closed.set()
        await asyncio.wait_for(next_started.wait(), 1)

    async def test_requests_sent_during_teamwork_are_delivered_after_that_job(self):
        self.team.members = {name: self.team.members[name] for name in ("editor", "design")}
        planned = asyncio.Event()
        release = asyncio.Event()
        continued = asyncio.Event()

        async def edit(prompt):
            if "実装担当として、目的" in prompt:
                planned.set()
                await release.wait()
            editor.emit("final_text", ("reply", "作業結果"))

        async def review(prompt):
            if "別の依頼" in prompt:
                continued.set()
            reviewer.emit("final_text", ("reply", "レビュー結果"))

        editor = self.connect("editor", edit)
        reviewer = self.connect("design", review)
        self.team.command("最初の依頼")
        await asyncio.wait_for(planned.wait(), 1)
        self.team.command("@design 作業中に送った別の依頼")
        self.assertEqual(len(self.team.deferred), 1)
        self.assertFalse(continued.is_set())
        release.set()
        await asyncio.wait_for(continued.wait(), 1)
        self.assertFalse(self.team.deferred)

    async def test_parallel_scopes_overlap_only_when_paths_are_disjoint_and_stop_all_clears_the_queue(self):
        concurrent = {name: asyncio.Event() for name in ("editor", "design", "review")}
        ended = asyncio.Event()

        def hold(name):
            async def prompt(_):
                concurrent[name].set()
                await ended.wait()
                raise TurnInterrupted()
            return prompt

        for name in concurrent:
            member = self.connect(name, hold(name))
            member.agent.interrupt = AsyncMock(return_value=True)
        self.team.command("/parallel @editor src -- 作業1")
        self.team.command("/parallel @design tests -- 作業2")
        self.team.command("/parallel @review src/settings.py -- 作業3")
        await asyncio.wait_for(asyncio.gather(concurrent["editor"].wait(), concurrent["design"].wait()), 1)
        self.assertFalse(concurrent["review"].is_set())
        self.team.stop_all()
        await self.team.members["editor"].stop_task
        await self.team.members["design"].stop_task
        self.team.members["editor"].agent.interrupt.assert_awaited_once()
        self.team.members["design"].agent.interrupt.assert_awaited_once()
        self.team.members["review"].agent.interrupt.assert_not_called()
        ended.set()
        await asyncio.sleep(0)
        self.assertFalse(concurrent["review"].is_set())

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
        self.assertIn("Shift+左", self.team.question_banner()[-1])
        self.team.command("/answer 1 2")
        claude.agent.write.assert_not_called()
        self.team.command("/answer 1 1,2")
        self.assertFalse(self.team.questions)
        response = claude.agent.write.call_args.args[0]["response"]
        self.assertEqual(response["request_id"], "tool-1")
        self.assertEqual(response["response"]["updatedInput"]["answers"], {"色は？": "緑", "項目は？": "A, B"})
        self.assertFalse(any(member.prompts for member in self.team.members.values()))

    async def test_question_cancel_does_not_submit_an_answer(self):
        editor = self.team.members["editor"]
        respond = Mock()
        questions = parse_questions([{"id": "lang", "question": "言語は？"}], "id")
        self.team.add_question(editor, questions, respond, "question-2")
        editor.emit("interaction_cancel", "question-2")
        self.team.command("/answer 1 Python")
        respond.assert_not_called()
        self.assertFalse(self.team.questions)

    async def test_screen_keeps_a_draft_and_routes_an_answer_to_the_selected_ai(self):
        editor, claude = self.team.members["editor"], self.team.members["design"]
        first, second = Mock(), Mock()
        questions = parse_questions([{
            "id": "lang", "question": "言語は？", "options": [{"label": "Python"}, {"label": "Rust"}],
        }], "id")
        self.team.add_question(editor, questions, first, "editor-question")
        self.team.add_question(claude, questions, second, "claude-question")
        terminal = Mock()
        terminal.size.return_value = (16, 48)
        keys = ["下書き", "\r", Key.SHIFT_LEFT, Key.SHIFT_LEFT, "2", "\r"]
        terminal.read_key.side_effect = [value for key in keys for value in (key, None)] + [Key.EOF]
        with patch("teamstream.OUTPUT", Display(terminal)), patch("teamstream.show", wraps=show):
            await screen_console(self.team, SimpleNamespace())

        first.assert_not_called()
        second.assert_called_once_with({"lang": ["Rust"]})
        self.assertFalse(any(member.prompts for member in self.team.members.values()))
        overlays = [tuple(map(visible, call.args[1])) for call in terminal.update.call_args_list]
        self.assertTrue(any("チームへの依頼は /all" in "".join(panel) for panel in overlays))
        self.assertTrue(any("質問 #2 · design（1/1）" in panel and "回答> " in panel for panel in overlays))
        self.assertEqual(overlays[-1][-1], "依頼> 下書き")
        transcript = [visible(row) for call in terminal.update.call_args_list for row in call.args[0]]
        self.assertTrue(any("[利用者 → design] 回答" in row for row in transcript))

    async def test_shift_left_with_no_questions_cannot_send_an_instruction(self):
        terminal = Mock()
        terminal.size.return_value = (16, 48)
        terminal.read_key.side_effect = [Key.SHIFT_LEFT, None, "回答のつもり", "\r", None, Key.EOF]
        with patch("teamstream.OUTPUT", Display(terminal)):
            await screen_console(self.team, SimpleNamespace())

        self.assertFalse(any(member.prompts for member in self.team.members.values()))
        self.assertIn("回答待ちの質問はありません", [visible(row) for row in terminal.update.call_args.args[1]])

    async def test_shift_left_waits_for_questions_then_selects_multiple_choices(self):
        terminal = Mock()
        terminal.size.return_value = (22, 68)
        member = self.team.members["design"]
        respond = Mock()
        questions = parse_questions([{"id": "choices", "question": "どれを使いますか？", "multiSelect": True,
                                    "options": [{"label": "青"}, {"label": "緑"}, {"label": "赤"}]}], "id")
        keys = iter([Key.SHIFT_LEFT, None, "new", None, " ", Key.DOWN, Key.DOWN, " ", "\r", None, Key.EOF])

        def key():
            value = next(keys)
            if value == "new":
                self.team.add_question(member, questions, respond, "request")
                return None
            return value

        terminal.read_key.side_effect = key
        with patch("teamstream.OUTPUT", Display(terminal)), patch("teamstream.show", wraps=show):
            await screen_console(self.team, SimpleNamespace())
        respond.assert_called_once_with({"choices": ["青", "赤"]})

    async def test_shortcut_list_keeps_the_input_draft_even_in_history_view(self):
        terminal = Mock()
        terminal.size.return_value = (26, 70)
        terminal.read_key.side_effect = ["下書き", Key.F1, None, Key.EOF]
        display = Display(terminal)
        display.set_view("history")
        with patch("teamstream.OUTPUT", display), patch("teamstream.show", wraps=show):
            await screen_console(self.team, SimpleNamespace())
        transcript = [visible(row) for call in terminal.update.call_args_list for row in call.args[0]]
        self.assertIn("ショートカット一覧", transcript)
        self.assertTrue(any("F3" in row and "/thoughts" in row for row in transcript))
        self.assertEqual(terminal.update.call_args.args[1][-1], "依頼> 下書き")

    async def test_sharing_and_thoughts_shortcuts_toggle_independently(self):
        terminal = Mock()
        terminal.size.return_value = (26, 70)
        terminal.read_key.side_effect = ["\x0f", "\x19", None, Key.EOF]
        display = Display(terminal)
        with patch("teamstream.OUTPUT", display):
            await screen_console(self.team, SimpleNamespace())
            self.assertTrue(display.thoughts)
            self.assertFalse(self.team.enabled)
            self.team.command("/thoughts")
            self.assertFalse(display.thoughts)
            self.assertFalse(self.team.enabled)
            self.team.command("/share toggle")
            self.assertTrue(self.team.enabled)
            self.assertFalse(display.thoughts)

    async def test_new_instruction_reports_when_a_question_blocks_the_target(self):
        claude = self.team.members["design"]
        claude.ready = claude.active = True
        questions = parse_questions([{"id": "scope", "question": "対象範囲は？"}], "id")
        self.team.add_question(claude, questions, Mock(), "claude-question")
        with patch("teamstream.show") as display:
            self.team.command("@design 確認してください")
        self.assertEqual(display.call_args.args[0], "依頼を保留 design（回答待ち #1）")
        self.assertIn("依頼保留 1件", claude.status("/"))
        self.assertEqual(claude.prompts.popleft(), "確認してください")

    async def test_secret_answers_stay_out_of_answer_history(self):
        self.team.history = ChatHistory(self.path / "memo.md")
        editor = self.team.members["editor"]
        questions = parse_questions([
            {"id": "ordinary", "question": "項目は？"},
            {"id": "hidden", "question": "非表示の項目は？", "isSecret": True},
        ], "id")
        respond = Mock()
        self.team.add_question(editor, questions, respond, "question")
        self.team.answer_question(1, "表示してよい値", from_panel=True)
        self.team.answer_question(1, "非表示の値", from_panel=True)
        self.assertEqual(respond.call_args.args[0]["hidden"], ["非表示の値"])
        self.assertNotIn("非表示の値", self.team.answer_history)
        self.assertEqual(self.team.history.recent()[0].text, "表示してよい値")

    async def test_project_rules_are_sent_to_all_providers_once_per_revision(self):
        self.team.command("/rules init")
        path = self.path / "TEAMSTREAM.md"
        self.assertIn("完了条件", path.read_text(encoding="utf-8"))
        path.write_text("担当範囲は設定のみ", encoding="utf-8")
        self.team.command("/rules init")
        self.team.toggle(False)
        for member in self.team.members.values():
            member.agent.prompt = AsyncMock()
            await member.work("初回の依頼")
            first = member.agent.prompt.call_args.args[0]
            self.assertIn(f"{TEAM_RULES_CONTEXT}\n", first)
            self.assertIn("担当範囲は設定のみ", first)
            self.assertEqual(user_text(first), "初回の依頼")
            await member.work("次の依頼")
            self.assertEqual(member.agent.prompt.call_args.args[0], "次の依頼")
        path.write_text("新しい共通ルール", encoding="utf-8")
        member = self.team.members["design"]
        await member.work("続けてください")
        self.assertIn("新しい共通ルール", member.agent.prompt.call_args.args[0])

    async def test_public_questions_survive_turn_completion_and_only_the_author_gets_the_answers(self):
        editor = self.team.members["editor"]
        public = ("決めてほしいこと（推奨は太字）\n\n"
                  "1. **CPU:** **x86_64** か aarch64 か。\n"
                  "2. **命令変換:** 初期は対象外にするか。\n\n次に進めます。")

        async def prompt(_):
            editor.emit("text", ("reply", public))

        editor.agent.prompt = prompt
        await editor.work("確認してください")
        self.assertIn("Shift+左", self.team.question_banner()[-1])
        self.team.answer_question(1, "x86_64\nまず手元で確認")
        self.assertFalse(editor.prompts)
        self.assertIn("命令変換", self.team.question_lines(1)[1])
        self.team.answer_question(1, "対象外")
        self.assertFalse(self.team.questions)
        follow_up = editor.prompts.popleft()
        self.assertIn("回答 x86_64\nまず手元で確認", follow_up)
        self.assertIn("回答 対象外", follow_up)
        self.assertFalse(any(member.prompts for member in self.team.members.values()))

    async def test_resume_restores_only_unanswered_text_questions(self):
        self.team.history = ChatHistory(self.path / "memo.md")
        self.book.recent = []
        self.team.history.append([
            Message.now("editor", "[[question: 通常の質問]]"),
            Message.now("利用者", "回答しました", targets=["editor"]),
            Message.now("design", "## 質問\n1. **次に調べる範囲は？**"),
        ])
        self.team.restore_history()
        request, = self.team.questions.values()
        self.assertEqual(request.member.name, "design")
        self.assertEqual(request.current().text, "**次に調べる範囲は？**")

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
        editor.quota = {"5h": 0, "週": 75}
        self.assertIn("5h使用率 0%  週次使用率 75%", editor.status("|"))
        self.assertIn("5h使用率 —  週次使用率 —", review.status())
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

    async def test_stop_and_compact_target_a_single_member(self):
        editor = self.team.members["editor"]
        design = self.team.members["design"]
        editor.ready = editor.active = True
        design.ready = design.active = True
        editor.agent.interrupt = AsyncMock(return_value=True)
        design.agent.interrupt = AsyncMock(return_value=True)
        self.team.command("/stop @editor")
        await editor.stop_task
        editor.agent.interrupt.assert_awaited_once()
        design.agent.interrupt.assert_not_called()
        self.assertIn("中断処理中", editor.status())
        self.assertIn("作業中", design.status())
        editor.finish_work()

        self.team.command("/compact @editor")
        self.assertIs(editor.prompts.popleft(), COMPACT)
        editor.agent.compact = AsyncMock()
        self.team.command("/decide 旧形式も維持する")
        await editor.compact()
        self.assertTrue(editor.reapply_context)
        editor.agent.prompt = AsyncMock()
        await editor.work("続けてください")
        self.assertIn("旧形式も維持する", editor.agent.prompt.call_args.args[0])
        self.assertFalse(editor.reapply_context)

    async def test_review_sends_instructions_to_the_selected_ai(self):
        editor = self.team.members["editor"]
        self.team.command("/review @editor 互換性")
        self.assertIn("追加の観点 互換性", editor.prompts.popleft())
        self.assertFalse(any(member.prompts for member in self.team.members.values()))

    async def test_claude_interrupt_and_compact_use_distinct_protocol_messages(self):
        agent = self.team.members["design"].agent

        def write(message):
            if message["type"] == "control_request":
                self.assertEqual(message["request"]["subtype"], "interrupt")
                agent.receive({"type": "control_response", "response": {
                    "subtype": "success", "request_id": message["request_id"], "response": {},
                }})
                agent.receive({"type": "result", "subtype": "success"})
            elif message["message"]["content"].startswith("/compact "):
                agent.receive({"type": "system", "subtype": "compact_boundary"})
                agent.receive({"type": "result", "subtype": "success"})

        agent.write = Mock(side_effect=write)
        task = asyncio.create_task(agent.prompt("通常の依頼"))
        await asyncio.sleep(0)
        self.assertTrue(await agent.interrupt())
        with self.assertRaises(TurnInterrupted):
            await task
        await agent.compact()
        self.assertTrue(agent.compacted)

    async def test_acp_stop_cancels_permissions_and_compacts_only_when_advertised(self):
        member = self.team.members["extra"]
        agent = member.agent
        agent.session = "acp"
        agent.write = Mock()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def send(method, params, timeout=None):
            self.assertEqual(method, "session/prompt")
            started.set()
            if params["prompt"][0]["text"] == "/compact":
                return {"stopReason": "end_turn"}
            await cancelled.wait()
            return {"stopReason": "cancelled"}

        agent.request = AsyncMock(side_effect=send)
        with self.assertRaisesRegex(ProtocolError, "公開"):
            await agent.compact()
        task = asyncio.create_task(agent.prompt("通常の依頼"))
        await started.wait()
        agent.server_request({"id": "permission", "method": "session/request_permission", "params": {
            "options": [], "toolCall": {"title": "操作"},
        }})
        self.assertTrue(self.team.approvals)
        self.assertTrue(await agent.interrupt())
        self.assertEqual(agent.write.call_args_list[0].args[0]["method"], "session/cancel")
        self.assertEqual(agent.write.call_args_list[1].args[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertFalse(self.team.approvals)
        cancelled.set()
        with self.assertRaises(TurnInterrupted):
            await task
        agent.notification("session/update", {"sessionId": "acp", "update": {
            "sessionUpdate": "available_commands_update", "availableCommands": [{"name": "compact"}],
        }})
        await agent.compact()
        self.assertEqual(agent.request.call_args.args[1]["prompt"][0]["text"], "/compact")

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

    def test_native_line_colors_only_the_model_cells(self):
        row, = Line("[claude · sonnet] 文章", 2, "sonnet", "1").rows(50)
        self.assertEqual(row, "\x1b[1m[claude · \x1b[35msonnet\x1b[39m] 文章\x1b[0m")

    def test_markdown_bold_wraps_and_ignores_inline_code(self):
        rows = list(Line("**x86_64** `**文字**` と **推奨です**", markdown=True).rows(8))
        self.assertTrue(rows[0].startswith("\x1b[1mx86_64\x1b[22m"))
        self.assertEqual("".join(visible(line) for line in rows), "x86_64 `**文字**` と 推奨です")
        self.assertEqual(sum(line.count("\x1b[1m") for line in rows), 3)

    def test_table_rows_render_as_labeled_blocks_in_live_and_history_views(self):
        url = "https://example.com/a/long/reference/file.html"
        content = ("| 操作 | 扱い | 資料 |\n| --- | --- | --- |\n"
                   f"| 開く | **専用領域に反映** | [API資料]({url}) |\n"
                   "| `a|b` | 終了時に反映 | — |")
        display = Display(Mock())
        first, rest = content.split("専用", 1)
        display.delta("editor", "reply", "[editor]", first + "専用", 0, kind="message")
        display.delta("editor", "reply", "[editor]", rest, 0, kind="message")
        display.boundary("editor")
        live = display.drain(36)
        display.set_view("history")
        history = display.drain(36)
        for rows in (live, history):
            pretty = [visible(row) for row in rows]
            self.assertIn("開く", pretty)
            self.assertIn("  扱い  専用領域に反映", pretty)
            self.assertIn("  資料  API資料", pretty)
            self.assertIn("`a|b`", pretty)
            self.assertNotIn("---", "\n".join(pretty))
            self.assertFalse(any("https://" in row for row in pretty))
            self.assertTrue(any(f"\x1b]8;;{url}\x1b\\API資料\x1b]8;;\x1b\\" in row for row in rows))

    def test_table_excerpt_can_start_at_the_divider(self):
        display = Display(Mock())
        display.write("| --- | --- |\n| 削除 | 終了時に記録します。 |\n| 書き込み | 変更時に記録します。 |",
                      kind="message")
        rows = display.drain(30)
        self.assertEqual([visible(row) for row in rows], [
            "削除", "  終了時に記録します。", "", "書き込み", "  変更時に記録します。", "",
        ])
        self.assertTrue(rows[0].startswith("\x1b[1m"))

    def test_table_like_text_inside_code_is_literal(self):
        display = Display(Mock())
        display.write("~~~\n| a | b |\n| --- | --- |\n| x | y |\n~~~", kind="message")
        self.assertEqual(display.drain(50), ["~~~", "| a | b |", "| --- | --- |", "| x | y |", "~~~"])

    def test_editor_wraps_and_positions_the_cursor_in_a_multiline_draft(self):
        rows, row, col = editor_rows("最初\n次の行", 4, 12, "> ", 3)
        self.assertEqual(rows, ["> 最初", "  次の行"])
        self.assertEqual((row, col), (1, 4))

    def test_question_markers_and_headings_inside_fences_are_ignored(self):
        questions = text_questions("~~~\n[[question: 記入例]]\n## 質問\n1. 記入例\n~~~\n[[question: 実際の質問]]")
        self.assertEqual([question.text for question in questions], ["実際の質問"])

    def test_approval_actions_stay_below_scrolling_output(self):
        terminal = Mock()
        terminal.size.return_value = (16, 42)
        display = Display(terminal)
        for number in range(30):
            display.write(f"作業ログ {number}")
        display.paint(
            [("共有 ON", 0, None), ("[claude · sonnet] 承認待ち #2", 2, "sonnet")],
            "", 0, ("承認待ち #2 claude Bash", "/allow 2  /deny 2  /approvals"),
        )
        log, footer, cursor, height = terminal.update.call_args.args
        self.assertEqual(log, [f"作業ログ {i}" for i in range(30)])
        self.assertEqual([visible(row) for row in footer[:2]],
                         ["承認待ち #2 claude Bash", "/allow 2  /deny 2  /approvals"])
        self.assertEqual(footer[cursor[0]], "依頼> ")

    def test_streaming_appends_lines_once_and_keeps_the_partial_in_the_overlay(self):
        terminal = Mock()
        terminal.size.return_value = (16, 42)
        display = Display(terminal)
        status = [("共有 ON", 0, None)]
        display.delta("editor", "reply", "[editor]", "first\nsec", 0, kind="message")
        display.paint(status, "draft", 5)
        log, overlay, *_ = terminal.update.call_args.args
        self.assertEqual([visible(row) for row in log], ["[editor]", "first"])
        self.assertEqual(overlay[0], "sec")
        self.assertEqual(overlay[-1], "依頼> draft")
        display.delta("editor", "reply", "[editor]", "ond\nthird", 0, kind="message")
        display.boundary("editor")
        display.paint(status, "draft", 5)
        self.assertEqual(terminal.update.call_args.args[0], ["second", "third", ""])

    def test_chat_has_turn_headings_and_keeps_tool_logs_in_full_view(self):
        display = Display(Mock())
        display.write("ツールの出力", kind="activity")
        display.write("既存の形式を維持", kind="note", heading="[利用者 / 判断]")
        display.delta("editor", "reply", "[editor · sonnet] 返信",
                      "## 結果\n本文\n\n~~~python\n# コメント\n~~~", 2, "sonnet", "message")
        display.finish_live()
        rows = display.drain(50)
        self.assertEqual([visible(line) for line in rows], [
            "[利用者 / 判断]", "既存の形式を維持", "", "[editor · sonnet] 返信", "結果", "本文", "",
            "~~~python", "# コメント", "~~~", "",
        ])
        self.assertTrue(all(rows[i].startswith("\x1b[1m") for i in (0, 3, 4)))
        self.assertEqual(rows[8], "# コメント")
        self.assertIn("\x1b[35msonnet\x1b[39m", rows[3])
        display.set_view("all")
        self.assertEqual([visible(row) for row in display.drain(50)], ["── 全体 ──", "ツールの出力"])

    def test_thoughts_can_be_toggled_separately_from_tool_logs(self):
        display = Display(Mock())
        display.write("CLIの思考要約", "codex", "thought")
        display.write("ツールの出力", "codex", "activity")
        self.assertEqual(display.drain(50), [])
        display.toggle_thoughts()
        rows = [visible(row) for row in display.drain(50)]
        self.assertIn("CLIの思考要約", rows)
        self.assertNotIn("ツールの出力", rows)
        display.toggle_thoughts()
        display.write("次の要約", "codex", "thought")
        self.assertNotIn("次の要約", display.drain(50))

    def test_opening_thoughts_shows_reasoning_in_other_views(self):
        for view in ("notes", "history"):
            with self.subTest(view=view):
                display = Display(Mock())
                display.set_view(view)
                display.drain(50)
                display.write("公開された要約", "codex", "thought")
                self.assertEqual(display.drain(50), [])
                display.toggle_thoughts()
                self.assertIn("公開された要約", [visible(row) for row in display.drain(50)])


class LaunchSelection(unittest.TestCase):
    def test_claude_defaults_to_native_auto(self):
        socket = Path("/tmp/hook.sock")
        flags = claude_flags(socket, "test")
        self.assertEqual(flags[flags.index("--permission-mode") + 1], "auto")
        self.assertNotIn("--permission-mode", claude_flags(socket, "test", auto=False))

    def test_mention_cycles_and_history_restores_the_draft(self):
        completion = MentionCompletion()
        names = ["review", "research", "claude"]
        text, cursor = completion.complete("@re", 3, names)
        self.assertEqual((text, cursor), ("@review ", 8))
        self.assertEqual(completion.complete(text, cursor, names), ("@research ", 10))
        recall = InputRecall()
        history = ["前回", "今回\n二行目"]
        self.assertEqual(recall.move(history, -1, "下書き", 2), (history[-1], len(history[-1])))
        self.assertEqual(recall.move(history, 1, history[-1], 1), ("下書き", 2))

    def test_resume_list_keeps_custom_notebook_paths(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            cwd = Path(folder)
            paths = [cwd / "custom.md", cwd / "other.md"]
            for path in paths:
                workspace = Workspace(cwd, notebook=path)
                path.touch()
                workspace.begin([("claude", Claude, ["claude"])], False)
            self.assertEqual(set(workspace.resume_notebooks()), set(paths))
            workspace.latest.unlink()
            self.assertIn(Workspace(cwd, resume=None).notebook, paths)

    def test_rename_survives_resume(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            cwd = Path(folder)
            workspace = Workspace(cwd)
            workspace.begin([], False)
            workspace.notebook.touch()
            workspace.rename("作業計画の見直し")
            self.assertEqual(Workspace.title_for(workspace.notebook), "作業計画の見直し")
            self.assertEqual(Workspace(cwd, resume=None).data["title"], "作業計画の見直し")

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

    def test_terminal_picker_adds_named_and_acp_participants(self):
        workspace = SimpleNamespace(data={"participants": {}}, resume=False, cwd=Path("/tmp"))
        args = SimpleNamespace(agent=[], all=False, acp=[])
        answers = ["a", "claude", "reviewer", "a", "acp", "external",
                   'example acp --config "two words"', "5 4", "remote-model", "opus"]
        models = {}
        with patch("teamstream.sys.stdin.isatty", return_value=True), \
                patch("teamstream.sys.stdout.isatty", return_value=True), \
                patch("builtins.input", side_effect=answers), patch("builtins.print"):
            chosen = participants(args, workspace, models)
        self.assertEqual(chosen, [
            ("external", Acp, ["example", "acp", "--config", "two words"]), ("reviewer", Claude, ["claude"]),
        ])
        self.assertEqual(models, {"external": "remote-model", "reviewer": "opus"})

    def test_acp_resume_uses_local_arguments_and_refuses_unregistered_launcher(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            cwd = Path(folder)
            first = Workspace(cwd)
            mixed = [("external", Acp, ["example", "acp", "two words"]), ("editor", Codex, ["codex", "app-server"])]
            first.begin(mixed, False, {"external": "remote-model"})
            first.notebook.touch()
            resumed = Workspace(cwd, resume=None)
            args = SimpleNamespace(agent=[], all=False, acp=[])
            self.assertEqual(participants(args, resumed, {}), mixed)
            self.assertNotIn("two words", resumed.metadata.read_text())
            resumed.acp_launch_path.unlink()
            resumed.data["participants"]["external"]["command"] = ["unregistered"]
            with self.assertRaisesRegex(ValueError, "--acp"):
                participants(args, resumed, {})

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

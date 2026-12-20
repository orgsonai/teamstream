import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from agents import Acp, Agy, Claude, Codex, ProtocolError, TurnInterrupted
from closing import closing_request
from chat_history import ChatHistory, Message, PROMPT_PREAMBLE, TEAM_RULES_CONTEXT, recover_messages, user_text
from console_input import Completion, InputRecall, Menu, word_left, word_right
from overview import gist, timeline
from native_terminal import Key, NativeTerminal, Paste
from project_tools import project_files, run_shell
from i18n import set_language
from quotas import agy_quota, claude_quota, codex_quota
from settings import short_setting
from questions import parse_questions, text_questions
from tool_view import claude_tool, codex_approval, codex_tool
from terminal import Display, Entry, Line, Speech, editor_rows, visible, wrap, wrap_model, wrap_words
from teamstream import (
    COMPACT, FinishTurn, HELP, NOTES_PER_TURN, sharing_enabled, choose_participants, last_participants, Notebook, Team, claude_flags, model_overrides, participants, requested_scope, screen_console, show,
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
        # Most tests look at a request to one AI.
        self.team.audience = "one"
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

    async def test_a_request_to_wrap_up_stops_the_team_and_goes_to_one_ai(self):
        started, interrupted, finished = (asyncio.Event() for _ in range(3))
        calls = []

        async def plan(text):
            calls.append(text)
            if len(calls) == 1:
                started.set()
                await interrupted.wait()
                raise TurnInterrupted()
            editor.emit("final_text", ("done", "引き継ぎました\n[[memo @design: 続きをお願いします]]"))
            finished.set()

        async def interrupt():
            interrupted.set()
            return True

        editor = self.connect("editor", plan)
        others = [self.connect(name, None) for name in ("review", "design", "extra")]
        editor.agent.interrupt = AsyncMock(side_effect=interrupt)
        self.team.command("/team 機能を追加してください")
        await asyncio.wait_for(started.wait(), 1)
        self.team.command("引き継ぎをしてpushして")
        await asyncio.wait_for(finished.wait(), 1)
        await asyncio.sleep(0.2)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1].endswith("利用者の依頼\n引き継ぎをしてpushして"))
        self.assertIsNone(self.team.teamwork_task)
        for other in others:
            other.agent.prompt.assert_not_awaited()

    async def test_wrapping_up_after_the_current_work_waits_for_the_user_to_resume(self):
        release = asyncio.Event()
        steps = {name: asyncio.Event() for name in ("started", "finished", "answered", "replied", "resumed")}
        calls = []
        replies = iter((("started", "実装中です"), ("finished", "引き継ぎました\n[[question: 例外として認めますか？]]\n[[done]]"),
                        ("answered", "記録しました"), ("replied", "締めの作業だけをしました"), ("resumed", "完了\n[[done]]")))

        async def work(text):
            calls.append(text)
            step, reply = next(replies)
            if step == "started":
                steps[step].set()
                await release.wait()
            editor.emit("final_text", (step, reply))
            steps[step].set()

        editor = self.connect("editor", work)
        editor.agent.interrupt = AsyncMock(return_value=True)
        self.connect("design", None)
        self.team.audience = "team"
        self.team.last_worker = "editor"
        self.team.command("機能を追加してください")
        await asyncio.wait_for(steps["started"].wait(), 1)
        self.team.command("この作業が済んだら引き継ぎをしてpushして")
        editor.agent.interrupt.assert_not_awaited()
        self.assertTrue(self.team.closed_out)
        self.assertEqual([item["text"] for item in self.team.paused], ["機能を追加してください"])
        release.set()
        await asyncio.wait_for(steps["finished"].wait(), 1)
        self.assertTrue(calls[1].endswith("利用者の依頼\nこの作業が済んだら引き継ぎをしてpushして"))

        # Neither the answer nor what the user says next starts the work again.
        self.team.command("/answer 1 はい")
        await asyncio.wait_for(steps["answered"].wait(), 1)
        self.assertIn("回答に沿った実装や次の作業は、利用者が再開を指示してから", calls[2])
        self.team.command("状況を教えて")
        await asyncio.wait_for(steps["replied"].wait(), 1)
        self.assertTrue(calls[3].startswith("利用者は作業を締めた後です"))
        await asyncio.sleep(0.2)
        self.assertEqual(len(calls), 4)
        self.assertIsNone(self.team.teamwork_task)

        self.team.command("再開して")
        await asyncio.wait_for(steps["resumed"].wait(), 1)
        self.assertIn("機能を追加してください", calls[4])
        self.assertIn("前回はこの依頼の途中で止まりました", calls[4])
        self.assertFalse(self.team.closed_out)
        self.assertEqual(self.team.paused, [])

    async def test_wrapping_up_never_starts_teamwork_when_idle(self):
        self.team.audience = "team"
        self.team.last_worker = "design"
        for text, kind in (("一旦停止して引き継ぎをお願いします", FinishTurn), ("コミットしてpushして", str)):
            with patch.object(self.team, "start_teamwork") as start:
                self.team.command(text)
            start.assert_not_called()
            self.assertIsInstance(self.team.members["design"].prompts.popleft(), kind)
            self.assertFalse(any(member.prompts for member in self.team.members.values()))
        self.team.command("/finish コミットまで")
        self.assertEqual(self.team.members["design"].prompts.popleft().instruction, "コミットまで")

    async def test_a_request_to_stop_stops_without_asking_an_ai(self):
        editor = self.team.members["editor"]
        editor.active = True
        editor.agent.interrupt = AsyncMock(return_value=True)
        editor.enqueue_prompt("次の依頼")
        self.team.command("だから一旦終了してって")
        await editor.stop_task
        editor.agent.interrupt.assert_awaited_once()
        self.assertFalse(any(member.prompts for member in self.team.members.values()))

    async def test_requests_without_a_plan_skip_the_reviews_and_memos_add_no_turns(self):
        calls = []

        def worker(name, reply):
            async def prompt(text):
                calls.append(name)
                self.team.members[name].emit("final_text", (f"{name}{len(calls)}", reply))
            return self.connect(name, prompt)

        for name in ("review", "design", "extra"):
            worker(name, "問題ありません\n[[memo @editor: 計画に反映してください]]")
        replies = iter(("計画不要", "答えです", "計画です", "実装しました"))

        async def edit(_):
            calls.append("editor")
            self.team.members["editor"].emit("final_text", (f"editor{len(calls)}", next(replies)))

        self.connect("editor", edit)
        for expected in (["editor"] * 2, ["editor", "review", "design", "extra", "editor"]):
            calls.clear()
            self.team.command("/team 状況を教えてください")
            await asyncio.wait_for(self.team.teamwork_task, 3)
            await asyncio.sleep(0.1)
            self.assertEqual(calls, expected)
            self.assertFalse(self.team.deferred)

    async def test_the_team_cooperates_without_fixed_roles(self):
        calls = []

        def worker(name, *replies):
            replies = iter(replies)

            async def prompt(text):
                calls.append((name, text))
                self.team.members[name].emit("final_text", (f"{name}{len(calls)}", next(replies)))
            return self.connect(name, prompt)

        ask = "\n[[memo @{}: {}]]"
        worker("design", "一人で終えました\n[[done]]", "始めました" + ask.format("editor", "設定を調べる"),
               "次です" + ask.format("review", "表示を確認") + ask.format("editor", "二つ目"),
               "仕上げました" + ask.format("editor", "まだ頼む"))
        worker("editor", "設定は正しい" + ask.format("extra", "さらに頼む"), "二つ目の結果")
        worker("review", "表示も正しい")
        worker("extra")
        self.team.audience = "team"
        self.team.last_worker = "design"
        self.team.roles = {"plan": "editor", "build": "review"}
        self.team.command("小さな修正")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertEqual([name for name, _ in calls], ["design"])
        calls.clear()
        # A request without any number of turns may ask for help only twice.
        self.team.start_teamwork("大きな修正", raw_input="大きな修正", together=True)
        await asyncio.wait_for(self.team.teamwork_task, 5)
        await asyncio.sleep(0.1)
        self.assertEqual([name for name, _ in calls], ["design", "editor", "design", "review", "editor", "design"])
        self.assertIn("設定を調べる", calls[1][1])
        self.assertIn("設定は正しい", calls[2][1])
        self.assertIn("これ以上はほかの担当に頼めません", calls[5][1])
        self.assertFalse(self.team.deferred or any(member.prompts for member in self.team.members.values()))

    async def test_a_leader_lets_others_build_side_by_side_and_then_finishes(self):
        (self.path / "src").mkdir()
        calls, both = [], asyncio.Event()
        replies = iter(("分けます\n[[memo @editor: src/ui.py -- 画面]]\n[[memo @review: src/store.py -- 保存]]", "まとめました"))

        async def lead(text):
            calls.append(("design", text))
            design.emit("final_text", (f"design{len(calls)}", next(replies)))

        def helper(name):
            async def prompt(text):
                calls.append((name, text))
                if sum(member.active for member in self.team.members.values()) == 2:
                    both.set()
                await asyncio.wait_for(both.wait(), 1)
                self.team.members[name].emit("final_text", (name, f"{name} 完了"))
            return self.connect(name, prompt)

        design = self.connect("design", lead)
        helper("editor"), helper("review")
        self.team.audience, self.team.last_worker = "team", "design"
        self.team.command("分担して実装")
        await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertTrue(both.is_set())
        self.assertEqual({name for name, _ in calls[1:3]}, {"editor", "review"})
        self.assertIn("担当パス src/ui.py", dict(calls[1:3])["editor"])
        self.assertIn("editor 完了", calls[3][1])
        self.assertIn("review 完了", calls[3][1])
        self.assertIsNone(self.team.teamwork_lead)

    async def test_a_long_request_goes_on_until_the_ai_reports_the_end(self):
        calls = []
        replies = iter(("一つ目\n続けます", "二つ目\n\n**続けます。**", "完了\n[[done]]"))

        async def lead(text):
            calls.append(text)
            design.emit("final_text", (f"design{len(calls)}", next(replies)))

        design = self.connect("design", lead)
        display = Display(Mock())
        with patch("teamstream.OUTPUT", display):
            self.team.command("/long @design 全部直して")
            await asyncio.wait_for(self.team.teamwork_task, 3)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all("全部直して" in text for text in calls))
        rows = [visible(row) for row in display.drain(60)]
        self.assertEqual(sum("チームの結果" in row for row in rows), 1)

    async def test_a_team_request_goes_on_until_done_or_stops_after_the_short_limit(self):
        calls = []

        async def lead(_):
            calls.append(1)
            design.emit("final_text", (f"design{len(calls)}", "残りがあります" if len(calls) < 60 else "完了\n[[done]]"))

        design = self.connect("design", lead)
        self.connect("editor", AsyncMock())
        self.team.audience, self.team.last_worker = "team", "design"
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}), \
                patch("teamstream.show") as shown:
            self.team.command("直して")
            await asyncio.wait_for(self.team.teamwork_task, 10)
            self.assertEqual(len(calls), 60)
            self.assertIn("続ける ∞", self.team.status_lines()[0][0])
            self.team.command("/short max=4")
            calls.clear()
            self.team.command("直して")
            await asyncio.wait_for(self.team.teamwork_task, 10)
            self.assertEqual(len(calls), 4)
            self.assertIn("続ける 4回まで", self.team.status_lines()[0][0])
            self.assertTrue(any("返信4回で止めました" in str(call.args[0]) for call in shown.call_args_list))
            self.assertEqual(short_setting(), (True, 4))
            self.team.command("/short toggle")
            self.assertFalse(self.team.short)
            self.assertEqual(short_setting(), (False, 4))
            self.team.command("/short on")
            self.assertEqual((self.team.short, self.team.short_max), (True, 4))
            self.team.command("/short max=0")
            self.assertEqual(self.team.short_max, 4)

    async def test_a_request_to_one_ai_goes_on_in_the_same_way(self):
        calls, done = [], asyncio.Event()

        async def work(text):
            calls.append(text)
            last = "完了\n[[done]]" if len(calls) == 3 else "途中です"
            editor.emit("final_text", (f"editor{len(calls)}", last))
            if last.endswith("[[done]]") or len(calls) == 2 and self.team.short:
                done.set()

        editor = self.connect("editor", work)
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            self.team.command("直して")
            await asyncio.wait_for(done.wait(), 3)
            await asyncio.sleep(0.05)
            self.assertEqual(len(calls), 3)
            self.assertIn("[[done]]", calls[0])
            self.assertIn("続きを進めてください", calls[1])
            calls.clear()
            done.clear()
            self.team.command("/short max=2")
            self.team.command("直して")
            await asyncio.wait_for(done.wait(), 3)
            await asyncio.sleep(0.05)
            self.assertEqual(len(calls), 2)
            self.assertIsNone(editor.pace)

    async def test_f6_switches_how_long_the_team_goes_on(self):
        terminal = Mock()
        terminal.size.return_value = (24, 70)
        terminal.read_key.side_effect = [Key.F6, None, "\x10", None, Key.F6, None, Key.EOF]
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}), \
                patch("teamstream.OUTPUT", Display(terminal)):
            await screen_console(self.team, SimpleNamespace())
            self.assertTrue(self.team.short)
            self.assertEqual(short_setting(), (True, 3))

    async def test_the_length_of_a_long_request_can_be_chosen(self):
        calls = []

        async def lead(_):
            calls.append(1)
            design.emit("final_text", (f"design{len(calls)}", "残りがあります" if len(calls) < 60 else "完了\n[[done]]"))

        design = self.connect("design", lead)
        for command, expected in (("/long @design 直して", 60), ("/long max=3 @design 直して", 3),
                                  ("/long @design unlimited 直して", 60)):
            calls.clear()
            self.team.command(command)
            await asyncio.wait_for(self.team.teamwork_task, 10)
            self.assertEqual(len(calls), expected)

    def test_only_a_separate_word_sets_the_length(self):
        with patch.object(self.team, "start_teamwork") as start:
            for text, limit, instruction in (("無制限 直して", float("inf"), "無制限 直して"), ("3 つ直して", float("inf"), "3 つ直して"),
                                             ("unlimited 直して", float("inf"), "直して")):
                self.team.command("/long " + text)
                self.assertEqual((start.call_args.args[0], start.call_args.kwargs["long"]), (instruction, limit))
            start.reset_mock()
            for text in ("", "unlimited", "@nobody 直して"):
                self.team.command("/long " + text)
            start.assert_not_called()

    def test_shared_out_paths_are_only_taken_from_real_paths(self):
        (self.path / "src").mkdir()
        for task, paths, read_only, work in (
                ("src/a.py src -- 直す", 2, False, "直す"), ("--read-only 調べる", 0, True, "調べる"),
                ("--read-only src -- 調べる", 1, True, "調べる"), ("調査 -- 詳しく", 0, False, "調査 -- 詳しく"),
                ("../x.py -- 直す", 0, False, "../x.py -- 直す"), ("直す", 0, False, "直す")):
            with self.subTest(task=task):
                scope, rest = requested_scope(self.path, task)
                self.assertEqual((len(scope.paths), scope.read_only, rest), (paths, read_only, work))

    async def test_an_ai_can_still_ask_for_help_after_the_user_answered_its_question(self):
        self.team.hold_questions = False
        calls, asked = [], asyncio.Event()
        replies = iter(("[[question: 範囲はどこまでですか？]]", "頼みます\n[[memo @editor: 調べる]]", "終わりました\n[[done]]"))

        async def lead(_):
            calls.append("design")
            design.emit("final_text", (f"design{len(calls)}", next(replies)))
            asked.set()

        async def helper(_):
            calls.append("editor")
            editor.emit("final_text", ("help", "調べました"))

        design, editor = self.connect("design", lead), self.connect("editor", helper)
        self.team.audience, self.team.last_worker = "team", "design"
        self.team.command("直してください")
        task = self.team.teamwork_task
        await asyncio.wait_for(asked.wait(), 1)
        await asyncio.sleep(0.05)
        self.team.command("/answer 1 全部")
        await asyncio.wait_for(task, 3)
        self.assertEqual(calls, ["design", "design", "editor", "design"])

    def test_commands_are_written_without_japanese(self):
        usages = [line.strip().partition("  ")[0] for line in HELP.partition("\n\n")[0].splitlines()]
        usages = [usage for usage in usages if usage.startswith("/")]
        self.assertGreater(len(usages), 30)
        for usage in usages:
            with self.subTest(usage=usage):
                self.assertNotRegex(usage, "[\u3040-\u30ff\u4e00-\u9fff]")

    def test_the_summary_keeps_only_the_gist_of_the_last_replies(self):
        text = ("## 結論\n**直しました。** 試験も通っています。\n\n詳しい説明です。\n- **原因** — 長い説明\n  - **細部** — 省く\n"
                "1. 太字のない項目\n```\n- **コード**\n```\n[[memo: 共有]]\n[[question: 公開しますか？]]")
        self.assertEqual(gist(text), ("**直しました。** 試験も通っています。", ["原因"], ["公開しますか？"]))
        self.team.save_message(Message.now("利用者", "直して", targets=["editor", "review"]))
        self.team.save_message(Message.now("editor", "調べます"))
        self.team.save_message(Message.now("review", "確認します"))
        self.team.save_message(Message.now("editor", text))
        self.team.save_message(Message.now("利用者", "はい", targets=["editor"], kind="answer"))
        self.team.save_message(Message.now("利用者", "次の依頼", targets=["review"]))
        self.team.save_message(Message.now("review", "終わりました"))
        self.team.members["editor"].active = True
        display = Display(Mock())
        display.terminal.size.return_value = (40, 60)
        with patch("teamstream.OUTPUT", display):
            self.team.command("/summary")
            display.paint([("", 0, None)], "", 0)
            rows = [visible(row) for row in display.terminal.show_screen.call_args.args[0]]
            page = "\n".join(rows)
            for shown in ("直して", "直しました。", "・原因", "質問 公開しますか？", "次の依頼", "終わりました", "editor が作業中"):
                self.assertIn(shown, page)
            for hidden in ("調べます", "詳しい説明", "細部", "コード", "共有"):
                self.assertNotIn(hidden, page)
            self.assertLess(page.index("直しました"), page.index("次の依頼"))
            self.team.command("/summary 1")
            self.assertIn("詳しい説明です。", [line.text for line in display.page.build()])
            display.close_page()
            self.team.command("/summary 9")
            self.assertIsNone(display.page)

    def test_the_timeline_goes_back_a_number_of_replies_in_the_order_of_time(self):
        long = "詳しい報告です。" * 20
        for author, text, targets, kind in (
                ("利用者", "最初の依頼", ["editor"], "message"), ("editor", "古い回答" + long, (), "message"),
                ("利用者", "次の依頼", ["editor", "review"], "message"), ("editor", "計画" + long, (), "message"),
                ("review", "指摘" + long, (), "message"), ("利用者", "はい", ["editor"], "answer"),
                ("editor", "直しています", (), "message"), ("editor", "完成" + long, (), "message")):
            self.team.save_message(Message.now(author, text, targets=targets, kind=kind))
        display = Display(Mock())
        display.terminal.size.return_value = (60, 60)
        with patch("teamstream.OUTPUT", display):
            def page():
                return "\n".join(line.text for line in display.page.build())

            self.team.command("/summary")
            self.assertNotIn("計画", page())
            self.team.toggle_timeline()
            self.assertIn("古い回答", page())
            self.team.command("/summary last=3")
            text = page()
            places = [text.index(word) for word in ("次の依頼", "計画", "指摘", "はい", "直しています", "完成")]
            self.assertEqual(places, sorted(places))
            self.assertNotIn("最初の依頼", text)
            self.team.command("/summary last=1")
            self.assertNotIn("指摘", page())
            self.assertIn("次の依頼", page())
            self.team.toggle_timeline()
            self.assertEqual(self.team.timeline, 0)
            self.team.command("/summary")
            self.team.toggle_timeline()
            self.assertEqual(self.team.timeline, 1)
            self.team.command("/summary last=off")
            self.assertEqual(self.team.timeline, 0)
            display.close_page()
            self.team.command("/summary last=0")
            self.assertIsNone(display.page)
        self.assertEqual(list(timeline([], {}, 5)), [])

    def test_the_used_share_of_a_limit_is_green_orange_or_red(self):
        editor = self.team.members["editor"]
        editor.ready = True
        for share, code in ((0, "38;5;71"), (69, "38;5;71"), (70, "38;5;208"), (90, "1;38;5;196")):
            editor.quota = {"5h": share}
            display = Display(Mock())
            display.terminal.size.return_value = (30, 100)
            display.paint(self.team.status_lines("|"), "", 0)
            overlay = "\n".join(display.terminal.update.call_args.args[1])
            self.assertIn(f"\x1b[{code}m5h {share}%\x1b[0;", overlay)
            with patch("teamstream.OUTPUT", display):
                self.team.command("/status")
                rows = "\n".join(row for line in display.page.build() for row in line.rows(200))
                self.assertIn(f"\x1b[{code}m5h {share}%\x1b[0m", rows)
        editor.quota_ends = {"5h": 1}
        self.assertEqual(editor.quota_accents(), ())
        row, *_ = Line("作業中 5h枠 95% 続き", style="36", limit=1, accents=(("5h枠 95%", "31"),)).rows(14)
        self.assertEqual(visible(row), "作業中 5h枠 9…")
        self.assertTrue(row.endswith("\x1b[0m"))

    def test_only_plain_requests_to_stop_or_wrap_up_are_recognized(self):
        for kind, texts in {
            "stop": ("一旦終了して", "だから一旦終了してって", "停止", "止めて。"),
            "handoff": ("引き継ぎお願いします", "引継ぎをしてpushして", "一旦停止して引き継ぎをお願いします", "終了してコミットして",
                        "作業が済んだら引き継ぎをお願いします", "区切りで引き継ぎして"),
            "resume": ("再開して", "続きをお願いします", "作業を再開してください", "続けて"),
            "ship": ("コミットしてpushして", "プッシュお願いします"),
            None: ("終了処理を実装して", "終了したら教えて", "終了しないで", "終了までお願いします", "最後までやって",
                   "引き継いで", "停止ボタンを追加して", "もう終わり？", "pushできた？", "お願いします", "",
                   "作業終了の状況はどう？", "もう済んでいるよ", "終わったら教えて", "再開処理を実装して"),
        }.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(closing_request(text), kind)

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
        self.team.hold_questions = False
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
        self.team.command("/team 設定の変更をお願いします")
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

    async def test_roles_give_planning_review_and_building_to_different_ais(self):
        self.team.enabled = False
        calls = []

        def answer(name):
            async def prompt(text):
                calls.append((name, text))
                self.team.members[name].emit("final_text", ("reply", f"{name} の返信"))
            return prompt

        for name in self.team.members:
            self.connect(name, answer(name))
        self.team.command("/roles plan=design review=@review build=editor")
        self.team.audience = "team"
        self.assertIn("design が計画 → review がレビュー → editor が実装", self.team.team_roles().describe())
        self.assertIn("editor が一人で始めます", self.team.target_hint())
        self.team.command("/team 直してください")
        await asyncio.wait_for(self.team.teamwork_task, 1)
        self.assertEqual([name for name, _ in calls], ["design", "review", "editor"])
        self.assertIn("実装は @editor が行います", calls[0][1])
        self.assertIn("担当 @design の計画\ndesign の返信", calls[2][1])
        self.assertIn("@review のレビュー\nreview の返信", calls[2][1])

        calls.clear()
        self.team.command("/roles review=none")
        self.team.command("/team 直してください")
        await asyncio.wait_for(self.team.teamwork_task, 1)
        self.assertEqual([name for name, _ in calls], ["design", "editor"])
        calls.clear()
        self.team.command("/team @extra 直してください")
        await asyncio.wait_for(self.team.teamwork_task, 1)
        self.assertEqual([name for name, _ in calls], ["extra", "extra"])

    async def test_roles_fall_back_and_can_be_chosen_from_menus(self):
        describe = lambda: self.team.team_roles().describe()
        default = "editor が計画 → review・design・extra がレビュー → editor が実装"
        self.assertEqual(describe(), default)
        for text in ("plan=nobody", "plan=editor,review", "lead=editor", "plan=editor review=editor", "計画=design", "review=なし", "既定"):
            self.team.command(f"/roles {text}")
            self.assertEqual(describe(), default)
        with patch("teamstream.OUTPUT", Display(Mock())):
            self.team.command("/roles")
            self.team.menu.select("実装")
            self.team.menu.select("design")
            self.team.menu.select("レビュー")
            self.team.menu.select("extra")
            self.assertEqual(describe(), "editor が計画 → review・design がレビュー → design が実装")
            self.assertEqual(self.team.menu.choose(), "extra")
            self.team.menu.select("決定")
        self.team.members["design"].agent.closed = True
        self.assertEqual(describe(), "editor が計画 → review がレビュー → editor が実装")
        self.team.members["design"].agent.closed = False
        self.team.command("/roles reset")
        self.assertEqual(describe(), default)
        self.team.command("/roles plan=design review=review build=extra")
        self.assertEqual(describe(), "design が計画 → review がレビュー → extra が実装")

    async def test_teamwork_does_not_implement_when_reviews_fail(self):
        self.team.members = {name: self.team.members[name] for name in ("editor", "design")}

        async def plan(_):
            editor.emit("final_text", ("reply", "設定を維持する計画"))

        async def review(_):
            raise ProtocolError("レビューを続けられません")

        editor = self.connect("editor", plan)
        self.connect("design", review)
        self.team.command("/team 変更を相談してください")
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
        self.team.command("/team 最初の依頼")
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
            "承認待ち #1 design Bash", "承認対象の操作", "y 許可 · n 拒否 + Enter · 別の指示を送ると実行せずに優先  /approvals 全文",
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
        self.team.hold_questions = False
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
        self.assertIn("Ctrl+N", self.team.question_banner()[-1])
        self.team.command("/answer 1 2")
        claude.agent.write.assert_not_called()
        self.team.command("/answer 1 1,2")
        self.assertFalse(self.team.questions)
        response = claude.agent.write.call_args.args[0]["response"]
        self.assertEqual(response["request_id"], "tool-1")
        self.assertEqual(response["response"]["updatedInput"]["answers"], {"色は？": "緑", "項目は？": "A, B"})
        self.assertFalse(any(member.prompts for member in self.team.members.values()))

    async def test_a_question_is_put_on_hold_and_the_answer_follows_as_an_instruction(self):
        claude = self.team.members["design"]
        claude.ready = True
        claude.agent.write = Mock()
        self.ask_claude(claude)
        response = claude.agent.write.call_args.args[0]["response"]["response"]
        self.assertIn("保留", response["message"])
        self.assertTrue(self.team.questions[1].held)
        self.assertFalse(self.team.waits_for_user(claude))
        self.assertIn("保留中の質問 #1", self.team.question_banner()[0])
        self.team.command("@design 別の作業")
        self.assertIn(1, self.team.questions)
        claude.prompts.clear()
        self.team.command("/answer 1 1")
        self.assertFalse(self.team.questions)
        self.assertIn("保留していた質問", claude.prompts[0])
        self.assertIn("回答 全部", claude.prompts[0])

    async def test_a_team_goes_on_past_a_text_question(self):
        self.team.enabled = False
        self.team.members = {name: self.team.members[name] for name in ("editor", "design")}
        calls = []

        async def edit(prompt):
            calls.append(prompt)
            text = ["[[question: 旧設定を残しますか？]]", "旧設定を残す計画", "完了しました"][len(calls) - 1]
            editor.emit("final_text", ("reply", text))

        async def review(prompt):
            design.emit("final_text", ("reply", "確認しました"))

        editor = self.connect("editor", edit)
        design = self.connect("design", review)
        self.team.command("/team 設定の変更をお願いします")
        await asyncio.wait_for(self.team.teamwork_task, 2)
        self.assertIn("保留", calls[1])
        self.assertTrue(self.team.questions[1].held)

    async def test_a_request_to_one_ai_goes_on_past_a_text_question(self):
        calls, done = [], asyncio.Event()

        async def work(text):
            calls.append(text)
            reply = ["[[question: 残しますか？]]", "完了\n[[done]]"][len(calls) - 1]
            editor.emit("final_text", (f"editor{len(calls)}", reply))
            if len(calls) == 2:
                done.set()

        editor = self.connect("editor", work)
        self.team.command("直して")
        await asyncio.wait_for(done.wait(), 2)
        self.assertIn("保留", calls[1])
        self.assertIn("続きを進めてください", calls[1])
        self.assertTrue(self.team.questions[1].held)

    async def test_a_second_text_question_is_kept_while_the_first_is_on_hold(self):
        calls, done = [], asyncio.Event()

        async def work(text):
            calls.append(text)
            reply = ["[[question: 残しますか？]]", "[[question: 名前は？]]", "完了\n[[done]]"][len(calls) - 1]
            editor.emit("final_text", (f"editor{len(calls)}", reply))
            if len(calls) == 3:
                done.set()

        editor = self.connect("editor", work)
        self.team.command("直して")
        await asyncio.wait_for(done.wait(), 2)
        held = {number: request.questions[0].text for number, request in self.team.questions.items()}
        self.assertEqual(held, {1: "残しますか？", 2: "名前は？"})
        self.assertTrue(all(request.held for request in self.team.questions.values()))
        self.assertIn("保留", calls[2])
        editor.prompts.clear()
        self.team.command("/answer 2 太郎")
        self.assertEqual(list(self.team.questions), [1])
        self.assertIn("回答 太郎", editor.prompts[0])

    async def test_the_same_held_question_asked_again_is_not_listed_twice(self):
        editor = self.team.members["editor"]
        editor.pace = Mock()
        first = self.team.add_text_questions(editor, text_questions("[[question: 残しますか？]]"))
        again = self.team.add_text_questions(editor, text_questions("[[question: 残しますか？]]"))
        self.assertIs(again, first)
        self.assertTrue(again.held)
        self.assertEqual(len(self.team.questions), 1)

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
        keys = ["下書き", "\x0e", Key.LEFT, "2", "\r"]
        terminal.read_key.side_effect = [value for key in keys for value in (key, None)] + [Key.EOF]
        with patch("teamstream.OUTPUT", Display(terminal)), patch("teamstream.show", wraps=show):
            await screen_console(self.team, SimpleNamespace())

        first.assert_not_called()
        second.assert_called_once_with({"lang": ["Rust"]})
        self.assertFalse(any(member.prompts for member in self.team.members.values()))
        overlays = [tuple(map(visible, call.args[1])) for call in terminal.update.call_args_list]
        self.assertTrue(any("質問 #2 · design（1/1）" in panel and "回答> " in panel for panel in overlays))
        self.assertEqual(overlays[-1][-1], "editor> 下書き")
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

    async def test_reference_pages_close_without_a_trace_in_the_conversation(self):
        self.team.members["editor"].last_reply = "前の回答"
        self.team.messages.append(Message.now("editor", "報告"))
        for opening, expected in (([Key.F5], "まとめ  t で時系列"), (["\x0c", "t"], "時系列 直近20件"),
                                  (["\x15", *"/status", "\r"], "共有メモ"), (["\x15", *"/help", "\r"], "Teamstream 共有メモ"),
                                  (["\x15", *"/last", "\r"], "前の回答"), ([Key.F1], "ショートカット一覧"), ([Key.F2], "作業ログの行")):
            with self.subTest(opening=opening):
                terminal = Mock()
                terminal.size.return_value = (26, 70)
                display = Display(terminal)
                display.write("作業ログの行", "editor", "activity")
                terminal.read_key.side_effect = ["下書き", *opening, None, Key.DOWN, None, "\x1b", None, Key.EOF]
                with patch("teamstream.OUTPUT", display), patch("teamstream.show", wraps=show), \
                        patch.object(self.team, "stop_all") as stop:
                    await screen_console(self.team, SimpleNamespace())
                pages = ["\n".join(visible(row) for row in call.args[0]) for call in terminal.show_screen.call_args_list]
                self.assertTrue(any(expected in page and "Esc で閉じる" in page for page in pages))
                self.assertFalse([row for call in terminal.update.call_args_list for row in call.args[0]])
                terminal.leave_screen.assert_called()
                stop.assert_not_called()
                if len(opening) == 1:
                    self.assertEqual(terminal.update.call_args.args[1][-1], "editor> 下書き")

    async def test_feedback_is_shown_for_a_moment_and_not_kept(self):
        terminal = Mock()
        terminal.size.return_value = (26, 70)
        display = Display(terminal)
        with patch("teamstream.OUTPUT", display), patch("teamstream.show", wraps=show):
            self.team.command("/share off")
            self.assertEqual(display.current_toast(), "共有 OFF")
            self.team.command("/note 残すメモ")
            show("実装に進めません", kind="alert")
            rows = [visible(row) for row in display.drain(60)]
        self.assertEqual(rows, ["実装に進めません"])
        with patch("terminal.time.monotonic", return_value=display.toasts[-1][0] + 60):
            self.assertEqual(display.current_toast(), "")

    def test_a_growing_page_follows_the_end_until_the_user_scrolls_up(self):
        terminal = Mock()
        terminal.size.return_value = (7, 40)
        display = Display(terminal)
        for number in range(20):
            display.write(f"行{number}", "editor", "activity")
        display.open_view("all")
        display.paint([("", 0, None)], "", 0)
        self.assertEqual([visible(row) for row in terminal.show_screen.call_args.args[0][1:6]], [f"行{i}" for i in range(15, 20)])
        display.scroll(-3)
        self.assertEqual(display.page.top, 12)
        display.scroll(99)
        self.assertIsNone(display.page.top)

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

    def ask_claude(self, member):
        member.agent.control_request({"request_id": "ask", "request": {
            "subtype": "can_use_tool", "tool_name": "AskUserQuestion",
            "input": {"questions": [{"question": "対象範囲は？", "options": [{"label": "全部"}]}]},
        }})

    async def test_plain_input_overtakes_a_question_and_reaches_the_same_turn(self):
        self.team.hold_questions = False
        claude = self.team.members["design"]
        claude.ready = claude.active = True
        claude.agent.write = Mock()
        # Closing the question first would let the AI ask again before it reads the instruction.
        claude.agent.interject = AsyncMock(side_effect=lambda _: claude.agent.write.assert_not_called())
        self.team.command("@design")
        self.ask_claude(claude)
        self.team.command("質問はいいので、先にテストを直して")
        await asyncio.gather(*claude.interjections)

        response = claude.agent.write.call_args.args[0]["response"]["response"]
        self.assertEqual(response["behavior"], "deny")
        self.assertIn("新しい指示", response["message"])
        claude.agent.interject.assert_awaited_once_with("質問はいいので、先にテストを直して")
        self.assertFalse(self.team.questions)
        self.assertFalse(claude.prompts)

    async def test_question_of_one_ai_does_not_block_work_of_another(self):
        self.team.hold_questions = False
        asked, answered, other_started = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def ask(_):
            self.ask_claude(design)
            asked.set()
            await answered.wait()

        async def work(_):
            other_started.set()

        design = self.connect("design", ask)
        design.agent.write = Mock(side_effect=lambda _: answered.set())
        self.connect("editor", work)
        self.team.command("@design 調べてください")
        await asyncio.wait_for(asked.wait(), 1)
        self.team.command("別の作業をお願いします")
        await asyncio.wait_for(other_started.wait(), 1)
        self.assertIn(1, self.team.questions)
        self.team.command("/skip")
        await asyncio.wait_for(answered.wait(), 1)
        self.assertFalse(self.team.questions)
        for _ in range(5):
            await asyncio.sleep(0)
        self.assertFalse(self.team.turn_lock.locked())

    async def test_screen_sends_plain_input_while_a_question_is_open(self):
        editor = self.team.members["editor"]
        self.team.add_text_questions(editor, text_questions("[[question: 旧設定を残しますか？]]"))
        terminal = Mock()
        terminal.size.return_value = (16, 60)
        terminal.read_key.side_effect = [Paste("一行目\n二行目"), "\r", None, Key.EOF]
        with patch("teamstream.OUTPUT", Display(terminal)):
            await screen_console(self.team, SimpleNamespace())
        self.assertEqual(editor.prompts.popleft(), "一行目\n二行目")
        self.assertFalse(self.team.questions)

    async def test_instruction_that_misses_the_turn_runs_next(self):
        editor = self.team.members["editor"]
        editor.ready = editor.active = True
        editor.agent.interject = AsyncMock(side_effect=ProtocolError("終了"))
        self.team.command("テストも追加して")
        await asyncio.gather(*editor.interjections)
        self.assertEqual(editor.prompts.popleft(), "テストも追加して")
        self.team.command("取り消す指示")
        pending = tuple(editor.interjections)
        self.team.stop_generation += 1
        await asyncio.gather(*pending)
        self.assertFalse(editor.prompts)

    async def test_claude_turn_stays_open_until_an_added_instruction_is_read(self):
        agent = self.team.members["design"].agent
        sent = []
        agent.write = Mock(side_effect=sent.append)
        turn = asyncio.create_task(agent.prompt("最初の依頼"))
        await asyncio.sleep(0)
        agent.receive({"type": "user", "isReplay": True, "uuid": sent[0]["uuid"], "message": {"content": "最初の依頼"}})
        await agent.interject("追加の指示")
        agent.receive({"type": "result", "subtype": "success", "result": "一つ目"})
        await asyncio.sleep(0)
        self.assertFalse(turn.done())
        agent.receive({"type": "user", "isReplay": True, "uuid": sent[1]["uuid"], "message": {"content": "追加の指示"}})
        agent.receive({"type": "result", "subtype": "success", "result": "二つ目"})
        await asyncio.wait_for(turn, 1)
        with self.assertRaises(ProtocolError):
            await agent.interject("終了後の指示")

    async def test_claude_ignores_the_end_of_a_turn_it_started_by_itself(self):
        agent = self.team.members["design"].agent
        sent = []
        agent.write = Mock(side_effect=sent.append)
        agent.receive({"type": "system", "subtype": "init"})
        turn = asyncio.create_task(agent.prompt("次の依頼"))
        await asyncio.sleep(0)
        agent.receive({"type": "result", "subtype": "success", "result": "裏の作業が完了"})
        await asyncio.sleep(0)
        self.assertFalse(turn.done())
        agent.receive({"type": "user", "isReplay": True, "uuid": sent[0]["uuid"], "message": {"content": "次の依頼"}})
        agent.receive({"type": "result", "subtype": "success", "result": "完了"})
        await asyncio.wait_for(turn, 1)

    async def test_short_keys_answer_the_displayed_approval_and_session_scope_is_explicit(self):
        claude = self.team.members["design"]
        claude.agent.write = Mock()
        request = {"subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "npm test"}}
        rule = {"type": "addRules", "behavior": "allow", "destination": "localSettings", "rules": []}
        claude.agent.control_request({"request_id": "1", "request": {**request, "permission_suggestions": [rule]}})
        claude.agent.control_request({"request_id": "2", "request": request})
        self.assertIn("npm test", self.team.approval_banner()[1])
        self.team.command("a")
        response = claude.agent.write.call_args.args[0]["response"]["response"]
        self.assertEqual(response["updatedPermissions"], [{**rule, "destination": "session"}])
        self.team.command("a")
        self.assertEqual(claude.agent.write.call_count, 1)
        self.team.command("n")
        self.assertEqual(claude.agent.write.call_args.args[0]["response"]["response"]["behavior"], "deny")
        self.assertFalse(self.team.approvals)

    async def test_addresses_select_the_default_target_or_several_ais(self):
        self.team.command("@design")
        self.assertEqual(self.team.input_target(), "design")
        self.team.command("確認して")
        self.assertEqual(self.team.members["design"].prompts.popleft(), "確認して")
        self.assertFalse(self.team.members["editor"].prompts)
        self.team.command("@all 全員で確認して")
        self.assertTrue(all(member.prompts.popleft() == "全員で確認して" for member in self.team.members.values()))

    async def test_input_during_teamwork_reaches_the_current_stage_and_later_stages(self):
        self.team.enabled = False
        self.team.members = {name: self.team.members[name] for name in ("editor", "design")}
        planning, release = asyncio.Event(), asyncio.Event()

        async def edit(prompt):
            if not planning.is_set():
                planning.set()
                await release.wait()
            editor.emit("final_text", ("reply", "結果"))

        async def review(_):
            design.emit("final_text", ("reply", "問題ありません"))

        editor = self.connect("editor", edit)
        design = self.connect("design", review)
        editor.agent.interject = AsyncMock()
        self.team.command("/team 変更してください")
        task = self.team.teamwork_task
        await asyncio.wait_for(planning.wait(), 1)
        self.team.command("ログは残して")
        await asyncio.gather(*editor.interjections)
        editor.agent.interject.assert_awaited_once_with("ログは残して")
        release.set()
        await asyncio.wait_for(task, 1)
        self.assertIn("ログは残して", design.agent.prompt.call_args.args[0])
        self.assertFalse(self.team.deferred)

    async def test_claude_commands_are_sent_without_added_context(self):
        claude = self.team.members["design"]
        claude.agent.prompt = AsyncMock()
        await claude.work("/cost")
        claude.agent.prompt.assert_awaited_once_with("/cost")
        await claude.work("/home/data/a.txt を確認して")
        self.assertIn("あなたの名前は design", claude.agent.prompt.call_args.args[0])

    async def test_ctrl_c_clears_input_then_stops_and_needs_a_second_press_to_quit(self):
        terminal = Mock()
        terminal.size.return_value = (16, 60)
        terminal.read_key.side_effect = ["書きかけ", "\x03", "\x03", None, "\x03"]
        with patch("teamstream.OUTPUT", Display(terminal)), patch.object(self.team, "stop_all") as stop:
            await screen_console(self.team, SimpleNamespace())
        stop.assert_called_once()
        self.assertFalse(any(member.prompts for member in self.team.members.values()))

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
        self.assertIn("Ctrl+N", self.team.question_banner()[-1])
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
        self.assertIn("ctx 41.1% 82.3k/200k", editor.status("|"))
        self.assertIn("ctx 41.1% 82.3k/200k", editor.status())
        editor.quota = {"5h": 0, "週": 75}
        self.assertIn(" | 5h 0% | 7d 75%", editor.status("|"))
        self.assertTrue(review.status().endswith("ctx — | 5h — | 7d —"))
        editor.context_used, editor.context_size = 593_000, 1_000_000
        editor.quota = {"5h": 13, "週": 68}
        now = time.time()
        editor.quota_resets = {"5h": now + 3 * 3600 + 25 * 60, "週": now + 47 * 3600}
        with patch("teamstream.time.time", return_value=now):
            for code in ("ja", "en", "zh"):
                set_language(code)
                self.assertIn("ctx 59.3% 593k/1.00M | 5h 13% ↻3h25m | 7d 68% ↻1d23h", editor.brief_status("|", 6))
        set_language("ja")
        editor.quota_resets = {"5h": now - 1}
        self.assertTrue(editor.usage(True).endswith("5h 13% | 7d 68%"))
        review.agent.session = "a"
        review.agent.notification("session/update", {
            "sessionId": "a", "update": {"sessionUpdate": "usage_update", "used": 1200, "size": 1000000},
        })
        self.assertIn("ctx 0.1% 1.20k/1.00M", review.status("|"))
        design.agent.receive({"type": "assistant", "message": {
            "model": "sonnet", "usage": {"input_tokens": 1000, "cache_read_input_tokens": 6000,
                                        "cache_creation_input_tokens": 100, "output_tokens": 300},
        }})
        design.agent.receive({"type": "result", "subtype": "success", "modelUsage": {
            "sonnet": {"contextWindow": 200000, "inputTokens": 999999},
        }})
        self.assertIn("ctx 3.7% 7.40k/200k", design.status("|"))

    async def test_acp_asks_how_to_log_in_and_tries_again(self):
        member = self.team.members["extra"]
        needed, failed = ProtocolError("Authentication required"), ProtocolError("cancelled")
        needed.code = failed.code = -32000
        opened = {"protocolVersion": 1, "authMethods": [{"id": "key", "name": "API key"}, {"id": "web", "name": "Browser"}]}
        member.agent.request = AsyncMock(side_effect=[opened, needed, failed, {}, {"sessionId": "s"}])

        async def choose(number):
            while not self.team.questions:
                await asyncio.sleep(0)
            self.team.answer_question(next(iter(self.team.questions)), number)

        async with asyncio.timeout(3):
            opening = asyncio.create_task(member.agent.initialize())
            await choose("1")
            await asyncio.sleep(0)
            await choose("2")
            await opening
            self.assertEqual(member.agent.session, "s")
            self.assertEqual([call.args[1]["methodId"] for call in member.agent.request.await_args_list
                              if call.args[0] == "authenticate"], ["key", "web"])
            member.agent.request = AsyncMock(side_effect=[opened, needed])
            opening = asyncio.create_task(member.agent.initialize())
            await choose("3")
            with self.assertRaises(ProtocolError):
                await opening
            member.agent.request = AsyncMock(side_effect=[opened, needed])
            opening = asyncio.create_task(member.agent.initialize())
            while not self.team.questions:
                await asyncio.sleep(0)
            member.agent.connection_lost()
            with self.assertRaises(ProtocolError):
                await opening
        self.assertFalse(member.agent.pending)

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
                self.assertNotIn("client_composed", message)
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


    async def test_settings_apply_to_the_target_and_open_a_menu_without_a_value(self):
        claude = self.team.members["design"]
        claude.ready = True
        claude.agent.catalog = [{"value": "haiku", "displayName": "Haiku"}, {"value": "opus"}]
        claude.agent.control = AsyncMock(return_value={"model": "claude-opus"})
        self.team.command("@design")
        with patch("teamstream.OUTPUT", Display(Mock())):
            self.team.command("/model")
            await asyncio.gather(*self.team.command_tasks)
        menu = self.team.menu
        menu.type("op")
        menu.select(menu.choose())
        await asyncio.gather(*self.team.command_tasks)
        claude.agent.control.assert_awaited_with("set_model", timeout=20, model="opus")
        self.assertEqual(claude.model, "claude-opus")

        claude.agent.control = AsyncMock(return_value={"mode": "plan"})
        claude.permission_mode = "acceptEdits"
        self.team.cycle_mode()
        await asyncio.gather(*self.team.command_tasks)
        claude.agent.control.assert_awaited_with("set_permission_mode", timeout=12, mode="plan")
        self.assertIn("計画のみ", claude.status())

    async def test_codex_modes_narrow_the_sandbox_and_default_restores_the_users_policy(self):
        editor = self.team.members["editor"].agent
        started = {"approvalPolicy": "never", "sandboxPolicy": {"type": "dangerFullAccess"}, "approvalsReviewer": "user"}
        editor.permissions = started
        editor.run_turn = AsyncMock()
        await editor.set_mode("plan")
        await editor.prompt("調べて")
        params = editor.run_turn.call_args.args[1]
        self.assertEqual(params["sandboxPolicy"], {"type": "readOnly"})
        self.assertEqual(params["approvalsReviewer"], "user")
        self.assertIn("計画モード", params["input"][0]["text"])
        await editor.set_mode("auto")
        self.assertEqual(editor.overrides["sandboxPolicy"], {"type": "workspaceWrite"})
        await editor.set_mode("default")
        self.assertEqual(editor.overrides, started)

    async def test_instruction_after_a_mode_change_waits_for_a_turn_with_that_mode(self):
        editor = self.team.members["editor"]
        editor.ready = editor.active = True
        editor.agent.permissions = {"sandboxPolicy": {"type": "workspaceWrite"}}
        editor.agent.turn_result = Mock()
        editor.agent.interject = AsyncMock()
        await editor.agent.set_mode("plan")
        self.team.command("@editor 調べて")
        editor.agent.interject.assert_not_called()
        self.assertEqual(editor.prompts.popleft(), "調べて")

    async def test_waiting_work_can_start_now_and_clear_does_not_wait(self):
        started, hold, second = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def first(_):
            started.set()
            await hold.wait()

        async def other(_):
            second.set()

        self.connect("editor", first)
        design = self.connect("design", other)
        design.agent.clear = AsyncMock()
        self.team.command("@editor 長い作業")
        await asyncio.wait_for(started.wait(), 1)
        self.team.command("/clear @design")
        self.team.command("@design 別の作業")
        while not design.waiting_for_workspace:
            await asyncio.sleep(0)
        design.agent.clear.assert_awaited_once()
        self.assertFalse(second.is_set())
        self.team.command("/now")
        await asyncio.wait_for(second.wait(), 1)
        hold.set()

    async def test_acp_mode_and_effort_use_the_advertised_options(self):
        agent = self.team.members["review"].agent
        agent.session = "s"
        agent.options = [{"id": "mode", "category": "mode", "options": [{"value": "accept-edits"}, {"value": "plan"}]},
                         {"id": "level", "category": "thought_level", "options": [{"value": "low"}]}]
        agent.request = AsyncMock(return_value={})
        await agent.set_mode("acceptEdits")
        self.assertEqual(agent.request.call_args.args[1]["value"], "accept-edits")
        with self.assertRaises(ProtocolError):
            await agent.set_mode("auto")
        with self.assertRaises(ProtocolError):
            await agent.set_effort("max")

    async def test_acp_tool_kinds_decide_what_stays_in_the_conversation(self):
        agent = self.team.members["review"].agent
        agent.session, agent.emit = "s", Mock()
        for kind, event in (("read", ("lookup", "a.py")), ("edit", ("tool", "変更 a.py")), ("execute", ("tool", "ツール a.py"))):
            agent.notification("session/update", {"sessionId": "s", "update": {
                "sessionUpdate": "tool_call", "title": "a.py", "kind": kind}})
            agent.emit.assert_called_with(*event)

    async def test_agy_starts_in_auto_mode_unless_the_user_chose_another(self):
        agent = self.team.members["review"].agent
        self.assertTrue(agent.automatic)
        agent.session = "s"
        agent.request = AsyncMock(return_value={})
        option = {"id": "mode", "category": "mode", "currentValue": "default",
                  "options": [{"value": "default"}, {"value": "auto"}]}
        await agent.begin_session({"configOptions": [option]})
        self.assertEqual(agent.request.call_args.args[1]["value"], "auto")
        self.assertEqual(self.team.members["review"].permission_mode, "auto")
        agent.request.reset_mock()
        agent.mode = None
        await agent.begin_session({"configOptions": [{**option, "currentValue": "plan"}]})
        agent.request.assert_not_called()
        manual = Team(self.path, self.book, False, [("review", Agy, [])], self.socket, claude_auto=False)
        self.assertFalse(manual.members["review"].agent.automatic)

    async def test_clear_introduces_the_team_again_in_the_new_conversation(self):
        claude = self.team.members["design"]
        claude.agent.prompt = AsyncMock()
        await claude.work("一つ目")
        await claude.work("二つ目")
        self.assertEqual(claude.agent.prompt.call_args.args[0], "二つ目")
        self.team.command("@design /clear")
        self.assertIsNotNone(claude.prompts.popleft())
        await claude.clear()
        claude.agent.prompt.assert_awaited_with("/clear")
        await claude.work("三つ目")
        self.assertIn("あなたの名前は design", claude.agent.prompt.call_args.args[0])

    async def test_shell_output_is_added_to_the_next_instruction_once(self):
        editor = self.team.members["editor"]
        editor.agent.prompt = AsyncMock()
        self.team.command("!echo marker; exit 3")
        await asyncio.gather(*self.team.shell_tasks)
        await editor.work("直して")
        sent = editor.agent.prompt.call_args.args[0]
        self.assertIn("$ echo marker; exit 3\nmarker\n終了コード 3", sent)
        self.assertEqual(user_text(sent), "直して")
        await editor.work("次")
        self.assertNotIn("marker", editor.agent.prompt.call_args.args[0])

    async def test_stop_kills_a_running_shell_command(self):
        self.team.command("!sleep 30")
        await asyncio.sleep(0.05)
        task, = self.team.shell_tasks
        self.team.stop_all()
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
        self.assertTrue(task.cancelled())

    async def test_long_shell_output_keeps_both_ends(self):
        code, output = await run_shell("echo first; seq 20000; echo last", self.path)
        self.assertEqual(code, 0)
        self.assertTrue(output.startswith("first") and output.endswith("last"))
        self.assertIn("省略", output)
        self.assertLess(len(output), 31_000)

    async def test_plan_feedback_rejects_the_plan_after_delivering_the_feedback(self):
        claude = self.team.members["design"]
        claude.ready = claude.active = True
        claude.agent.write = Mock()
        claude.agent.interject = AsyncMock(side_effect=lambda _: claude.agent.write.assert_not_called())
        claude.agent.control_request({"request_id": "plan", "request": {
            "subtype": "can_use_tool", "tool_name": "ExitPlanMode", "input": {"plan": "1. 変更する"}}})
        self.assertIn("1. 変更する", self.team.approval_banner()[1])
        self.team.command("@design テストも計画に入れて")
        await asyncio.gather(*claude.interjections)
        self.assertEqual(claude.agent.write.call_args.args[0]["response"]["response"]["behavior"], "deny")
        self.assertFalse(self.team.approvals)

    async def test_pending_approval_yields_to_other_ais_and_to_a_new_instruction(self):
        waiting, other_started, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def ask(_):
            design.agent.control_request({"request_id": "write", "request": {
                "subtype": "can_use_tool", "tool_name": "Write", "input": {"file_path": "a", "content": "x"}}})
            waiting.set()
            await finish.wait()

        async def work(_):
            other_started.set()

        design = self.connect("design", ask)
        design.agent.write = Mock()
        design.agent.interject = AsyncMock(side_effect=lambda _: design.agent.write.assert_not_called())
        self.connect("editor", work)
        self.team.command("@design 書いて")
        await asyncio.wait_for(waiting.wait(), 1)
        self.team.command("@editor 別の作業")
        await asyncio.wait_for(other_started.wait(), 1)
        self.team.command("@design やめて別の方法で")
        await asyncio.gather(*design.interjections)
        self.assertEqual(design.agent.write.call_args.args[0]["response"]["response"]["behavior"], "deny")
        self.assertFalse(self.team.approvals)
        self.assertTrue(self.team.turn_lock.locked())
        finish.set()

    async def test_cli_commands_files_and_unknown_commands_are_told_apart(self):
        claude = self.team.members["design"]
        claude.agent.commands = {"context": "使用量"}
        self.team.command("@design")
        self.team.command("/context")
        self.assertEqual(claude.prompts.popleft(), "/context")
        self.team.command("/unknown")
        self.assertFalse(claude.prompts)
        self.team.command("/etc/hosts を説明して")
        self.assertEqual(claude.prompts.popleft(), "/etc/hosts を説明して")
        (self.path / "a.py").touch()
        self.team.command("@a.py を説明して")
        self.assertEqual(claude.prompts.popleft(), "@a.py を説明して")
        self.assertEqual(await project_files(self.path), ("a.py",))

    async def test_reads_are_grouped_and_the_question_follows_the_reply(self):
        display = Display(Mock())
        claude = self.team.members["design"]

        async def prompt(_):
            for name in ("a.py", "b.py", "a.py"):
                claude.emit("lookup", name)
            claude.emit("tool", "Bash npm test")
            claude.emit("tool", "失敗\nexit 1")
            self.assertNotIn("npm test", claude.brief_status("|", 6))
            claude.emit("text", ("1", "できました。\n[[question: 公開しますか？]]"))

        claude.agent.prompt = prompt
        with patch("teamstream.OUTPUT", display), patch("teamstream.show", wraps=show):
            await claude.work("確認して")
        rows = [visible(row) for row in display.drain(60)]
        positions = [next(i for i, row in enumerate(rows) if text in row) for text in
                     ("● design 調査 a.py、b.py · 実行 npm test · 失敗 1件", "できました。", "━━ ↑ design の回答", "質問 #1 · design")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(claude.last_reply, "できました。\n[[question: 公開しますか？]]")

    async def test_ctrl_t_sends_a_priority_request_to_the_current_target(self):
        terminal = Mock()
        terminal.size.return_value = (24, 70)
        review = self.team.members["review"]
        review.ready = review.active = True
        review.agent.interrupt = AsyncMock(return_value=True)
        review.agent.interject = AsyncMock()
        terminal.read_key.side_effect = ["\t", "至急こちらを", "\x14", None, Key.EOF]
        with patch("teamstream.OUTPUT", Display(terminal)):
            await screen_console(self.team, SimpleNamespace())
        await review.stop_task
        review.agent.interrupt.assert_awaited_once()
        review.agent.interject.assert_not_called()
        self.assertEqual(review.prompts.popleft().instruction, "至急こちらを")
        self.assertFalse(self.team.members["editor"].prompts)

    async def test_work_from_another_ai_does_not_overrule_open_questions(self):
        editor = self.team.members["editor"]
        editor.ready = editor.active = True
        editor.agent.interject = AsyncMock()
        self.team.add_question(editor, text_questions("[[question: 残しますか？]]"), Mock(), "native", Mock())
        self.team.publish("design", "AI依頼", "editor", "調べてください")
        self.assertEqual(len(self.team.questions), 1)
        editor.agent.interject.assert_not_called()
        self.assertEqual(editor.prompts[0].note.text, "調べてください")

    async def test_the_team_is_the_first_target(self):
        team = Team(self.path, self.book, True, [("editor", Codex, []), ("review", Agy, [])], self.socket)
        targets = [team.input_target()]
        for _ in range(4):
            team.cycle_target()
            targets.append(team.input_target())
        self.assertEqual(targets, ["チームで協力", "editor", "review", "全員が別々に", "チームで協力"])
        alone = Team(self.path, self.book, True, [("editor", Codex, [])], self.socket)
        self.assertEqual(alone.input_target(), "editor")
        self.assertEqual(alone.target_hint(), "")

    async def test_tab_cycles_the_target_and_priority_changes_separately(self):
        terminal = Mock()
        terminal.size.return_value = (24, 70)
        keys = iter(["下書き", None, "\t", None, "\t", None, Key.F4, None, Key.EOF])
        terminal.read_key.side_effect = lambda: next(keys)
        with patch("teamstream.OUTPUT", Display(terminal)):
            await screen_console(self.team, SimpleNamespace())
        prompts = [visible(call.args[1][-1]) for call in terminal.update.call_args_list]
        self.assertEqual(list(dict.fromkeys(prompts))[-3:],
                         ["editor> 下書き", "review> 下書き", "design> 下書き"])
        self.assertEqual(list(self.team.members), ["review", "design", "extra", "editor"])
        self.team.command("/order @extra @editor")
        self.assertEqual(list(self.team.members), ["extra", "editor", "review", "design"])
        self.assertEqual(self.team.input_target(), "design")
        self.team.cycle_target()
        self.assertEqual(self.team.input_target(), "全員が別々に")
        self.assertIn("比較", self.team.target_hint())
        self.team.command("意見をください")
        self.assertTrue(all(member.prompts.popleft() == "意見をください" for member in self.team.members.values()))
        self.team.command("/clear")
        self.assertFalse(any(member.prompts for member in self.team.members.values()))
        self.team.cycle_target()
        self.assertEqual(self.team.input_target(), "チームで協力")
        self.assertIn("extra が計画 → editor・review・design がレビュー", self.team.team_roles().describe())
        self.assertIn("extra が一人で始めます", self.team.target_hint())
        with patch.object(self.team, "start_teamwork") as start:
            self.team.command("直してください")
        start.assert_called_once_with("直してください", raw_input="直してください", together=True,
                                      long=float("inf"), short=False)
        self.team.cycle_target()
        self.assertEqual(self.team.input_target(), "extra")
        self.assertEqual(self.team.target_hint(), "")
        self.team.command("/team")
        self.assertEqual(self.team.input_target(), "チームで協力")
        self.team.command("@all")
        self.assertEqual(self.team.input_target(), "全員が別々に")
        self.team.command("@review")
        self.assertEqual(self.team.input_target(), "review")
        self.team.members = {"review": self.team.members["review"]}
        self.team.cycle_target()
        self.assertEqual(self.team.input_target(), "review")

    async def test_screen_completes_a_picked_command_and_searches_old_input(self):
        terminal = Mock()
        terminal.size.return_value = (24, 70)
        self.team.input_history.extend(["古い依頼", "新しい依頼"])
        keys = iter(["/", "s", "t", "a", None, None, Key.DOWN, "\r", None, None, "\r",
                     "\x12", "古", "\r", None, None, "\r", None, Key.EOF])
        terminal.read_key.side_effect = lambda: next(keys)
        with patch("teamstream.OUTPUT", Display(terminal)), patch.object(self.team, "command", return_value=True) as command:
            await screen_console(self.team, SimpleNamespace())
        self.assertEqual([call.args[0] for call in command.call_args_list], ["/status ", "古い依頼"])

    def test_input_history_is_kept_across_sessions(self):
        path = self.path / "input.jsonl"
        self.team.load_input_history(path)
        self.team.command("@editor 次を直して")
        self.team.keep_input("!true")
        other = Team(self.path, self.book, False, [], self.socket)
        other.load_input_history(path)
        self.assertEqual(list(other.input_history), ["@editor 次を直して", "!true"])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)


class StatusAndResume(unittest.TestCase):
    def test_the_line_that_ends_the_work_is_left_out_of_the_conversation(self):
        entry = Entry("Fixed it.\n\n[[done]]", "codex", "message", 36, None, None)
        speech = Speech(entry)
        shown = [*speech.feed("Fixed it.\n\n[[do"), *speech.preview()]
        shown += speech.feed("ne]]", final=True)
        self.assertEqual([line.text for line in shown if line.text], ["▸ codex", "Fixed it."])
        self.assertEqual(entry.body(), "Fixed it.")
        reply = [line.text for line in entry.reply_lines(36)]
        self.assertNotIn("[[done]]", reply)
        self.assertEqual(reply[reply.index("Fixed it.") + 1], "")
        entry.text = "It goes on until [[done]] is written."
        self.assertIn("It goes on until [[done]] is written.", [line.text for line in Entry.formatted(entry.body())])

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
        self.assertEqual("".join(visible(line) for line in rows), "x86_64 **文字** と 推奨です")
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
        display.settle("editor", "reply", "editor の回答")
        live = display.drain(36)
        display.set_view("history")
        history = display.drain(36)
        for rows in (live, history):
            pretty = [visible(row) for row in rows]
            self.assertIn("開く", pretty)
            self.assertIn("  扱い  専用領域に反映", pretty)
            self.assertIn("  資料  API資料", pretty)
            self.assertIn("a|b", pretty)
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

    def test_diagram_keeps_spacing_and_literal_markup(self):
        for marker in ("```", "'''"):
            with self.subTest(marker=marker):
                display = Display(Mock())
                diagram = ["  初回", "    │", "", "  └─ **ARM64**", "~~~"]
                display.write("\n".join([marker + "text", *diagram, marker, "**本文**"]), kind="message")
                self.assertEqual([visible(row) for row in display.drain(24)], [
                    "── text " + "─" * 16, *diagram, "─" * 24, "", "本文",
                ])

    def test_table_like_text_inside_code_is_literal(self):
        display = Display(Mock())
        display.write("~~~\n| a | b |\n| --- | --- |\n| x | y |\n~~~", kind="message")
        self.assertEqual([visible(row) for row in display.drain(50)], ["─" * 50, "| a | b |", "| --- | --- |", "| x | y |", "─" * 50])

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
        display.view = "all"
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
        note_rows = [visible(row) for row in display.drain(50)]
        display.set_view("editor")
        display.drain(50)
        display.delta("editor", "reply", "[editor · sonnet] 返信",
                      "## 結果\n本文\n\n~~~python\n# コメント\n~~~", 2, "sonnet", "message")
        display.finish_live()
        rows = display.drain(50)
        self.assertEqual(note_rows, ["[利用者 / 判断]", "既存の形式を維持", ""])
        self.assertEqual([visible(line) for line in rows], [
            "[editor · sonnet] 返信", "結果", "本文", "",
            "── python " + "─" * 40, "# コメント", "─" * 50, "",
        ])
        self.assertTrue(all(rows[i].startswith("\x1b[1m") for i in (0, 1)))
        self.assertEqual(rows[5], "# コメント")
        self.assertIn("\x1b[35msonnet\x1b[39m", rows[0])
        display.set_view("all")
        self.assertEqual([visible(row) for row in display.drain(50)], ["── 全体 ──", "ツールの出力"])

    def test_thoughts_can_be_toggled_separately_from_tool_logs(self):
        display = Display(Mock())
        display.write("CLIの思考要約", "codex", "thought")
        display.write("ツールの出力", "codex", "activity")
        self.assertEqual(display.drain(50), [])
        display.toggle_thoughts()
        self.assertEqual(display.drain(50), [])
        display.write("新しい要約", "codex", "thought")
        rows = [visible(row) for row in display.drain(50)]
        self.assertIn("新しい要約", rows)
        self.assertNotIn("ツールの出力", rows)
        display.toggle_thoughts()
        display.write("次の要約", "codex", "thought")
        self.assertNotIn("次の要約", display.drain(50))

    def test_opening_thoughts_shows_reasoning_in_other_views(self):
        for view in ("notes", "history"):
            with self.subTest(view=view):
                display = Display(Mock())
                display.write("公開された要約", "codex", "thought")
                display.open_view(view)
                self.assertEqual(list(display.page.build()), [])
                display.toggle_thoughts()
                self.assertIn("公開された要約", [line.text for line in display.page.build()])


    def test_chat_sets_the_reply_apart_from_the_steps_before_it(self):
        terminal = Mock()
        terminal.size.return_value = (20, 40)
        display = Display(terminal)
        display.delta("claude", "1", "[claude] 返信", "設定を確認します。\n次に試験です。", 2, kind="message")
        display.paint([("", 0, None)], "", 0)
        log, overlay, *_ = terminal.update.call_args.args
        self.assertEqual([visible(row) for row in log], ["▸ claude", "設定を確認します。"])
        self.assertEqual(overlay[0], "次に試験です。")
        display.boundary("claude", "1")
        display.delta("claude", "2", "[claude] 返信", "## 結論\n直しました。\n[[memo: 共有済み]]", 2, kind="message")
        display.boundary("claude", "2")
        display.delta("claude", "3", "[claude] 返信", "[[memo: 補足]]", 2, kind="message")
        display.boundary("claude", "3")
        display.settle("claude", "reply", "claude の回答  5秒")
        rows = display.drain(60)
        plain = [visible(row) for row in rows]
        self.assertEqual(plain[:4], ["次に試験です。", "", "▸ claude", "結論"])
        self.assertTrue(plain[5].startswith("━━ ↑ claude の回答  5秒 ━"))
        self.assertIn("\x1b[1;35m", rows[5])
        self.assertEqual(plain[6:], [""])

    def test_chat_keeps_every_line_as_it_is_written(self):
        display = Display(Mock())
        written = []
        text = "\n".join(f"説明{i}" for i in range(40)) + "\n[[memo: 途中の\n共有]]\n\n終わり\n"
        for char in text:
            display.delta("claude", "1", "[claude] 返信", char, 2, kind="message")
            written.append([visible(row) for row in display.drain(60)])
        self.assertTrue(all(len(rows) <= 4 for rows in written))
        rows = [row for part in written for row in part]
        self.assertEqual(rows[:41], ["▸ claude", *(f"説明{i}" for i in range(40))])
        self.assertEqual([row for row in rows[41:] if row], ["終わり"])
        display.boundary("claude")
        display.settle("claude")
        self.assertEqual(display.drain(60), [])

    def test_a_table_in_a_message_is_followed_by_one_empty_line(self):
        display = Display(Mock())
        display.delta("claude", "1", "[claude] 返信", "表\n\n| a | b |\n|---|---|\n| x | y |\n\n終わり\n", 2, kind="message")
        self.assertEqual([visible(row) for row in display.drain(40)], ["▸ claude", "表", "", "x", "  y", "", "終わり"])

    def test_lists_and_local_links_stay_readable_on_a_narrow_screen(self):
        display = Display(Mock())
        display.delta("agy", "1", "[agy] 返信",
                      "1. **形式が未定義**\n   - 設計（[`run.md`](file:///root/work/docs/run.md#L25-L70)）を参照、確認。\n"
                      "2. 次\n本文 [a.py](src/a.py:12) `[b](c.md)`\n# 結論", 3, kind="message")
        display.boundary("agy")
        rows = display.drain(25)
        self.assertEqual([visible(row) for row in rows], [
            "▸ agy", "1. 形式が未定義", "   - 設計（run.md:25-70）", "     を参照、確認。", "",
            "2. 次", "", "本文 a.py:12 [b](c.md)", "", "結論"])

    def test_rows_break_between_words_and_not_before_punctuation(self):
        for text, width in (("設定を確認しました。次", 18), ("read the common-runtime file", 12), ("x" * 30, 8), ("", 5)):
            rows = list(wrap_words(text, width))
            self.assertEqual("".join(rows), text)
            self.assertTrue(all(len(row) <= width for row in rows))
            self.assertFalse(any(row.startswith(("。", " ")) for row in rows))
        self.assertEqual(list(wrap_words("read the file", 10)), ["read the ", "file"])

    def test_the_conversation_is_printed_again_after_the_width_changed(self):
        terminal = Mock()
        terminal.size.return_value = (20, 60)
        display = Display(terminal)
        status = [("", 0, None)]
        with patch("terminal.time.monotonic", return_value=100.0) as clock:
            display.write("長い文章です。" * 6, "claude", "alert")
            display.paint(status, "", 0)
            terminal.size.return_value = (12, 60)
            clock.return_value = 110.0
            display.paint(status, "", 0)
            terminal.redraw.assert_not_called()
            terminal.size.return_value = (12, 30)
            display.paint(status, "", 0)
            clock.return_value = 111.0
            display.write("変更中の行", "claude", "alert")
            display.paint(status, "", 0)
            terminal.redraw.assert_not_called()
            clock.return_value = 113.0
            display.paint(status, "", 0)
            rows = [visible(row) for row in terminal.redraw.call_args.args[0]]
            self.assertEqual("".join(rows), "長い文章です。" * 6 + "変更中の行")
            self.assertTrue(all(len(row) <= 15 for row in rows))
            display.paint(status, "x", 1)
            terminal.redraw.assert_called_once()

    def test_other_output_goes_between_the_lines_of_a_message(self):
        display = Display(Mock())
        display.delta("claude", "1", "[claude] 返信", "一行目\n二行", 2, kind="message")
        display.delta("codex", "1", "[codex] 返信", "別の返信\n続", 1, kind="message")
        display.write("追加の依頼", kind="note", heading="[利用者]")
        display.delta("claude", "1", "[claude] 返信", "目\n", 2, kind="message")
        self.assertEqual([visible(row) for row in display.drain(40)],
                         ["▸ claude", "一行目", "[利用者]", "追加の依頼", "", "▸ claude の続き", "二行目"])
        display.boundary("claude")
        self.assertEqual([visible(row) for row in display.drain(40)], ["", "▸ codex", "別の返信"])
        display.delta("codex", "1", "[codex] 返信", "き", 1, kind="message")
        display.boundary("codex")
        display.settle("claude", "reply", "claude の回答")
        display.settle("codex", "reply", "codex の回答")
        rows = [visible(row).rstrip("━ ") for row in display.drain(40)]
        self.assertEqual(rows, ["続き", "━━ ↑ claude の回答", "", "━━ ↑ codex の回答", ""])

    def test_text_written_for_the_user_is_never_shortened_in_chat(self):
        display = Display(Mock())
        display.delta("codex", "1", "[codex] 返信", "\n".join(f"項目{i}" for i in range(9)), 1, kind="message")
        display.boundary("codex", "1")
        display.settle("codex", "stage", "codex の計画レビュー")
        rows = [visible(row) for row in display.drain(40)]
        self.assertIn("項目8", rows)
        display.delta("codex", "2", "[codex] 返信", "\n".join(f"説明{i}" for i in range(9)), 1, kind="message")
        display.boundary("codex", "2")
        display.settle("codex")
        rows = display.drain(40)
        self.assertEqual([visible(row) for row in rows], ["▸ codex", *(f"説明{i}" for i in range(9))])
        self.assertFalse(any("\x1b[38;5;244m" in row for row in rows))

    def test_tool_calls_are_summarized_in_chat_only(self):
        cwd = Path("/work")
        edit = claude_tool("Edit", {"file_path": "/work/a.py", "old_string": "x\ny = 1\nz", "new_string": "x\ny = 2\nz"}, cwd)
        self.assertEqual(edit, "Edit a.py\n- y = 1\n+ y = 2")
        self.assertEqual(claude_tool("Bash", {"command": "npm test"}, cwd), "Bash npm test")
        self.assertIsNone(claude_tool("AskUserQuestion", {}, cwd))
        self.assertEqual(codex_tool({"type": "commandExecution", "command": "/usr/bin/zsh -lc 'git status'"}, cwd),
                         "コマンド git status")
        display = Display(Mock())
        display.write("● claude " + edit, "claude", "tool")
        rows = display.drain(50)
        self.assertEqual([visible(row) for row in rows], ["● claude Edit a.py", "- y = 1", "+ y = 2"])
        self.assertTrue(all(row.startswith("\x1b[38;5;244m") for row in rows))
        display.set_view("all")
        display.drain(50)
        display.write("● claude Bash ls", "claude", "tool")
        self.assertEqual(display.drain(50), [])

    def test_unknown_approval_fields_are_visible(self):
        text = codex_approval({"command": "curl x", "threadId": "t", "networkApprovalContext": {"host": "example.com"}})
        self.assertIn("curl x", text)
        self.assertIn("example.com", text)
        self.assertNotIn("threadId", text)

    def test_terminal_reads_a_split_paste_as_one_input(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        with patch("native_terminal.sys.stdin") as stdin:
            stdin.fileno.return_value, stdin.encoding = read, "utf-8"
            terminal = NativeTerminal()
        os.write(write, "\x1b[200~一行目\r二".encode())
        self.assertIsNone(terminal.read_key())
        os.write(write, "行目\x1b[201~\r".encode())
        self.assertEqual(terminal.read_key(), Paste("一行目\n二行目"))
        self.assertEqual(terminal.read_key(), "\r")
        self.assertIsNone(terminal.read_key())
        for code in (b"\x1b[1;2D", b"\x1b[1;130D", b"\x1b[1;2:1D", b"\x1b[d"):
            os.write(write, code)
            self.assertEqual(terminal.read_key(), Key.SHIFT_LEFT)
        os.write(write, b"\x1b[1;129D")
        self.assertEqual(terminal.read_key(), Key.LEFT)
        os.write(write, b"\x1b\r")
        self.assertEqual(terminal.read_key(), Key.NEWLINE)

    def test_word_movement(self):
        self.assertEqual(word_left("foo bar  ", 9), 4)
        self.assertEqual(word_right("foo bar", 3), 7)
        self.assertEqual(word_left("", 0), 0)


class LaunchSelection(unittest.TestCase):
    def test_claude_defaults_to_native_auto(self):
        socket = Path("/tmp/hook.sock")
        flags = claude_flags(socket, "test")
        self.assertEqual(flags[flags.index("--permission-mode") + 1], "auto")
        self.assertNotIn("--permission-mode", claude_flags(socket, "test", auto=False))

    def test_mention_cycles_and_history_restores_the_draft(self):
        completion = Completion()
        names = [("review", ""), ("research", ""), ("claude", "")]
        completion.update("@re", 3, names)
        self.assertEqual(completion.accept(), ("@review ", 8))
        completion.update("@review ", 8, names)
        self.assertEqual(completion.accept(), ("@research ", 10))
        completion.update("@research x", 11, names)
        self.assertIsNone(completion.accept())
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

    def test_sharing_is_on_until_the_user_turns_it_off(self):
        self.assertTrue(sharing_enabled({"share": False}))
        self.assertFalse(sharing_enabled({"share": False, "share_chosen": True}))
        self.assertTrue(sharing_enabled({"share": False, "share_chosen": True}, True))
        self.assertFalse(sharing_enabled({}, False))

    def test_terminal_picker_repeats_the_previous_session(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
            cwd = Path(folder)
            self.assertEqual(last_participants(cwd), ([], {}))
            workspace = Workspace(cwd)
            workspace.begin([("reviewer", Claude, ["claude"])], False, {"reviewer": "haiku"})
            workspace.notebook.touch()
            models = {}
            with patch("builtins.input", side_effect=[""]), patch("builtins.print"):
                chosen = choose_participants(cwd, models, last_participants(cwd))
            self.assertEqual([name for name, _, _ in chosen], ["reviewer"])
            self.assertEqual(models, {"reviewer": "haiku"})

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
    async def test_codex_model_refresh_timeout_is_not_shown(self):
        async def errors():
            yield b"ERROR codex_models_manager::manager: failed to refresh available models: request timed out\n"
            yield b"ERROR codex_models_manager::manager: failed to refresh available models: 401 Unauthorized\n"

        shown = []
        agent = Codex([], Path.cwd(), lambda kind, value: shown.append((kind, value)))
        agent.process = SimpleNamespace(stderr=errors())
        await agent.read_errors()
        self.assertEqual(len(shown), 1)
        self.assertIn("401 Unauthorized", shown[0][1])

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

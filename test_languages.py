import ast
import os
from pathlib import Path
import re
from string import Formatter
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from agents import Claude, Codex
from closing import closing_request
from i18n import DEFAULT, LANGUAGES, SOURCE, catalog, language, saved_language, set_language, tr
from questions import text_questions
import teamstream
from teamstream import NO_PLAN, Team, command_help, help_page, tool_text, localized, wants_to_continue
from terminal import Display, VIEW_LABELS
from workspace import TEMPLATES, init_team_rules

FOLDER = Path(__file__).parent
TRANSLATED = [code for code in LANGUAGES if code != SOURCE]
JAPANESE = re.compile(r"[ぁ-んァ-ヴ]")


def fields(text):
    return sorted({(name, spec) for _, name, spec, _ in Formatter().parse(text) if name is not None})


def literals():
    for path in FOLDER.glob("*.py"):
        if path.name.startswith(("test_", "messages_")):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr":
                if isinstance(node.args[0], ast.Constant):
                    yield node.args[0].value, len(node.args) - 1


class Languages(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(set_language, SOURCE)
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        state = patch.dict(os.environ, {"XDG_STATE_HOME": str(self.path / "state")})
        state.start()
        self.addCleanup(state.stop)

    def test_every_text_has_a_translation_with_the_same_fields(self):
        words = [*teamstream.MODE_LABELS.values(), *teamstream.SETTINGS.values(), *teamstream.ROLE_LABELS.values(),
                 *teamstream.TOOL_WORDS, *teamstream.NOTE_WORDS.pattern.split("|"), *VIEW_LABELS.values(),
                 NO_PLAN, teamstream.TEAM_FINAL, teamstream.TOGETHER, teamstream.HELP_STAGE]
        for code in TRANSLATED:
            for text, count in [*literals(), *((word, 0) for word in words)]:
                with self.subTest(code=code, text=text):
                    translated = catalog(code).TEXT[text]
                    self.assertNotRegex(translated, JAPANESE)
                    if count:
                        self.assertEqual(fields(translated), fields(text))

    def test_help_lists_the_same_commands_in_every_language(self):
        expected = list(command_help(help_page()))
        self.assertIn("lang", expected)
        for code in TRANSLATED:
            set_language(code)
            self.assertEqual(list(command_help(help_page())), expected)
            self.assertNotRegex(help_page(), JAPANESE)
            for line in help_page().splitlines():
                self.assertFalse(line.startswith("  /") and not line.isascii() and "  " not in line.strip(), line)

    def test_every_readme_has_the_same_sections_and_commands(self):
        def outline(name):
            text = (FOLDER / name).read_text(encoding="utf-8")
            lines = text.splitlines()
            commands = {found for code in re.findall(r"`([^`\n]+)`", text) for found in re.findall(r"(?:^| )(/[a-z-]+|--[a-z-]+)", code)}
            return ([line.split()[0] for line in lines if line.startswith("#")],
                    sum(line.startswith("|") for line in lines), sum(line.startswith("- ") for line in lines), commands)

        # README.md is the English one, the first that GitHub shows.
        expected = outline("README.md")
        for name in ("README.ja.md", "README.zh.md"):
            with self.subTest(name=name):
                self.assertEqual(outline(name), expected)
        for name in ("README.md", "README.zh.md"):
            with self.subTest(name=name):
                self.assertNotRegex((FOLDER / name).read_text(encoding="utf-8").replace("日本語", ""), JAPANESE)

    def make_team(self):
        team = Team(self.path, Mock(), True, [("claude", Claude, []), ("codex", Codex, [])], self.path / "hook.sock")
        for member in team.members.values():
            member.ready = True
        return team

    def test_english_is_used_until_a_language_is_chosen(self):
        self.assertEqual((DEFAULT, saved_language()), ("en", "en"))

    def test_lang_switches_the_screen_and_is_kept(self):
        team = self.make_team()
        with patch("teamstream.show") as show:
            team.command("/lang en")
            self.assertEqual(show.call_args.args[0], "Display language: English")
            team.command("/lang 日本語")
            self.assertIn("/lang [ja | en | zh]", show.call_args.args[0])
        self.assertEqual((language(), saved_language()), ("en", "en"))
        self.assertIn("idle", team.members["codex"].status())
        self.assertIn("idle", team.members["codex"].brief_status("|", 6))
        self.assertIn("sharing ON", team.status_lines("|")[0][0])
        set_language("zh")
        self.assertIn("空闲", team.members["codex"].status())
        self.assertEqual(dict(team.available_commands())["quit"], "退出")

    def test_lang_without_a_value_opens_the_list(self):
        team = self.make_team()
        with patch("teamstream.OUTPUT", Display(Mock())):
            team.command("/lang")
            team.menu.move(1)
            team.menu.select(team.menu.choose())
        self.assertEqual(language(), "en")

    async def test_the_ai_is_told_which_language_to_use_again_after_a_change(self):
        team = self.make_team()
        member = team.members["codex"]
        member.agent.prompt = AsyncMock()
        with patch("teamstream.show"):
            for code, expected in (("ja", None), ("ja", ""), ("en", "in English"), ("en", ""), ("zh", "简体中文")):
                set_language(code)
                await member.work("work")
                prompt = member.agent.prompt.call_args.args[0]
                if expected:
                    self.assertIn(expected, prompt)
                elif expected == "":
                    self.assertTrue(prompt.startswith("work"))

    def test_markers_of_an_ai_are_recognized_in_every_language(self):
        for reply in ("残りあり\n続けます", "More to do.", "还有剩余工作"):
            self.assertTrue(wants_to_continue(reply), reply)
        for reply in ("終わりました\n[[done]]", "Done.\n[[DONE]]", "完成了\n[[done]]"):
            self.assertFalse(wants_to_continue(reply), reply)

    def test_words_of_the_app_are_translated_but_not_the_content(self):
        set_language("en")
        self.assertEqual(tool_text("変更 src/変更.py\n+ 変更 した"), "Changes src/変更.py\n+ 変更 した")
        self.assertEqual(localized("12:00:00 [利用者 → codex / 判断"), "12:00:00 [You → codex / decision")
        self.assertEqual(tr("{0} の回答", "{codex}"), "Answer from {codex}")

    def test_short_closing_requests(self):
        for text, kind in (
            ("Stop everything", "stop"), ("please stop now", "stop"), ("hand off and push", "handoff"),
            ("Wrap up and commit the changes", "handoff"), ("commit and push", "ship"), ("全部停止", "stop"),
            ("交接并推送", "handoff"), ("提交并推送", "ship"), ("请停止所有工作", "stop"),
            ("don't stop", None), ("stop the server when it fails", None), ("commit message を直して", None),
            ("finish the work", None), ("不要停止", None), ("停止后告诉我", None), ("实现停止按钮", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(closing_request(text), kind)

    def test_direct_questions(self):
        for text in ("Which option do you prefer?", "是否保留旧设置？", "Done.\n\n## Open questions\n1. Keep it?",
                     "## 待确认事项\n- 端口号"):
            self.assertEqual(len(text_questions(text)), 1, text)
        for text in ("All tests pass.", "## 问题\n- 已修复崩溃", "Why did it fail? A typo."):
            self.assertFalse(text_questions(text), text)

    def test_rules_template_follows_the_language(self):
        for code in LANGUAGES:
            set_language(code)
            path = self.path / f"{code}.md"
            init_team_rules(path)
            self.assertEqual(path.read_text(encoding="utf-8"), (FOLDER / TEMPLATES[code]).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

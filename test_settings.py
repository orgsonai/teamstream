"""The permission modes and efforts that the next start takes over."""
import asyncio
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from agents import Agy, Claude, Codex, ProtocolError
from teamstream import Team
from workspace import Workspace

AIS = [("claude", Claude, ["claude"]), ("codex", Codex, ["codex"]), ("agy", Agy, ["agy"])]


class KeptSettings(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        for change in (patch.dict(os.environ, {"XDG_STATE_HOME": str(self.path / "state")}), patch("teamstream.show")):
            change.start()
            self.addCleanup(change.stop)

    def start(self, configuration=AIS, resume=False, **options):
        workspace = Workspace(self.path, resume=resume)
        workspace.begin(configuration, True)
        workspace.notebook.touch()
        team = Team(self.path, Mock(), True, configuration, self.path / "hook.sock", workspace, **options)
        for member in team.members.values():
            member.ready = True
            member.agent.set_mode = AsyncMock()
            member.agent.set_effort = AsyncMock()
        return team

    async def choose(self, team, *commands):
        for command in commands:
            team.command(command)
        await asyncio.gather(*team.command_tasks)

    async def test_a_new_conversation_and_a_resumed_one_take_over_the_choices(self):
        await self.choose(self.start(), "/mode @agy default", "/mode @codex plan", "/effort @codex high")
        # An AI that sits out one conversation keeps its choices for the one after it.
        self.start(AIS[:1])
        for resume in (False, None):
            team = self.start(resume=resume)
            for member in team.members.values():
                await member.restore_settings()
            team.members["agy"].agent.set_mode.assert_awaited_once_with("default")
            team.members["codex"].agent.set_mode.assert_awaited_once_with("plan")
            team.members["codex"].agent.set_effort.assert_awaited_once_with("high")
            team.members["claude"].agent.set_mode.assert_not_awaited()

    async def test_an_explicit_start_option_wins_for_the_ais_it_is_about(self):
        await self.choose(self.start(), "/mode @agy plan", "/mode @claude plan", "/mode @codex plan")
        members = self.start(keep_modes=False).members
        self.assertEqual([members[name].first_mode for name in ("claude", "codex", "agy")], [None, "plan", None])
        self.assertEqual(self.start().members["claude"].first_mode, "plan")

    async def test_claude_gets_its_effort_as_an_argument(self):
        claude = self.start().members["claude"]
        claude.agent.catalog = [{"value": "default", "supportedEffortLevels": ["low", "high"]}]
        await claude.keep_effort("/effort high")
        await claude.keep_effort("/effort unknown")
        agent = self.start().members["claude"].agent
        with patch("agents.Agent.open", new_callable=AsyncMock):
            await agent.open()
        self.assertEqual(agent.command[-1], "--effort=high")
        await claude.keep_effort("/effort auto")
        self.assertNotIn("effort", claude.workspace.preferences("claude", "claude"))

    async def test_an_approved_plan_does_not_start_in_plan_mode_again(self):
        team = self.start()
        claude = team.members["claude"]
        claude.emit("permission_mode", "acceptEdits")
        self.assertEqual(team.workspace.preferences("claude", "claude"), {})
        await self.choose(team, "/mode @claude plan")
        claude.emit("permission_mode", "plan")
        self.assertEqual(team.workspace.preferences("claude", "claude")["mode"], "plan")
        claude.emit("permission_mode", "acceptEdits")
        self.assertEqual(team.workspace.preferences("claude", "claude")["mode"], "acceptEdits")

    async def test_a_choice_that_no_longer_works_is_reported(self):
        await self.choose(self.start(), "/mode @codex plan", "/effort @codex high")
        codex = self.start().members["codex"]
        codex.agent.set_mode.side_effect = codex.agent.set_effort.side_effect = ProtocolError("no")
        codex.say = Mock()
        await codex.restore_settings()
        self.assertEqual([call.args[1] for call in codex.say.call_args_list], ["alert", "alert"])

    async def test_a_new_codex_model_and_another_type_of_ai_drop_the_effort(self):
        team = self.start()
        await self.choose(team, "/effort @codex high")
        self.assertEqual(team.workspace.preferences("codex", "claude"), {})
        team.members["codex"].agent.set_model = AsyncMock()
        await self.choose(team, "/model @codex new")
        self.assertNotIn("effort", team.workspace.preferences("codex", "codex"))


if __name__ == "__main__":
    unittest.main()

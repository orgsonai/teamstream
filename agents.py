import asyncio
from collections.abc import Callable
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import signal
import uuid

from quotas import claude_quota, codex_quota
from questions import parse_questions
from tool_view import claude_approval, claude_tool, codex_approval, codex_tool, failure, result_text


CLIENT = {"name": "teamstream", "title": "Teamstream", "version": "0.3.0"}


class ProtocolError(Exception):
    pass


class TurnInterrupted(Exception):
    pass


class Agent:
    can_steer = False
    can_interject = False
    command_pattern = None
    provider = ""
    previous_session = None
    requested_model = None

    def __init__(self, command: list[str], cwd: Path, emit: Callable):
        self.command = command
        self.cwd = cwd
        self.emit = emit
        self.process = None
        self.reader = None
        self.stderr = None
        self.closed = False
        self.turn_result = None

    async def open(self):
        self.process = await asyncio.create_subprocess_exec(
            *self.command, cwd=self.cwd, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=16 * 1024 * 1024,
        )
        self.reader = asyncio.create_task(self.read())
        self.stderr = asyncio.create_task(self.read_errors())
        await self.initialize()

    async def initialize(self):
        pass

    def is_command(self, text):
        return self.command_pattern is not None and self.command_pattern.match(text) is not None

    async def interrupt(self):
        raise ProtocolError("この接続は作業の中断に対応していません")

    async def interject(self, text):
        raise ProtocolError("この接続は作業中の追加指示に対応していません")

    async def compact(self):
        raise ProtocolError("この接続は会話の圧縮に対応していません")

    def write(self, message):
        if self.closed or self.process.stdin.is_closing():
            raise ProtocolError("CLI の接続が閉じています")
        self.process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode())

    async def read(self):
        try:
            async for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except (ValueError, UnicodeError):
                    self.emit("diagnostic", line.decode(errors="replace").rstrip())
                    continue
                if isinstance(message, dict):
                    try:
                        self.receive(message)
                    except (ValueError, KeyError, TypeError, AttributeError) as error:
                        name = message.get("method") or message.get("type") or "応答"
                        self.emit("diagnostic", f"{name} を表示できません: {error}")
        except (OSError, ValueError, ProtocolError, KeyError, TypeError) as error:
            self.emit("diagnostic", f"CLI の通信エラー: {error}")
        finally:
            self.closed = True
            self.connection_lost()
            self.emit("closed", None)

    async def read_errors(self):
        async for line in self.process.stderr:
            message = line.decode(errors="replace").rstrip()
            if (self.provider == "codex" and "Codex is ignoring " in message
                    and "unrecognized configuration setting" in message):
                message = "Codex の設定に未対応の項目があります。項目名は次の行を確認してください。"
            self.emit("diagnostic", message)

    def connection_lost(self):
        self.finish("CLI との接続が終了しました")

    def finish(self, error=None):
        if self.turn_result is None or self.turn_result.done():
            return
        if isinstance(error, TurnInterrupted):
            self.turn_result.set_exception(error)
        elif error:
            self.turn_result.set_exception(ProtocolError(error))
        else:
            self.turn_result.set_result(None)

    def activity(self, label, value):
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        self.emit("activity", (label, value[:12_000]))

    async def close(self):
        if self.process is None:
            return
        self.process.stdin.close()
        if self.process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    os.killpg(self.process.pid, signal.SIGKILL)
                await self.process.wait()
        for task in (self.reader, self.stderr):
            if task is not None:
                task.cancel()
        await asyncio.gather(
            *(task for task in (self.reader, self.stderr) if task is not None),
            return_exceptions=True,
        )


class RpcAgent(Agent):
    jsonrpc = {}

    def __init__(self, *args):
        super().__init__(*args)
        self.pending = {}
        self.sequence = 0

    def notify(self, method, params=None):
        self.write({**self.jsonrpc, "method": method, "params": params or {}})

    async def request(self, method, params, timeout=None):
        self.sequence += 1
        request_id = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        try:
            self.write({**self.jsonrpc, "id": request_id, "method": method, "params": params})
            return await asyncio.wait_for(future, timeout)
        finally:
            self.pending.pop(request_id, None)

    def receive(self, message):
        if "method" in message:
            if "id" in message:
                self.server_request(message)
            else:
                self.notification(message["method"], message.get("params") or {})
            return
        future = self.pending.get(message.get("id"))
        if future is None or future.done():
            return
        if "error" in message:
            future.set_exception(ProtocolError(message["error"].get("message", "要求エラー")))
        else:
            future.set_result(message.get("result") or {})

    def respond(self, request_id, result):
        self.write({**self.jsonrpc, "id": request_id, "result": result})

    def server_request(self, message):
        self.write({
            **self.jsonrpc, "id": message["id"],
            "error": {"code": -32601, "message": "Unsupported client request"},
        })
        self.emit("diagnostic", f"未対応のクライアント要求: {message['method']}")

    def connection_lost(self):
        for future in self.pending.values():
            if not future.done():
                future.set_exception(ProtocolError("CLI との接続が終了しました"))
        super().connection_lost()


class Codex(RpcAgent):
    can_steer = True
    can_interject = True
    provider = "codex"
    thread = None
    turn = None
    turn_ready = None

    async def initialize(self):
        await self.request("initialize", {"clientInfo": CLIENT}, timeout=20)
        self.write({"method": "initialized"})
        params = {"cwd": str(self.cwd)}
        method = "thread/start"
        if self.previous_session:
            method = "thread/resume"
            params["threadId"] = self.previous_session
        if self.requested_model:
            params["model"] = self.requested_model
        result = await self.request(method, params, timeout=30)
        self.thread = result["thread"]["id"]
        self.emit("model", result.get("model"))

    async def quota(self):
        return codex_quota(await self.request("account/rateLimits/read", {}, timeout=12))

    @staticmethod
    def input(text):
        return [{"type": "text", "text": text, "text_elements": []}]

    async def prompt(self, text):
        await self.run_turn("turn/start", {"threadId": self.thread, "input": self.input(text)})

    async def compact(self):
        await self.run_turn("thread/compact/start", {"threadId": self.thread})

    async def run_turn(self, method, params):
        self.turn_result = asyncio.get_running_loop().create_future()
        self.turn_ready = asyncio.Event()
        try:
            result = await self.request(method, params, timeout=30)
            if not self.turn_result.done() and result.get("turn"):
                self.begin_turn(result["turn"]["id"])
            self.emit("session", self.thread)
            await self.turn_result
        finally:
            self.turn_ready.set()
            if self.turn_result.done() and not self.turn_result.cancelled():
                self.turn_result.exception()
            self.turn_result.cancel()
            self.turn_result = None
            self.turn = None

    def begin_turn(self, turn_id):
        self.turn = turn_id
        self.turn_ready.set()

    async def interrupt(self):
        pending = self.turn_result
        if pending is None or pending.done():
            return False
        await asyncio.wait_for(self.turn_ready.wait(), 10)
        if self.turn_result is not pending or pending.done() or self.turn is None:
            return False
        await self.request("turn/interrupt", {"threadId": self.thread, "turnId": self.turn}, timeout=12)
        return True

    async def steer(self, text):
        if self.turn is None:
            raise ProtocolError("Codex のターンが始まるまで保留")
        await self.request("turn/steer", {
            "threadId": self.thread, "expectedTurnId": self.turn, "input": self.input(text),
        }, timeout=5)

    async def interject(self, text):
        if self.turn_result is None or self.turn_result.done():
            raise ProtocolError("Codex のターンは終了しています")
        await asyncio.wait_for(self.turn_ready.wait(), 10)
        await self.steer(text)

    def notification(self, method, params):
        if method == "account/rateLimits/updated":
            self.emit("quota", codex_quota(params))
            return
        if params.get("threadId") != self.thread:
            return
        match method:
            case "thread/tokenUsage/updated":
                usage = params.get("tokenUsage") or {}
                self.emit("context", ((usage.get("last") or {}).get("totalTokens"),
                                      usage.get("modelContextWindow")))
            case "serverRequest/resolved":
                if params.get("requestId") is not None:
                    self.emit("interaction_cancel", params["requestId"])
            case "item/agentMessage/delta":
                self.emit("text", (params["itemId"], params["delta"]))
            case "item/reasoning/summaryTextDelta":
                self.emit("thought_delta", (
                    (params["itemId"], params.get("summaryIndex")), "要約", params["delta"],
                ))
            case "item/plan/delta":
                self.emit("activity_delta", (params["itemId"], "計画", params["delta"]))
            case "item/commandExecution/outputDelta":
                self.emit("activity_delta", (params["itemId"], "出力", params["delta"]))
            case "item/started" | "item/completed":
                self.item(params["item"], method == "item/completed")
            case "model/rerouted":
                self.emit("model", params.get("toModel"))
            case "turn/started" if self.turn_result is not None and not self.turn_result.done():
                self.begin_turn(params["turn"]["id"])
            case "turn/completed" if params["turn"]["id"] == self.turn:
                self.turn = None
                turn = params["turn"]
                error = (turn.get("error") or {}).get("message") or f"Codex: {turn['status']}"
                if turn["status"] == "interrupted":
                    self.finish(TurnInterrupted())
                else:
                    self.finish(None if turn["status"] == "completed" else error)
            case "error":
                error = (params.get("error") or {}).get("message")
                if error:
                    self.emit("diagnostic", error)

    def item(self, item, completed):
        kind = item["type"]
        if kind == "agentMessage" and completed:
            self.emit("final_text", (item["id"], item.get("text", "")))
        elif completed:
            self.emit("activity_boundary", item["id"])
            if kind in {"commandExecution", "mcpToolCall", "dynamicToolCall", "fileChange"}:
                self.activity(kind, item.get("status") or "完了")
            if kind == "webSearch":
                self.emit("tool", codex_tool(item, self.cwd))
            if item.get("exitCode"):
                self.emit("tool", failure(item.get("aggregatedOutput") or "", f"終了コード {item['exitCode']}"))
            elif kind == "fileChange" and item.get("status") == "failed":
                self.emit("tool", failure("", "変更を適用できませんでした"))
        elif kind in {"commandExecution", "mcpToolCall", "dynamicToolCall", "fileChange", "webSearch"}:
            action = item.get("command") or item.get("tool") or item.get("query") or kind
            self.activity(kind, action)
            if kind != "webSearch":
                self.emit("tool", codex_tool(item, self.cwd))

    def server_request(self, message):
        request_id = message["id"]
        method = message["method"]
        params = message.get("params", {})
        if method == "item/tool/requestUserInput":
            questions = parse_questions(params.get("questions"), "id")
            if not questions:
                return super().server_request(message)

            def answer(answers):
                self.respond(request_id, {"answers": {key: {"answers": value} for key, value in answers.items()}})

            self.emit("question", (questions, answer, request_id, lambda reason: answer(
                {question.key: [reason] for question in questions},
            )))
        elif method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
            tool = "コマンド" if method.startswith("item/commandExecution/") else "ファイル変更"
            decisions = params.get("availableDecisions")
            always = None
            if not decisions or "acceptForSession" in decisions:
                always = lambda: self.respond(request_id, {"decision": "acceptForSession"})
            self.emit("approval", (codex_approval(params), lambda allow: self.respond(
                request_id, {"decision": "accept" if allow else "decline"},
            ), request_id, tool, always))
        elif method == "item/permissions/requestApproval":
            self.respond(request_id, {"permissions": {}, "scope": "turn"})
            self.emit("diagnostic", "Codex からの追加権限要求を却下しました")
        else:
            super().server_request(message)


class Acp(RpcAgent):
    jsonrpc = {"jsonrpc": "2.0"}
    provider = "acp"
    session = None
    model_ids = ()

    def __init__(self, *args):
        super().__init__(*args)
        self.available_commands = set()
        self.permission_requests = set()
        self.active_prompts = 0
        self.cancelling = False

    async def initialize(self):
        result = await self.request("initialize", {
            "protocolVersion": 1, "clientCapabilities": {}, "clientInfo": CLIENT,
        }, timeout=20)
        if result.get("protocolVersion") != 1:
            raise ProtocolError("このクライアントは ACP v1 に対応しています")
        params = {"cwd": str(self.cwd), "mcpServers": []}
        method = "session/new"
        if self.previous_session:
            capabilities = result.get("agentCapabilities") or {}
            if "resume" in (capabilities.get("sessionCapabilities") or {}) or self.provider == "agy":
                method = "session/resume"
            elif capabilities.get("loadSession"):
                method = "session/load"
            else:
                raise ProtocolError("この ACP エージェントは会話の再開に対応していません")
            params["sessionId"] = self.previous_session
        result = await self.request(method, params, timeout=30)
        self.session = result.get("sessionId") or self.previous_session
        if not self.session:
            raise ProtocolError("ACP が会話 ID を返しませんでした")
        self.model_ids = tuple(entry["modelId"] for entry in (result.get("models") or {}).get(
            "availableModels", []) if entry.get("modelId"))
        if self.requested_model:
            await self.select_model(result)
        else:
            self.model_info(result)

    @staticmethod
    def config_option(value, category):
        return next((option for option in value.get("configOptions") or []
                     if option.get("category") == category or option.get("id") == category), {})

    async def select_model(self, result):
        desired = self.requested_model
        option = self.config_option(result, "model")
        options = [choice["value"] for group in option.get("options") or []
                   for choice in group.get("options", [group]) if "value" in choice]
        if desired in options or desired == option.get("currentValue"):
            if desired != option.get("currentValue"):
                result = await self.request("session/set_config_option", {
                    "sessionId": self.session, "configId": option["id"], "value": desired,
                }, timeout=15)
                if self.config_option(result, "model").get("currentValue") != desired:
                    raise ProtocolError(f"ACP がモデル変更を確認しませんでした: {desired}")
            self.model_info(result)
            return
        if desired in self.model_ids:
            await self.request("session/set_model", {
                "sessionId": self.session, "modelId": desired,
            }, timeout=15)
            self.emit("model", desired)
            return
        available = ", ".join(dict.fromkeys([*options, *self.model_ids]))
        if available:
            raise ProtocolError(f"利用できないモデル: {desired}。選択肢: {available}")
        raise ProtocolError("この ACP エージェントはモデル選択を公開していません")

    def model_info(self, value):
        model = (value.get("models") or {}).get("currentModelId")
        if not model:
            model = self.config_option(value, "model").get("currentValue")
        self.emit("model", model)

    async def send_prompt(self, text, timeout=None):
        if not self.active_prompts:
            self.cancelling = False
        self.active_prompts += 1
        try:
            return await self.request("session/prompt", {
                "sessionId": self.session, "prompt": [{"type": "text", "text": text}],
            }, timeout=timeout)
        finally:
            self.active_prompts -= 1
            if not self.active_prompts:
                self.permission_requests.clear()

    async def prompt(self, text):
        result = await self.send_prompt(text)
        if result.get("stopReason") == "cancelled":
            raise TurnInterrupted()
        if result.get("stopReason") != "end_turn":
            raise ProtocolError(f"ACP: {result.get('stopReason', 'unknown')}")
        self.emit("session", self.session)

    async def interrupt(self):
        if not self.active_prompts:
            return False
        self.notify("session/cancel", {"sessionId": self.session})
        self.cancelling = True
        for request_id in tuple(self.permission_requests):
            self.cancel_permission(request_id)
        return True

    def cancel_permission(self, request_id):
        self.respond(request_id, {"outcome": {"outcome": "cancelled"}})
        self.permission_requests.discard(request_id)
        self.emit("interaction_cancel", request_id)

    async def compact(self):
        if "compact" not in self.available_commands:
            raise ProtocolError("この ACP 接続先は /compact を公開していません")
        await self.prompt("/compact")

    def notification(self, method, params):
        if method != "session/update":
            return
        update = params["update"]
        if update["sessionUpdate"] == "available_commands_update" and self.session in (None, params.get("sessionId")):
            self.available_commands = {item["name"] for item in update.get("availableCommands", [])}
            return
        if params.get("sessionId") != self.session:
            return
        match update["sessionUpdate"]:
            case "usage_update":
                self.emit("context", (update.get("used"), update.get("size")))
            case "agent_message_chunk" if update["content"]["type"] == "text":
                self.emit("session", self.session)
                self.emit("text", (update.get("messageId") or "acp", update["content"]["text"]))
            case "agent_thought_chunk" if update["content"]["type"] == "text":
                self.emit("thought_delta", (
                    "acp-thought", "進捗", update["content"]["text"],
                ))
            case "tool_call":
                self.emit("boundary", None)
                self.emit("thought_boundary", "acp-thought")
                title = update.get("title") or update.get("kind") or "実行"
                self.activity("ツール", title)
                self.emit("tool", f"ツール {title}")
            case "tool_call_update":
                detail = [item["content"].get("text", "") for item in update.get("content") or []
                          if item.get("type") == "content" and item["content"].get("type") == "text"]
                status = update.get("status", "")
                if status == "failed":
                    self.emit("tool", failure("\n".join(detail)))
                if detail or status:
                    self.activity(update.get("title") or "ツール", "\n".join([status, *detail]).strip())
            case "plan":
                self.activity("計画", "\n".join(item.get("content", "") for item in update["entries"]))
            case "config_option_update":
                self.model_info(update)
            case "current_model_update":
                self.emit("model", update.get("currentModelId"))

    def server_request(self, message):
        if message["method"] != "session/request_permission":
            return super().server_request(message)
        request_id = message["id"]
        params = message["params"]
        if self.cancelling:
            self.cancel_permission(request_id)
            return
        options = {option["kind"]: option["optionId"] for option in params["options"]}

        def respond(allow):
            option = options.get("allow_once" if allow else "reject_once")
            if allow and option is None:
                raise ProtocolError("この操作には今回のみ許可する選択肢がありません")
            outcome = {"outcome": "cancelled"}
            if option is not None:
                outcome = {"outcome": "selected", "optionId": option}
            self.respond(request_id, {"outcome": outcome})
            self.permission_requests.discard(request_id)

        self.permission_requests.add(request_id)
        call = params["toolCall"]
        details = [call.get("title") or "", *(json.dumps(call[key], ensure_ascii=False, indent=2)
                                               for key in ("rawInput", "content") if call.get(key))]
        self.emit("approval", ("\n".join(filter(None, details)) or str(call), respond, request_id, "ツール操作"))


class Agy(Acp):
    can_steer = True
    can_interject = True
    provider = "agy"

    def model_info(self, value):
        base = self.config_option(value, "model").get("currentValue")
        effort = self.config_option(value, "thought_level").get("currentValue")
        variant = f"{base}-{effort}"
        if variant in self.model_ids:
            self.emit("model", variant)
        else:
            super().model_info(value)

    async def steer(self, text):
        # Sending a second session/prompt during a turn is an agy extension.
        result = await self.send_prompt(text)
        if result.get("stopReason") == "cancelled":
            raise TurnInterrupted()
        if result.get("stopReason") == "refusal":
            raise ProtocolError(f"agy: {result['stopReason']}")

    async def interject(self, text):
        if not self.active_prompts:
            raise ProtocolError("agy のターンは終了しています")
        await self.steer(text)


class Claude(Agent):
    provider = "claude"
    can_interject = True
    command_pattern = re.compile(r"/[A-Za-z0-9_:-]+(?:\s|$)")
    streamed = False
    model = None

    def __init__(self, *args):
        super().__init__(*args)
        self.controls = {}
        self.interrupted_turn = None
        self.compacted = False
        self.last_result = ""
        self.replied = False
        self.prompt_id = None
        self.received = asyncio.Event()
        self.background = False
        self.queued = set()
        self.dismissed = set()

    def active_model(self, model):
        if isinstance(model, str) and model and model != "<synthetic>":
            self.model = model
            self.emit("model", model)

    def usage(self, usage):
        fields = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        counts = [usage.get(field) for field in fields]
        tokens = [value for value in counts if type(value) is int and value >= 0]
        if tokens:
            self.emit("context", (sum(tokens), None))

    async def open(self):
        if self.previous_session:
            self.command = [*self.command, "--resume", self.previous_session]
        if self.requested_model:
            self.command = [*self.command, f"--model={self.requested_model}"]
        await super().open()

    async def initialize(self):
        result = await self.control("initialize", timeout=20)
        self.emit("permission_mode", result.get("current_permission_mode"))

    async def control(self, subtype, *, timeout, stop_turn=None, **fields):
        future = asyncio.get_running_loop().create_future()
        request_id = str(uuid.uuid4())
        self.controls[request_id] = future, stop_turn
        try:
            self.write({"type": "control_request", "request_id": request_id, "request": {"subtype": subtype, **fields}})
            return await asyncio.wait_for(future, timeout)
        finally:
            self.controls.pop(request_id, None)

    def connection_lost(self):
        for future, _ in self.controls.values():
            if not future.done():
                future.set_exception(ProtocolError("Claude との接続が終了しました"))
        super().connection_lost()

    async def prompt(self, text):
        self.turn_result = asyncio.get_running_loop().create_future()
        self.streamed = False
        self.compacted = False
        self.last_result = ""
        self.replied = False
        self.received.clear()
        self.queued.clear()
        try:
            self.prompt_id = self.send_user(text, command=self.is_command(text))
            await self.turn_result
        finally:
            self.turn_result = None
            self.interrupted_turn = None
            self.prompt_id = None
            self.queued.clear()
            self.received.set()

    def send_user(self, text, *, command=False):
        message_id = str(uuid.uuid4())
        # The CLI reads client_composed text literally, so a slash command has to go without the flag.
        self.write({
            "type": "user", "uuid": message_id, "message": {"role": "user", "content": text},
            "parent_tool_use_id": None, "session_id": "", **({} if command else {"client_composed": True}),
        })
        return message_id

    async def interject(self, text):
        # The CLI reads a message sent during a turn at its next step, or starts another turn with it.
        # Its replayed uuid tells the two apart, so wait until this turn has shown that it replays them.
        turn = self.turn_result
        if turn is not None and not turn.done():
            await asyncio.wait_for(self.received.wait(), 10)
        if turn is None or turn.done() or self.turn_result is not turn or turn is self.interrupted_turn:
            raise ProtocolError("Claude のターンは終了しています")
        self.queued.add(self.send_user(text))

    async def interrupt(self):
        pending = self.turn_result
        if pending is None or pending.done():
            return False
        for message_id in tuple(self.queued):
            with suppress(ProtocolError):
                await self.control("cancel_async_message", timeout=12, message_uuid=message_id)
            self.queued.discard(message_id)
        if pending.done():
            return False
        await self.control("interrupt", timeout=12, stop_turn=pending)
        return True

    async def compact(self):
        await self.prompt("/compact 利用者の判断、未完了の作業、重要なファイルの参照を残してください")
        if not self.compacted:
            raise ProtocolError(self.last_result or "Claude から圧縮の完了通知がありませんでした")

    def receive(self, message):
        match message.get("type"):
            case "system":
                if message.get("subtype") == "init":
                    self.background = self.background or self.turn_result is None
                    self.active_model(message.get("model"))
                    self.emit("permission_mode", message.get("permissionMode"))
                    self.emit("session", message.get("session_id"))
                elif message.get("subtype") == "compact_boundary":
                    self.compacted = True
            case "rate_limit_event":
                self.emit("quota", claude_quota(message.get("rate_limit_info") or {}))
            case "stream_event" if not message.get("parent_tool_use_id"):
                event = message["event"]
                delta = event.get("delta", {})
                if event["type"] == "message_start":
                    self.streamed = False
                    if not message.get("parent_tool_use_id"):
                        current = event.get("message") or {}
                        self.active_model(current.get("model"))
                        self.usage(current.get("usage") or {})
                if (event["type"] == "content_block_start" and
                        event.get("content_block", {}).get("type") == "thinking"):
                    self.emit("thought", "応答を検討中")
                if event["type"] == "content_block_delta" and delta.get("type") == "text_delta":
                    self.streamed = self.replied = True
                    self.emit("text", (event["index"], delta["text"]))
                if event["type"] == "content_block_stop":
                    self.emit("boundary", event["index"])
            case "assistant":
                content = message["message"]
                model = content.get("model")
                if not message.get("parent_tool_use_id") and model != "<synthetic>":
                    self.active_model(model)
                    self.usage(content.get("usage") or {})
                for index, block in enumerate(content.get("content", [])):
                    if block["type"] == "tool_use":
                        self.activity(block.get("name", "ツール"), block.get("input") or {})
                        if not message.get("parent_tool_use_id"):
                            summary = claude_tool(block.get("name", "ツール"), block.get("input") or {}, self.cwd)
                            if summary:
                                self.emit("tool", summary)
                    if block["type"] == "text" and not message.get("parent_tool_use_id"):
                        if not self.streamed or model == "<synthetic>":
                            self.replied = True
                            self.emit("final_text", (index, block["text"]))
            case "user" if message.get("isReplay"):
                if message.get("uuid") == self.prompt_id:
                    self.received.set()
                self.queued.discard(message.get("uuid"))
            case "user":
                body = message.get("message", {}).get("content")
                if isinstance(body, list):
                    for block in body:
                        if block.get("type") == "tool_result":
                            self.activity("ツール結果", block.get("content") or "")
                            dismissed = block.get("tool_use_id") in self.dismissed
                            self.dismissed.discard(block.get("tool_use_id"))
                            if block.get("is_error") and not dismissed and not message.get("parent_tool_use_id"):
                                self.emit("tool", failure(result_text(block.get("content"))))
            case "result":
                # A turn the CLI began by itself can end after the next prompt was written.
                unrelated, self.background = self.background and not self.received.is_set(), False
                if unrelated:
                    return
                self.last_result = message.get("result") or ""
                if self.turn_result is not None and self.turn_result is self.interrupted_turn:
                    self.finish(TurnInterrupted())
                    return
                usage = message.get("modelUsage") or {}
                model_usage = usage.get(self.model)
                if model_usage is None and self.model:
                    model_usage = next((entry for entry in usage.values()
                                        if entry.get("canonicalModel") == self.model), None)
                if model_usage:
                    self.emit("context", (None, model_usage.get("contextWindow")))
                errors = message.get("errors") or []
                failed = message.get("is_error") or message.get("subtype") != "success"
                error = ((", ".join(map(str, errors)) or message.get("result")
                          or message.get("subtype") or "Claude CLI エラー") if failed else None)
                if not failed and not self.replied and self.last_result:
                    self.emit("final_text", ("result", self.last_result))
                if self.queued and self.turn_result is not None:
                    # An added instruction that missed this turn runs as the next one by itself.
                    if error:
                        self.emit("diagnostic", error)
                    return
                self.finish(error)
            case "control_request":
                self.control_request(message)
            case "control_response":
                response = message["response"]
                pending = self.controls.get(response["request_id"])
                if pending and not pending[0].done():
                    future, stop_turn = pending
                    if response["subtype"] == "success":
                        if stop_turn is not None and not stop_turn.done():
                            self.interrupted_turn = stop_turn
                        future.set_result(response.get("response") or {})
                    else:
                        future.set_exception(ProtocolError(str(response.get("error"))))
            case "control_cancel_request":
                if message.get("request_id") is not None:
                    self.emit("interaction_cancel", message["request_id"])

    def control_request(self, message):
        request = message["request"]
        request_id = message["request_id"]

        def send(subtype, **fields):
            self.write({"type": "control_response", "response": {
                "subtype": subtype, "request_id": request_id, **fields,
            }})

        if request["subtype"] != "can_use_tool":
            send("error", error="Unsupported control request")
            return

        tool = request["tool_name"]
        inputs = request["input"]
        if tool == "AskUserQuestion":
            questions = parse_questions(inputs.get("questions"), "question")
            if not questions:
                send("error", error="No valid questions")
                return

            def answer(answers):
                send("success", response={"behavior": "allow", "updatedInput": {
                    **inputs, "answers": {key: ", ".join(values) for key, values in answers.items()},
                }})

            def dismiss(reason):
                self.dismissed.add(request.get("tool_use_id"))
                send("success", response={"behavior": "deny", "message": reason})

            self.emit("question", (questions, answer, request_id, dismiss))
            return

        def respond(allow):
            result = {"behavior": "deny", "message": "利用者が拒否しました"}
            if allow:
                result = {"behavior": "allow", "updatedInput": inputs}
            send("success", response=result)

        suggestions = [{**item, "destination": "session"}
                       for item in request.get("permission_suggestions") or [] if isinstance(item, dict)]

        def always():
            send("success", response={"behavior": "allow", "updatedInput": inputs,
                                      "updatedPermissions": suggestions})

        self.emit("approval", (claude_approval(tool, inputs, self.cwd), respond, request_id, tool,
                               always if suggestions else None))

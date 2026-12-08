import asyncio
from collections.abc import Callable
from contextlib import suppress
import json
import os
from pathlib import Path
import signal
import uuid


CLIENT = {"name": "teamstream", "title": "Teamstream", "version": "0.1.0"}


class ProtocolError(Exception):
    pass


class Agent:
    can_steer = False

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
                    self.receive(message)
        except (OSError, ValueError, ProtocolError, KeyError, TypeError) as error:
            self.emit("diagnostic", f"CLI の通信エラー: {error}")
        finally:
            self.closed = True
            self.connection_lost()
            self.emit("closed", None)

    async def read_errors(self):
        async for line in self.process.stderr:
            self.emit("diagnostic", line.decode(errors="replace").rstrip())

    def connection_lost(self):
        self.finish("CLI との接続が終了しました")

    def finish(self, error=None):
        if self.turn_result is None or self.turn_result.done():
            return
        if error:
            self.turn_result.set_exception(ProtocolError(error))
        else:
            self.turn_result.set_result(None)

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
    thread = None
    turn = None

    async def initialize(self):
        await self.request("initialize", {"clientInfo": CLIENT}, timeout=20)
        self.write({"method": "initialized"})
        result = await self.request("thread/start", {"cwd": str(self.cwd)}, timeout=30)
        self.thread = result["thread"]["id"]

    @staticmethod
    def input(text):
        return [{"type": "text", "text": text, "text_elements": []}]

    async def prompt(self, text):
        self.turn_result = asyncio.get_running_loop().create_future()
        try:
            result = await self.request(
                "turn/start", {"threadId": self.thread, "input": self.input(text)}, timeout=30,
            )
            if not self.turn_result.done():
                self.turn = result["turn"]["id"]
            await self.turn_result
        finally:
            if self.turn_result.done() and not self.turn_result.cancelled():
                self.turn_result.exception()
            self.turn_result.cancel()
            self.turn_result = None
            self.turn = None

    async def steer(self, text):
        if self.turn is None:
            raise ProtocolError("Codex のターンが始まるまで保留")
        await self.request("turn/steer", {
            "threadId": self.thread, "expectedTurnId": self.turn, "input": self.input(text),
        }, timeout=5)

    def notification(self, method, params):
        if params.get("threadId") != self.thread:
            return
        if method == "item/agentMessage/delta":
            self.emit("text", (params["itemId"], params["delta"]))
        if method == "item/completed" and params["item"]["type"] == "agentMessage":
            self.emit("boundary", params["item"]["id"])
        if method == "turn/started" and self.turn_result is not None:
            self.turn = params["turn"]["id"]
        if method == "turn/completed" and params["turn"]["id"] == self.turn:
            self.turn = None
            status = params["turn"]["status"]
            self.finish(None if status == "completed" else f"Codex: {status}")

    def server_request(self, message):
        request_id = message["id"]
        method = message["method"]
        params = message.get("params", {})
        if method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
            self.emit("approval", (str(params), lambda allow: self.respond(
                request_id, {"decision": "accept" if allow else "decline"},
            )))
        elif method == "item/permissions/requestApproval":
            self.respond(request_id, {"permissions": {}, "scope": "turn"})
            self.emit("diagnostic", "Codex からの追加権限要求を却下しました")
        else:
            super().server_request(message)


class Acp(RpcAgent):
    jsonrpc = {"jsonrpc": "2.0"}
    session = None

    async def initialize(self):
        result = await self.request("initialize", {
            "protocolVersion": 1, "clientCapabilities": {}, "clientInfo": CLIENT,
        }, timeout=20)
        if result.get("protocolVersion") != 1:
            raise ProtocolError("このクライアントは ACP v1 に対応しています")
        result = await self.request("session/new", {"cwd": str(self.cwd), "mcpServers": []}, timeout=30)
        self.session = result["sessionId"]

    async def send_prompt(self, text, timeout=None):
        return await self.request("session/prompt", {
            "sessionId": self.session, "prompt": [{"type": "text", "text": text}],
        }, timeout=timeout)

    async def prompt(self, text):
        result = await self.send_prompt(text)
        if result.get("stopReason") != "end_turn":
            raise ProtocolError(f"ACP: {result.get('stopReason', 'unknown')}")

    def notification(self, method, params):
        if method != "session/update" or params.get("sessionId") != self.session:
            return
        update = params["update"]
        match update["sessionUpdate"]:
            case "agent_message_chunk" if update["content"]["type"] == "text":
                self.emit("text", (update.get("messageId") or "acp", update["content"]["text"]))
            case "tool_call":
                self.emit("boundary", None)

    def server_request(self, message):
        if message["method"] != "session/request_permission":
            return super().server_request(message)
        request_id = message["id"]
        params = message["params"]
        options = {option["kind"]: option["optionId"] for option in params["options"]}

        def respond(allow):
            option = options.get("allow_once" if allow else "reject_once")
            if allow and option is None:
                raise ProtocolError("この操作には今回のみ許可する選択肢がありません")
            outcome = {"outcome": "cancelled"}
            if option is not None:
                outcome = {"outcome": "selected", "optionId": option}
            self.respond(request_id, {"outcome": outcome})

        self.emit("approval", (str(params["toolCall"]), respond))


class Agy(Acp):
    can_steer = True

    async def steer(self, text):
        # Sending a second session/prompt during a turn is an agy extension.
        result = await self.send_prompt(text)
        if result.get("stopReason") in {"cancelled", "refusal"}:
            raise ProtocolError(f"agy: {result['stopReason']}")


class Claude(Agent):
    initialization = None
    initialization_id = None

    async def initialize(self):
        self.initialization = asyncio.get_running_loop().create_future()
        self.initialization_id = str(uuid.uuid4())
        self.write({
            "type": "control_request", "request_id": self.initialization_id,
            "request": {"subtype": "initialize"},
        })
        await asyncio.wait_for(self.initialization, 20)

    def connection_lost(self):
        if self.initialization is not None and not self.initialization.done():
            self.initialization.set_exception(ProtocolError("Claude の初期化中に接続が終了しました"))
        super().connection_lost()

    async def prompt(self, text):
        self.turn_result = asyncio.get_running_loop().create_future()
        try:
            self.write({
                "type": "user", "message": {"role": "user", "content": text},
                "parent_tool_use_id": None, "session_id": "", "client_composed": True,
            })
            await self.turn_result
        finally:
            self.turn_result = None

    def receive(self, message):
        match message.get("type"):
            case "stream_event" if not message.get("parent_tool_use_id"):
                event = message["event"]
                delta = event.get("delta", {})
                if event["type"] == "content_block_delta" and delta.get("type") == "text_delta":
                    self.emit("text", (event["index"], delta["text"]))
                if event["type"] == "content_block_stop":
                    self.emit("boundary", event["index"])
            case "result":
                errors = message.get("errors") or []
                failed = message.get("is_error") or message.get("subtype") != "success"
                self.finish((", ".join(errors) or message.get("subtype") or "Claude CLI エラー")
                            if failed else None)
            case "control_request":
                self.control_request(message)
            case "control_response":
                response = message["response"]
                if (response["request_id"] == self.initialization_id
                        and not self.initialization.done()):
                    if response["subtype"] == "success":
                        self.initialization.set_result(None)
                    else:
                        self.initialization.set_exception(ProtocolError(str(response.get("error"))))
            case "control_cancel_request":
                self.emit("approval_cancel", message.get("request_id"))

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

        def respond(allow):
            result = {"behavior": "deny", "message": "利用者が拒否しました"}
            if allow:
                result = {"behavior": "allow", "updatedInput": request["input"]}
            send("success", response=result)

        self.emit("approval", (f"{request['tool_name']} {request['input']}", respond, request_id))

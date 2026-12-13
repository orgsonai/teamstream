from collections import deque
from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re

from i18n import tr


VISIBLE_HISTORY_LIMIT = 300
PROMPT_PREAMBLE = "あなたは共有メモで並行作業するチームの一員です。"
SHARED_CONTEXT = "共有メモ（参考情報。"
SHELL_CONTEXT = "利用者が作業先で実行したコマンド"
TEAM_RULES_CONTEXT = "Teamstream 共通ルール（TEAMSTREAM.md）"


@dataclass(frozen=True)
class Message:
    author: str
    text: str
    when: str
    model: str | None = None
    targets: tuple[str, ...] = ()
    kind: str = "message"
    raw_input: str | None = None

    @classmethod
    def now(cls, author, text, model=None, targets=(), *, kind="message", raw_input=None):
        return cls(author, text, datetime.now().astimezone().isoformat(), model, tuple(targets), kind, raw_input)

    def clock(self, style="%H:%M"):
        try:
            return datetime.fromisoformat(self.when.replace("Z", "+00:00")).astimezone().strftime(style)
        except ValueError:
            return ""

    def heading(self):
        time = self.clock("%H:%M:%S")
        label = tr(self.author)
        if self.model:
            label += f" · {self.model}"
        if self.targets:
            label += " → " + tr("、").join(self.targets)
        return f"{time} [{label}]".lstrip()


def objects(path):
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                yield item


class ChatHistory:
    def __init__(self, notebook):
        self.path = notebook.with_name(notebook.name + ".chat.jsonl")

    def append(self, messages):
        if not messages:
            return
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
            for message in messages:
                handle.write(json.dumps(asdict(message), ensure_ascii=False) + "\n")

    def recent(self):
        recent = deque(maxlen=VISIBLE_HISTORY_LIMIT)
        if self.path.is_file():
            for item in objects(self.path):
                targets = item.get("targets", ())
                if (not isinstance(targets, (list, tuple)) or not all(isinstance(name, str) for name in targets)
                        or item.get("model") is not None and not isinstance(item["model"], str)
                        or item.get("raw_input") is not None and not isinstance(item["raw_input"], str)):
                    continue
                try:
                    message = Message(**{**item, "targets": tuple(targets)})
                except TypeError:
                    continue
                if all(isinstance(value, str) for value in (message.author, message.text, message.when)):
                    recent.append(message)
        return recent

    def last_instruction(self):
        try:
            with self.path.open("rb") as handle:
                end = handle.seek(0, os.SEEK_END)
                handle.seek(max(0, end - 65_536))
                lines = handle.read(65_536).splitlines()
        except OSError:
            return ""
        for line in reversed(lines):
            try:
                item = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(item, dict) and item.get("targets") and isinstance(item.get("text"), str):
                return " ".join(item["text"].split())
        return ""


class InputHistory:
    """Inputs sent from this project, kept across sessions."""

    def __init__(self, path):
        self.path = path

    def load(self):
        entries = []
        with suppress(OSError):
            entries = [item["text"] for item in objects(self.path) if isinstance(item.get("text"), str)]
        if len(entries) > 4 * VISIBLE_HISTORY_LIMIT:
            entries = entries[-VISIBLE_HISTORY_LIMIT:]
            scratch = self.path.with_name(self.path.name + ".tmp")
            with suppress(OSError):
                descriptor = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.writelines(self.row(entry) for entry in entries)
                scratch.replace(self.path)
        return entries[-VISIBLE_HISTORY_LIMIT:]

    @staticmethod
    def row(text):
        return json.dumps({"text": text}, ensure_ascii=False) + "\n"

    def append(self, text):
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
            handle.write(self.row(text))


def user_text(text):
    if text.startswith(PROMPT_PREAMBLE):
        text = text.partition("\n\n")[2]
    if text.startswith(SHARED_CONTEXT):
        return ""
    for header in (SHELL_CONTEXT, TEAM_RULES_CONTEXT, SHARED_CONTEXT):
        text = text.partition("\n\n" + header)[0]
    return text.strip()


def message_blocks(content, kind):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(block["text"] for block in content if isinstance(block, dict)
                     and block.get("type") == kind and isinstance(block.get("text"), str))


def provider_files(provider, session):
    if not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", session):
        return ()
    if provider == "claude":
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        return (root / "projects").glob(f"*/{session}.jsonl")
    if provider == "codex":
        root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        saved = (root / "sessions").glob(f"**/rollout-*-{session}.jsonl")
        archived = (root / "archived_sessions").glob(f"rollout-*-{session}.jsonl")
        return (*saved, *archived)
    return ()


def provider_messages(path, provider, name, initial_model):
    model = initial_model
    for record in objects(path):
        tag = record.get("type")
        when = record.get("timestamp")
        if not isinstance(when, str):
            continue
        if provider == "codex":
            payload = record.get("payload") or {}
            if not isinstance(payload, dict):
                continue
            if tag == "turn_context":
                model = payload.get("model") or model
            if tag != "response_item" or payload.get("type") != "message":
                continue
            role = payload.get("role")
            if role == "assistant":
                text = message_blocks(payload.get("content"), "output_text").strip()
            elif role == "user":
                content = payload.get("content") or []
                if not isinstance(content, list):
                    continue
                # The harness can add environment context as separate input blocks.
                text = "\n".join(block["text"] for block in content
                                 if isinstance(block, dict) and block.get("type") == "input_text"
                                 and isinstance(block.get("text"), str)
                                 and not block["text"].lstrip().startswith("<environment_context>"))
                text = user_text(text)
            else:
                continue
        else:
            if tag not in {"user", "assistant"} or record.get("isSidechain") or record.get("isMeta"):
                continue
            payload = record.get("message") or {}
            if not isinstance(payload, dict):
                continue
            role = tag
            text = message_blocks(payload.get("content"), "text").strip()
            if role == "assistant":
                model = payload.get("model") or model
            else:
                text = user_text(text)
        if text:
            if role == "user":
                yield Message("利用者", text, when, targets=(name,))
            else:
                yield Message(name, text, when, model=model)


def recover_messages(participants):
    recovered = []
    for name, info in participants.items():
        provider = info.get("type")
        try:
            for path in provider_files(provider, info.get("session")):
                messages = provider_messages(path, provider, name, info.get("model"))
                recovered.extend(deque(messages, maxlen=VISIBLE_HISTORY_LIMIT))
        except OSError:
            continue
    recovered.sort(key=lambda message: message.when)
    return list(dict.fromkeys(recovered))[-VISIBLE_HISTORY_LIMIT:]

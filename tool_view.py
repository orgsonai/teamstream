import json
from pathlib import Path
import re
import shlex

from i18n import tr


MAX_CHANGE_LINES = 6
LOOKUPS = {"Read", "Glob", "Grep", "LS", "NotebookRead", "ToolSearch"}
MAX_ERROR_LINES = 2
MAX_SUMMARY = 240


def short_path(path, cwd):
    try:
        return str(Path(path).relative_to(cwd))
    except (TypeError, ValueError):
        return str(path)


def local_command(command, cwd):
    """Shorten project paths for the chat. Approvals keep showing the exact command."""
    return command.replace(f"{cwd}/", "")


def one_line(text):
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_SUMMARY else text[:MAX_SUMMARY] + "…"


def limited(lines, limit):
    lines = [line[:MAX_SUMMARY] for line in lines]
    if len(lines) > limit:
        return [*lines[:limit], tr("… ほか{0}行", len(lines) - limit)]
    return lines


def replacement(before, after):
    old, new = before.splitlines(), after.splitlines()
    while old and new and old[0] == new[0]:
        old.pop(0)
        new.pop(0)
    while old and new and old[-1] == new[-1]:
        old.pop()
        new.pop()
    return ["- " + line for line in old] + ["+ " + line for line in new]


def claude_tool(name, inputs, cwd):
    """Return the chat summary of a Claude tool call, or None when another part of the screen shows it."""
    def value(key):
        found = inputs.get(key)
        return found if isinstance(found, str) else ""

    path = short_path(value("file_path") or value("notebook_path"), cwd)
    if name == "AskUserQuestion":
        return None
    if name == "Bash":
        return f"Bash {one_line(local_command(value('command'), cwd))}"
    if name in {"Edit", "MultiEdit"}:
        edits = inputs.get("edits") if isinstance(inputs.get("edits"), list) else [inputs]
        changes = [line for edit in edits if isinstance(edit, dict)
                   for line in replacement(str(edit.get("old_string") or ""), str(edit.get("new_string") or ""))
                   if line[2:].strip()]
        return "\n".join([f"{name} {path}", *limited(changes, MAX_CHANGE_LINES)])
    if name == "Write":
        return tr("Write {0}（{1}行）", path, len(value('content').splitlines()))
    if name == "TodoWrite" and isinstance(inputs.get("todos"), list):
        marks = {"completed": "[x]", "in_progress": "[>]"}
        return "\n".join(["作業一覧", *(f"{marks.get(item.get('status'), '[ ]')} {item.get('content', '')}"
                                     for item in inputs["todos"] if isinstance(item, dict))])
    if name == "TaskUpdate":
        return f"TaskUpdate #{inputs.get('taskId', '')} {value('status') or value('subject')}".rstrip()
    if value("file_path") or value("notebook_path"):
        return f"{name} {path}"
    detail = next((value(key) for key in ("pattern", "description", "query", "url", "skill", "subject", "command")
                   if value(key)), "")
    if value("pattern") and value("path"):
        detail += f"  {short_path(value('path'), cwd)}"
    return f"{name} {one_line(detail)}".rstrip()


def claude_approval(tool, inputs, cwd):
    if tool == "Bash" and isinstance(inputs.get("command"), str):
        extra = {key: value for key, value in inputs.items() if key != "command"}
        return inputs["command"] + ("\n" + json.dumps(extra, ensure_ascii=False) if extra else "")
    if tool == "ExitPlanMode" and isinstance(inputs.get("plan"), str):
        return inputs["plan"]
    if tool == "Edit" and isinstance(inputs.get("file_path"), str):
        changes = replacement(str(inputs.get("old_string") or ""), str(inputs.get("new_string") or ""))
        return "\n".join([inputs["file_path"], *changes])
    return json.dumps(inputs, ensure_ascii=False, indent=2)


def shell_command(command):
    if not isinstance(command, str):
        return ""
    try:
        argv = shlex.split(command)
    except ValueError:
        return command
    return argv[2] if len(argv) == 3 and argv[1] in {"-c", "-lc"} else command


def claude_lookup(name, inputs, cwd):
    """The target of a call that only reads the project, or None for any other call."""
    if name not in LOOKUPS:
        return None
    path = inputs.get("file_path") or inputs.get("notebook_path")
    return short_path(path, cwd) if path else one_line(inputs.get("pattern") or inputs.get("query") or name)


def codex_lookup(item, cwd):
    actions = item.get("commandActions") or []
    if item["type"] != "commandExecution" or not actions or any(
            action.get("type") not in {"read", "listFiles", "search"} for action in actions):
        return None
    return tr("、").join(str(action.get("name") or action.get("query") or short_path(action.get("path") or ".", cwd))
                    for action in actions)


def codex_tool(item, cwd):
    match item["type"]:
        case "commandExecution":
            return f"コマンド {one_line(local_command(shell_command(item.get('command')), cwd))}"
        case "fileChange":
            lines = []
            for change in item.get("changes") or []:
                lines.append(f"変更 {short_path(change.get('path', ''), cwd)}")
                diff = [line for line in str(change.get("diff") or "").splitlines()
                        if not line.startswith(("@@", "---", "+++"))]
                edited = [line for line in diff if line.startswith(("+", "-"))]
                lines.extend(limited(edited, MAX_CHANGE_LINES))
            return "\n".join(lines) or "変更"
        case "webSearch":
            return f"検索 {one_line(item.get('query') or '')}".rstrip()
    name = ".".join(part for part in (item.get("server"), item.get("tool")) if part)
    return f"ツール {one_line(name or item['type'])}"


# Everything outside this list is shown, so a new kind of request cannot be approved unseen.
APPROVAL_INTERNALS = {
    "threadId", "turnId", "itemId", "startedAtMs", "approvalId", "environmentId", "availableDecisions",
    "commandActions", "proposedExecpolicyAmendment", "proposedNetworkPolicyAmendments",
    "command", "reason", "cwd", "grantRoot",
}


def codex_approval(params):
    lines = [shell_command(params.get("command")), params.get("reason") or ""]
    if params.get("cwd"):
        lines.append(tr("実行場所 {0}", params['cwd']))
    if params.get("grantRoot"):
        lines.append(tr("書き込み先 {0}", params['grantRoot']))
    lines.extend(f"{key} {json.dumps(value, ensure_ascii=False)}" for key, value in params.items()
                 if key not in APPROVAL_INTERNALS and value is not None and (key, value) != ("kind", "command"))
    return "\n".join(line for line in lines if line) or tr("直前に表示した変更を適用します")


def failure(text, label="失敗"):
    text = re.sub(r"</?tool_use_error>", "", str(text))
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join([label, *(line[:MAX_SUMMARY] for line in lines[-MAX_ERROR_LINES:])])


def result_text(content):
    if isinstance(content, list):
        return "\n".join(block["text"] for block in content
                         if isinstance(block, dict) and isinstance(block.get("text"), str))
    return content if isinstance(content, str) else ""

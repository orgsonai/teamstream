"""The requests so far with the gist of each AI's last reply, to catch up without reading the log."""
from dataclasses import dataclass, field
from datetime import datetime
import re

from i18n import tr
from questions import FENCE, QUESTION_MARKER
from terminal import ANSI_COLORS, GAP, GRAY, LIST_ITEM, MARKDOWN_HEADING, MEMO, Entry, Line, table_cells, visible


BOLD_POINT = re.compile(r"\*\*(?P<text>(?:(?!\*\*).)+)\*\*")
MAX_POINTS = 5
LEAD_ROWS = 4
STEP_LENGTH = 120
TIMELINE_REPLIES = 20


@dataclass
class Exchange:
    request: object = None
    replies: dict = field(default_factory=dict)
    # Everything said after the request in the order of time, with the user's answers to questions.
    said: list = field(default_factory=list)


def exchanges(messages):
    """Group messages by request, with the last reply of each AI apart: what came before it were mostly steps."""
    found = []
    for message in messages:
        if message.targets:
            # An answer belongs to the request that raised the question.
            if message.kind != "answer" or not found:
                found.append(Exchange(message))
            else:
                found[-1].said.append(message)
        elif MEMO.sub("", message.text).strip():
            if not found:
                found.append(Exchange())
            found[-1].replies.pop(message.author, None)
            found[-1].replies[message.author] = message
            found[-1].said.append(message)
    return found


def is_short(message):
    return len(message.text) <= STEP_LENGTH and "\n" not in message.text.strip()


def was_step(message, following):
    """Whether a short text was probably said on the way, because its author went on in the next request."""
    return following is not None and message.author in following.replies and is_short(message)


def stamp(message):
    """The time, with the date unless it was today."""
    today = message.clock("%Y-%m-%d") == datetime.now().astimezone().strftime("%Y-%m-%d")
    return message.clock("%H:%M" if today else "%m/%d %H:%M")


def gist(text):
    """The first paragraph, the points set in bold after it, and the open questions. The AIs put the result first."""
    lead, points, questions = [], [], []
    fence = ""
    ended = False
    for line in visible(MEMO.sub("", text)).split("\n"):
        stripped = line.strip()
        if marker := FENCE.match(line):
            fence = "" if fence and marker[1].startswith(fence) else fence or marker[1]
            ended = ended or bool(lead)
            continue
        if fence:
            continue
        if question := QUESTION_MARKER.fullmatch(line):
            questions.append(question[1])
            continue
        item = LIST_ITEM.match(line)
        if not stripped or MARKDOWN_HEADING.match(line) or len(table_cells(line)) > 1 or item and lead:
            ended = ended or bool(lead)
        if not ended and stripped and not MARKDOWN_HEADING.match(line) and len(table_cells(line)) <= 1:
            lead.append(line[item.end():] if item else stripped)
            ended = item is not None
        elif item and not item["indent"] and (point := BOLD_POINT.match(line[item.end():])):
            points.append(point["text"].rstrip(" :：。"))
    return " ".join(lead), points, questions


def title_line(index, request, limit=2):
    title = " ".join(request.text.split()) if request else tr("以前の返信")
    return Line(f"#{index} {stamp(request) if request else ''} {title}", style="1;97;100", limit=limit)


def name_line(message, members):
    color = members[message.author].color if message.author in members else 0
    return Line(f"▸ {tr(message.author)}  {stamp(message)}", style=f"1;{ANSI_COLORS.get(color, 37)}")


def gist_lines(text):
    lead, points, questions = gist(text)
    if lead:
        yield Line(lead, markdown=True, indent=2, limit=LEAD_ROWS)
    for point in points[:MAX_POINTS]:
        yield Line(f"・{point}", markdown=True, indent=2, limit=1)
    if len(points) > MAX_POINTS:
        yield Line(tr("ほか{0}件", len(points) - MAX_POINTS), style=GRAY, indent=4, limit=1)
    for question in questions:
        yield Line(tr("質問 {0}", question), style="1", indent=2, limit=2)


def working_lines(members):
    for name, member in members.items():
        if member.active:
            yield Line(tr("{0} が作業中", name) + (f"  {member.operation}" if member.operation else ""), style=GRAY, limit=1)


def timeline(found, members, count):
    """The last replies of all AIs in the order of time. Short steps between them are shown but not counted."""
    shown = []
    for index in range(len(found), 0, -1):
        if count <= 0:
            break
        exchange = found[index - 1]
        following = found[index] if index < len(found) else None
        rows = []
        for message in reversed(exchange.said):
            step = not message.targets and is_short(message) and (
                message is not exchange.replies.get(message.author) or was_step(message, following))
            if not step and not message.targets:
                if count <= 0:
                    break
                count -= 1
            rows.append((message, step))
        shown.append((index, exchange.request, rows[::-1]))
    for index, request, rows in reversed(shown):
        yield title_line(index, request)
        for message, step in rows:
            if step:
                yield Line(f"{stamp(message)} {message.author}  {message.text.strip()}", style=GRAY, indent=2, limit=1)
                continue
            yield name_line(message, members)
            if message.targets:
                yield Line(" ".join(message.text.split()), indent=2, limit=2)
            else:
                yield from gist_lines(message.text)
        if index == len(found):
            yield from working_lines(members)
        yield GAP


def overview(found, members, number=None):
    """The lines of the list, or of one exchange in full."""
    for index, exchange in enumerate(found, 1):
        if number is not None and index != number:
            continue
        yield title_line(index, exchange.request, 2 if number is None else 0)
        for message in exchange.replies.values():
            yield name_line(message, members)
            if number is not None:
                yield from Entry.formatted(MEMO.sub("", message.text).strip("\n"))
                yield GAP
                continue
            if was_step(message, found[index] if index < len(found) else None):
                yield Line(message.text.strip(), style=GRAY, indent=2, limit=1)
                continue
            yield from gist_lines(message.text)
        if index == len(found):
            yield from working_lines(members)
        yield GAP

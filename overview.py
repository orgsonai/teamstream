"""The requests so far with the gist of each AI's last reply, to catch up without reading the log."""
from dataclasses import dataclass, field
import re

from i18n import tr
from questions import FENCE, QUESTION_MARKER
from terminal import ANSI_COLORS, GAP, GRAY, LIST_ITEM, MARKDOWN_HEADING, MEMO, Entry, Line, table_cells, visible


BOLD_POINT = re.compile(r"\*\*(?P<text>(?:(?!\*\*).)+)\*\*")
MAX_POINTS = 5
LEAD_ROWS = 4
STEP_LENGTH = 120


@dataclass
class Exchange:
    request: object = None
    replies: dict = field(default_factory=dict)


def exchanges(messages):
    """Group messages by request and keep only the last reply of each AI: what came before it were steps."""
    found = []
    for message in messages:
        if message.targets:
            # An answer belongs to the request that raised the question.
            if message.kind != "answer" or not found:
                found.append(Exchange(message))
        elif MEMO.sub("", message.text).strip():
            if not found:
                found.append(Exchange())
            found[-1].replies.pop(message.author, None)
            found[-1].replies[message.author] = message
    return found


def was_step(message, following):
    """Whether a short text was probably said on the way, because its author went on in the next request."""
    return (following is not None and message.author in following.replies
            and len(message.text) <= STEP_LENGTH and "\n" not in message.text.strip())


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


def overview(found, members, number=None):
    """The lines of the list, or of one exchange in full."""
    for index, exchange in enumerate(found, 1):
        if number is not None and index != number:
            continue
        request = exchange.request
        title = " ".join(request.text.split()) if request else tr("以前の返信")
        yield Line(f"#{index} {request.clock() if request else ''} {title}", style="1;97;100", limit=2 if number is None else 0)
        for name, message in exchange.replies.items():
            color = members[name].color if name in members else 0
            yield Line(f"▸ {name}", style=f"1;{ANSI_COLORS.get(color, 37)}")
            if number is not None:
                yield from Entry.formatted(MEMO.sub("", message.text).strip("\n"))
                yield GAP
                continue
            if was_step(message, found[index] if index < len(found) else None):
                yield Line(message.text.strip(), style=GRAY, indent=2, limit=1)
                continue
            lead, points, questions = gist(message.text)
            if lead:
                yield Line(lead, markdown=True, indent=2, limit=LEAD_ROWS)
            for point in points[:MAX_POINTS]:
                yield Line(f"・{point}", markdown=True, indent=2, limit=1)
            if len(points) > MAX_POINTS:
                yield Line(tr("ほか{0}件", len(points) - MAX_POINTS), style=GRAY, indent=4, limit=1)
            for question in questions:
                yield Line(tr("質問 {0}", question), style="1", indent=2, limit=2)
        if index == len(found):
            for name, member in members.items():
                if member.active:
                    yield Line(tr("{0} が作業中", name) + (f"  {member.operation}" if member.operation else ""), style=GRAY, limit=1)
        yield GAP

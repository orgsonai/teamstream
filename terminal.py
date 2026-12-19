from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from itertools import islice
import os
import re
import sys
import time
import unicodedata

from i18n import tr
from native_terminal import NativeTerminal
from questions import FENCE, QUESTION_MARKER


TERMINAL_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
VIEW_LABELS = {"chat": "会話", "all": "全体", "notes": "共有メモ", "history": "履歴"}
MARKDOWN_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(?=\S)")
INLINE_CODE = r"(?<!`)(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)"
LINK_TARGET = r"https?://[^\s()<>{}]+"
INLINE = re.compile(r"\\[\\`*]|" + INLINE_CODE + r"|\]\(" + LINK_TARGET
                    + r"\)|(?P<strong>(?<!\*)\*\*(?!\*))")
LINKS = re.compile(r"\\[\[`]|" + INLINE_CODE + r"|\[(?P<label>[^\]\n]+)\]\((?P<url>" + LINK_TARGET + r")\)")
LOCAL_LINKS = re.compile(
    INLINE_CODE + r"|\[(?P<label>[^\]\n]+)\]\((?!https?:)(?P<path>(?:file://|[\w.~-]*/)[^\s()<>{}#]*|[\w-][\w.-]*\.\w+(?::\d+)?)"
    r"(?:#L(?P<first>\d+)(?:C\d+)?(?:-L?(?P<last>\d+)(?:C\d+)?)?|#[^\s()<>{}]*)?\)")
LIST_ITEM = re.compile(r"(?P<indent> *)(?P<mark>[-*+]|\d{1,3}[.)]) +(?=\S)")
QUOTE = re.compile(r" {0,3}(?:> ?)+")
DIVIDER = re.compile(r" {0,3}([-*_])(?: *\1){2,} *")
NO_LINE_START = frozenset("、。，．,.・:;：；!?！？)]}）］｝」』】〉》〕ー々ぁぃぅぇぉっゃゅょァィゥェォッャュョ…%％")
NO_LINE_END = frozenset("([{（［｛「『【〈《〔")
TABLE_TOKEN = re.compile(INLINE_CODE + r"|\\\||(?P<pipe>\|)")
MEMO_START = r"\[\[memo(?: @(?P<target>[A-Za-z0-9][A-Za-z0-9_-]{0,23}))?:[ \t]*"
MEMO_BODY = r"(?P<body>(?:(?!\[\[memo|\]\]|(?m:^ {0,3}(?:`{3,}|~{3,}|'{3,}))).)*?)"
MEMO = re.compile(MEMO_START + MEMO_BODY + r"\]\]", re.DOTALL)
MEMO_OPENING = "[[memo"
# What an AI writes on a line of its own when a request that goes on by itself is over. Without it, the work goes on.
# It is meant for Teamstream, so the conversation leaves the line out.
DONE = "[[done]]"
DONE_LINE = re.compile(r"^[ \t]*\[\[done\]\][ \t]*(?:\n|\Z)", re.IGNORECASE | re.MULTILINE)
MEMO_FENCE = re.compile(r"^ {0,3}(?:`{3,}|~{3,}|'{3,})", re.MULTILINE)
MAX_REPLY = 200_000
TABLE_RULE = re.compile(r":?-{3,}:?")


def visible(text):
    text = TERMINAL_ESCAPES.sub("", text)
    return "".join(char for char in text if char in "\t\n" or
                   (ord(char) >= 32 and not 127 <= ord(char) <= 159))


def is_done(text):
    return text.strip().casefold() == DONE


def readable(text):
    """Text of an AI without what it wrote for Teamstream: the memos and the line that says the work is done."""
    return DONE_LINE.sub("", MEMO.sub("", text))


def split_memos(text):
    """Remove the finished memos from text that is still growing, and split off one that may be unfinished."""
    text = MEMO.sub("", text)
    start = text.rfind(MEMO_OPENING)
    if start >= 0 and not MEMO_FENCE.search(text, start):
        return text[:start], text[start:]
    for size in range(len(MEMO_OPENING) - 1, 0, -1):
        if text.endswith(MEMO_OPENING[:size]):
            return text[:-size], text[-size:]
    return text, ""


def char_width(char):
    if unicodedata.combining(char) or unicodedata.category(char) == "Cf":
        return 0
    return 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1


def text_width(text):
    return sum(map(char_width, text))


def wrap(text, width):
    for paragraph in text.expandtabs(4).split("\n"):
        line = []
        used = 0
        for char in paragraph:
            size = char_width(char)
            if line and used + size > width:
                yield "".join(line)
                line.clear()
                used = 0
            line.append(char)
            used += size
        yield "".join(line)


def can_break(text, index):
    before, after = text[index - 1], text[index]
    if after == " " or after in NO_LINE_START or before in NO_LINE_END:
        return False
    return before in " /" or not (before.isascii() and after.isascii())


def wrap_words(text, width):
    """Wrap one paragraph between words, and by the Japanese rules for the start and the end of a line.

    The rows joined together are the text again.
    """
    start = used = index = 0
    while index < len(text):
        size = char_width(text[index])
        if index > start and used + size > width:
            # Give up on a tidy break rather than leave half of a narrow screen empty.
            stop = next((at for at in range(index, start + (index - start) // 2, -1) if can_break(text, at)), index)
            yield text[start:stop]
            start = index = stop
            used = 0
            continue
        used += size
        index += 1
    yield text[start:]


def wrap_model(text, width, color=0, model=None):
    text = visible(text).expandtabs(4)
    first = last = 0
    if color and model:
        model = visible(model).expandtabs(4)
        bracket = text.find("[")
        end = text.find("]", bracket + 1)
        separator = text.find(" · ", bracket + 1, end)
        if bracket >= 0 and end >= 0 and separator >= 0 and text.startswith(model, separator + 3):
            first = separator + 3
            last = first + len(model)

    offset = 0
    for paragraph in text.split("\n"):
        for line in wrap(paragraph, width):
            lo, hi = max(0, first - offset), min(len(line), last - offset)
            yield line, (lo, hi, color) if lo < hi else None
            offset += len(line)
        offset += 1


def strong_ranges(text):
    opening = None
    for token in INLINE.finditer(text):
        if not token["strong"]:
            continue
        if opening is not None and not text[token.start() - 1].isspace():
            yield opening, token.start()
            opening = None
        elif opening is None and token.end() < len(text) and not text[token.end()].isspace():
            opening = token.end()


def short_link(match):
    """A link to a local file as its name and lines. Its full path is too long to read past."""
    label = match["label"]
    if label is None:
        return match[0]
    first, last = match["first"], match["last"]
    if first is None and (line := re.search(r":(\d+)$", match["path"])):
        first = line[1]
    label = label.strip("`")
    if first and not re.search(r"\d+$|L\d+", label.rpartition(":")[2] if ":" in label else ""):
        label += f":{first}" + (f"-{last}" if last and last != first else "")
    return f"`{label}`"


def inline_styles(text, full_line):
    text = LOCAL_LINKS.sub(short_link, text)
    bold = list(strong_ranges(text))
    links = [match for match in LINKS.finditer(text) if match["url"]]
    code = [match for match in INLINE.finditer(text) if match["ticks"]]
    if not bold and not links and not code:
        return text, []
    hidden = bytearray(len(text))
    for start, end in bold:
        hidden[start - 2:start] = b"\1\1"
        hidden[end:end + 2] = b"\1\1"
    for link in links:
        start, end = link.span("label")
        hidden[link.start():start] = b"\1" * (start - link.start())
        hidden[end:link.end()] = b"\1" * (link.end() - end)
    for match in code:
        ticks = len(match["ticks"])
        hidden[match.start():match.start() + ticks] = hidden[match.end() - ticks:match.end()] = b"\1" * ticks
    positions = [0]
    plain = []
    for char, omit in zip(text, hidden):
        if not omit:
            plain.append(char)
        positions.append(len(plain))
    spans = [] if full_line else [(positions[start], positions[end], "\x1b[1m", "\x1b[22m") for start, end in bold]
    spans.extend((positions[match.start()], positions[match.end()], f"\x1b[{CODE}m", "\x1b[39m") for match in code)
    for link in links:
        start, end = link.span("label")
        spans.append((positions[start], positions[end], f"\x1b]8;;{link['url']}\x1b\\", "\x1b]8;;\x1b\\"))
    return "".join(plain), spans


def hanging(text, columns):
    """Split off what stands before a list item or a quote. Its later rows line up with the text, not with the edge."""
    if item := LIST_ITEM.match(text):
        mark = item["mark"] if item["mark"][0].isdigit() else "-"
        first, rest = f"{item['indent']}{mark} ", text[item.end():]
        later = " " * len(first)
    elif quote := QUOTE.match(text):
        first = later = "│ "
        rest = text[quote.end():]
    else:
        rest = text.lstrip(" ")
        first = later = " " * (len(text) - len(rest))
    return (first, later, rest) if len(first) <= columns // 3 else ("", "", text)


def markdown_rows(text, columns, full_line=False, indent=0):
    margin = " " * min(indent, max(0, columns - 2))
    for paragraph in visible(text).expandtabs(4).split("\n"):
        first, later, paragraph = hanging(paragraph, columns - len(margin))
        plain, spans = inline_styles(paragraph, full_line)
        offset = 0
        for row in wrap_words(plain, max(1, columns - len(margin) - len(first))):
            prefix = margin + (later if offset else first)
            events = {}
            for start, end, opening, closing in spans:
                first, stop = max(0, start - offset), min(len(row), end - offset)
                if first < stop:
                    events.setdefault(first, []).append(opening)
                    events.setdefault(stop, []).append(closing)
            parts = [prefix, "\x1b[1m" if full_line else ""]
            last = 0
            for position, codes in sorted(events.items()):
                parts.extend((row[last:position], *codes))
                last = position
            parts.append(row[last:])
            if full_line:
                parts.append("\x1b[0m")
            yield "".join(parts)
            offset += len(row)


def response_line(text, fence):
    marker = FENCE.match(text)
    if marker:
        delimiter, suffix = marker.groups()
        if not fence:
            return Line(suffix.strip(), rule="─", style=GRAY), delimiter
        if delimiter.startswith(fence) and not suffix.strip():
            return Line("", rule="─", style=GRAY), ""
        return Line(text), fence
    if not fence and DIVIDER.fullmatch(text):
        return Line("", rule="─", style=GRAY), fence
    title = MARKDOWN_HEADING.match(text) if not fence else None
    if not fence and (question := QUESTION_MARKER.fullmatch(text)):
        return Line(tr("質問 {0}", question[1]), markdown=True), fence
    return Line(text[title.end():] if title else text, style="1" if title else "", markdown=not fence), fence


# For what is there to look up, not to read. Many terminals show the "faint" style like normal text.
GRAY = "38;5;244"
CODE = "38;5;74"
# Terminals cut off or rewrap the printed rows when the width changes, so the conversation is printed again.
# z2term ignores a request to clear the scrollback for two seconds after a change.
REDRAW_DELAY = 2.3
REDRAW_ROWS = 4000
DIFF_STYLES = {"+": "32", "-": "31", "@": "36"}
TOAST_SECONDS = 6
PAGE_REFRESH = 0.5
ANSI_COLORS = {1: 36, 2: 35, 3: 32, 4: 34}


@dataclass(frozen=True)
class Line:
    text: str
    color: int = 0
    model: str | None = None
    style: str = ""
    markdown: bool = False
    fill: bool = False
    indent: int = 0
    rule: str = ""
    limit: int = 0
    # Words of a plain line that stand out, each with its style.
    accents: tuple[tuple[str, str], ...] = ()

    def rows(self, columns):
        if self.accents:
            plain = replace(self, limit=0, style="", indent=0, accents=())
            if not self.limit:
                yield from accented(list(plain.rows(columns)), self.accents, self.style)
                return
            rows = list(islice(plain.rows(max(1, columns - self.indent - 1)), self.limit + 1))
            rows = accented(rows, self.accents, self.style)
        elif self.limit:
            rows = list(islice(replace(self, limit=0, style="", indent=0).rows(max(1, columns - self.indent - 1)), self.limit + 1))
        if self.limit:
            if len(rows) > self.limit:
                rows = rows[:self.limit]
                rows[-1] += "…"
            for row in rows:
                yield f"\x1b[{self.style}m{' ' * self.indent}{row}\x1b[0m"
            return
        if self.rule:
            if columns < 5:
                yield self.rule * columns
                return
            title = next(wrap(visible(self.text), max(1, columns - 4))) if self.text else ""
            line = f"{self.rule * 2} {title} " if title else ""
            line += self.rule * max(0, columns - text_width(line))
            yield f"\x1b[{self.style}m{line}\x1b[0m"
            return
        if self.markdown:
            yield from markdown_rows(self.text, columns, self.style == "1", self.indent)
            return
        for line, span in wrap_model(self.text, columns, self.color, self.model):
            prefix = f"\x1b[{self.style}m" if self.style else ""
            if self.fill:
                line += " " * max(0, columns - text_width(line))
            if span:
                first, last, color = span
                line = (line[:first] + f"\x1b[{ANSI_COLORS[color]}m" + line[first:last]
                        + "\x1b[39m" + line[last:])
            yield prefix + line + ("\x1b[0m" if prefix else "")


def accented(rows, accents, style):
    """Set the last occurrence of some words in their own style, also where a row ends inside them."""
    text = "".join(rows)
    spans = sorted(((start, start + len(words), code) for words, code in accents if (start := text.rfind(words)) >= 0),
                   reverse=True)
    styled = []
    offset = 0
    for row in rows:
        size = len(row)
        for start, end, code in spans:
            first, last = max(0, start - offset), min(size, end - offset)
            if first < last:
                row = f"{row[:first]}\x1b[{code}m{row[first:last]}\x1b[0{';' + style if style else ''}m{row[last:]}"
        styled.append(row)
        offset += size
    return styled


def table_cells(text):
    cells = []
    start = 0
    for token in TABLE_TOKEN.finditer(text):
        if token["pipe"]:
            cells.append(text[start:token.start()].strip())
            start = token.end()
    if not cells:
        return []
    cells.append(text[start:].strip())
    if text.lstrip().startswith("|"):
        cells.pop(0)
    if text.rstrip().endswith("|") and cells and not cells[-1]:
        cells.pop()
    return [cell.replace(r"\|", "|") for cell in cells]


# An empty line for readability. Left out where there already is one.
GAP = Line("")


class ResponseFormat:
    def __init__(self):
        self.fence = ""
        self.header = None
        self.candidate = None
        self.previous = ""

    def part(self, text):
        if self.fence or FENCE.match(text):
            return "code"
        if not text.strip():
            return ""
        if MARKDOWN_HEADING.match(text):
            return "heading"
        if text.startswith("  "):
            return "nested"
        return "item" if LIST_ITEM.match(text) else "text"

    def gap(self, part):
        """Set apart what belongs together, also where the AI wrote it without empty lines."""
        previous = self.previous
        if previous and part and (part == "heading" or (previous == "code") != (part == "code")
                                  or part == "item" and previous == "nested"
                                  or part == "text" and previous in {"item", "nested"}):
            return (GAP,)
        return ()

    def table_row(self, cells):
        lines = [Line(cells[0] or self.header[0] or tr("項目"), style="1", markdown=True)]
        for index, cell in enumerate(cells[1:len(self.header)], 1):
            if cell:
                label = f"{self.header[index]}  " if len(self.header) > 2 and self.header[index] else ""
                lines.append(Line(label + cell, markdown=True, indent=2))
        return (*lines, Line(""))

    def feed(self, text):
        if not self.fence and is_done(text):
            return
        part = self.part(text)
        gap = self.gap(part)
        self.previous = part
        row, self.fence = response_line(text, self.fence)
        cells = table_cells(text) if part != "code" else []
        if self.candidate is not None:
            pending, header = self.candidate
            self.candidate = None
            if len(cells) == len(header) and all(TABLE_RULE.fullmatch(cell) for cell in cells):
                self.header = header
                return
            yield pending
        if self.header is not None:
            if cells:
                self.previous = ""
                yield from self.table_row(cells)
                return
            self.header = None
        yield from gap
        if len(cells) > 1:
            if all(TABLE_RULE.fullmatch(cell) for cell in cells):
                self.header = [""] * len(cells)
            else:
                self.candidate = row, cells
        else:
            yield row

    def preview(self, text):
        if not self.fence and text.strip() and DONE.startswith(text.strip().casefold()):
            return (self.candidate[0],) if self.candidate is not None else ()
        if self.header is not None and (cells := table_cells(text)):
            return self.table_row(cells)[:-1]
        held = (self.candidate[0],) if self.candidate is not None else ()
        return (*held, *self.gap(self.part(text)), response_line(text, self.fence)[0])

    def finish(self):
        if self.candidate is not None:
            row, _ = self.candidate
            self.candidate = None
            yield row

    def skip(self, text):
        for paragraph in text.splitlines():
            tuple(self.feed(paragraph))


def editor_rows(text, cursor, columns, prompt, limit):
    indent = " " * text_width(prompt)
    width = max(1, columns - len(indent))
    rows = []
    row = column = offset = 0
    for paragraph in text.split("\n"):
        for segment in wrap(paragraph, width):
            if offset <= cursor <= offset + len(segment):
                row = len(rows)
                column = min(columns, len(indent) + text_width(segment[:cursor - offset]))
            rows.append((prompt if not rows else indent) + segment)
            offset += len(segment)
        offset += 1
    start = min(max(0, row - limit + 1), max(0, len(rows) - limit))
    return rows[start:start + limit], row - start, column


@dataclass
class Page:
    title: str
    build: Callable[[], Iterable[Line]]
    top: int | None
    follow: bool
    view: str | None = None
    rows: list[str] = field(default_factory=list)
    columns: int = 0
    room: int = 1
    built: float = 0.0


@dataclass
class Entry:
    text: str
    author: str | None
    kind: str
    color: int
    model: str | None
    heading: str | None
    shown: int | None = None

    def header(self):
        if self.kind in {"instruction", "answer"}:
            return Line(self.heading, style="1;97;100", fill=True)
        return Line(self.heading, self.color, self.model, "1" if self.kind not in {"activity", "thought"} else "")

    def reply_lines(self, color):
        """The part to read: the last reply of a turn, set apart by rules in the AI's color."""
        yield Line("")
        yield Line(self.heading, rule="━", style=f"1;{color}")
        yield from self.formatted(self.body())
        yield Line("", rule="─", style=GRAY)
        yield Line("")

    def byline(self):
        return GAP, Line(f"▸ {visible(self.author or '')}", style=f"1;{ANSI_COLORS.get(self.color, 37)}")

    def body(self):
        return readable(self.text).strip("\n")

    @staticmethod
    def formatted(text):
        formatter = ResponseFormat()
        for paragraph in text.split("\n"):
            yield from formatter.feed(paragraph)
        yield from formatter.finish()

    def brief(self):
        """How the conversation shows an entry that is not the reply itself. None for the usual form.

        Text an AI writes for the user stays complete. Only the notes between AIs are cut to a line.
        """
        if self.kind == "memo":
            return [Line(f"{self.heading} {self.text}", style=GRAY, indent=2, limit=1)]
        if self.kind == "interim":
            return [*self.byline(), *self.formatted(self.body().strip())]
        if self.kind == "stage":
            return [Line(""), Line(self.heading, rule="─", style="1"), *self.formatted(self.body()), Line("")]
        return None

    def lines(self, start=0):
        if self.kind == "reply":
            yield from self.reply_lines(ANSI_COLORS.get(self.color, 37))
            return
        if self.heading:
            yield self.header()
        if self.kind in {"message", "interim", "stage"}:
            formatter = ResponseFormat()
            formatter.skip(self.text[:start])
            for paragraph in self.text[start:].rstrip("\n").split("\n"):
                yield from formatter.feed(paragraph)
            yield from formatter.finish()
        elif self.kind in {"instruction", "answer"}:
            yield Line(self.text[start:], style="97;100", fill=True)
        elif self.kind == "alert":
            yield Line(self.text[start:], style="1;31")
        elif self.kind == "tool":
            for paragraph in self.text.split("\n"):
                content = paragraph.lstrip(" ")
                yield Line(content, style=GRAY, indent=len(paragraph) - len(content), limit=1)
        elif self.kind == "thought":
            yield Line(self.text[start:], style=GRAY)
        else:
            yield Line(self.text[start:], 0 if self.heading else self.color, self.model)
        if self.heading and self.kind not in {"activity", "thought"}:
            yield Line("")


class Speech:
    """A message on its way into the conversation, one finished line at a time."""

    def __init__(self, entry):
        self.entry = entry
        self.name = visible(entry.author or "")
        self.format = ResponseFormat()
        self.rest = ""
        self.blanks = 0
        self.started = False
        self.interrupted = False

    def feed(self, text, final=False):
        self.rest += text
        text, memo = (MEMO.sub("", self.rest), "") if final else split_memos(self.rest)
        *paragraphs, self.rest = text.split("\n")
        self.rest += memo
        if final:
            paragraphs.append(self.rest)
            self.rest = ""
        for paragraph in paragraphs:
            yield from self.paragraph(paragraph)
        if final:
            yield from self.format.finish()

    def opening(self):
        """What goes above the next line: whose text it is, or the empty lines before it."""
        if not self.started:
            return self.entry.byline()
        above = [Line(tr("▸ {0} の続き", self.name), style=GRAY)] if self.interrupted else []
        return [*above, *[Line("")] * self.blanks]

    def paragraph(self, text):
        if not self.format.fence and is_done(text):
            return
        if not text.strip():
            # Kept back, so that a message neither starts nor ends with empty lines. A table row brings its own.
            self.blanks += self.started and self.format.header is None
            yield from (line for line in self.format.feed("") if line.text)
            return
        yield from self.opening()
        self.started, self.interrupted, self.blanks = True, False, 0
        yield from self.format.feed(text)

    def preview(self):
        """The line being written, as it will look once it is finished."""
        text, _ = split_memos(self.rest)
        if not text.strip():
            return [self.format.candidate[0]] if self.format.candidate is not None else []
        return [*self.opening(), *self.format.preview(text)]


class Display:
    def __init__(self, terminal=None):
        self.terminal = terminal
        self.entries = deque(maxlen=800)
        self.streaming = {}
        self.held = {}
        self.speech = None
        self.spaced = True
        self.pending = []
        self.printed = deque(maxlen=REDRAW_ROWS)
        self.width = None
        self.width_changed = None
        self.live = None
        self.partial = ""
        self.response = None
        self.view = "chat" if self.interactive else "all"
        self.thoughts = False
        self.muted = False
        self.page = None
        self.separate = False
        self.toasts = []
        self.last_status = None

    @property
    def interactive(self):
        return self.terminal is not None

    @property
    def view_label(self):
        return tr(VIEW_LABELS.get(self.view, self.view))

    def bell(self, message=""):
        if self.interactive and not self.muted:
            self.terminal.bell(message)

    def shows(self, entry, view=None):
        view = view or self.view
        if entry.kind == "help":
            return True
        if entry.kind == "tool":
            return view == "chat"
        if entry.kind == "thought":
            return self.thoughts and (view in VIEW_LABELS or view == entry.author)
        if view == "history":
            return entry.kind in {"instruction", "answer", "message", "reply", "interim", "stage", "note", "memo",
                                  "excerpt"}
        # A streamed message joins the conversation once it is known to be a reply or a step on the way.
        return (view == "all" or entry.kind in {"system", "alert"}
                or (view == "chat" and entry.kind not in {"activity", "excerpt"} and not self.undecided(entry))
                or (view == "notes" and entry.kind in {"note", "memo", "excerpt"})
                or view == entry.author)

    def undecided(self, entry):
        return any(entry is other for other in (*self.streaming.values(), *self.held.values())
                   if other.kind == "message")

    def insert(self, lines):
        """Add lines to the conversation, between the lines of a message that is being written."""
        self.append(lines)
        if self.speech is not None:
            self.speech.interrupted = self.speech.started

    def append(self, lines):
        self.finish_live()
        for line in lines:
            if line is GAP and self.spaced:
                continue
            self.pending.append(line)
            self.spaced = not line.text and not line.rule

    def print_entry(self, entry, start=0):
        brief = entry.brief() if self.view == "chat" else None
        self.insert(entry.lines(start) if brief is None else brief)
        entry.shown = len(entry.text)

    def speak(self, text, final=False):
        if lines := list(self.speech.feed(text, final)):
            self.append(lines)

    def finish_speech(self):
        if self.speech is not None:
            self.speak("", final=True)
            self.speech.entry.shown = len(self.speech.entry.text)
            self.speech = None

    def print_message(self, entry):
        """Print a finished message that had to wait while another one was being written."""
        self.insert(Speech(entry).feed(entry.text, final=True))
        entry.shown = len(entry.text)

    def next_speech(self):
        """Let the messages that waited for the last one follow it."""
        for entry in self.held.values():
            if entry.shown is None:
                self.print_message(entry)
        for entry in self.streaming.values():
            if entry.kind == "message" and entry.shown is None:
                self.speech = Speech(entry)
                self.speak(entry.text)
                return

    def settle(self, author, kind="interim", heading=None):
        """Decide what the author's last finished message was: a step ("interim"), a "stage" or the "reply".

        The conversation shows a message while it is written, before this is known. A line below it tells.
        """
        entry = self.held.pop(author, None)
        if entry is None:
            return
        entry.kind = kind
        if heading:
            entry.heading = visible(heading)
        if not entry.body().strip() or not self.shows(entry):
            return
        if self.view != "chat":
            if entry.shown != len(entry.text):
                self.print_entry(entry)
            return
        if entry.shown is None:
            self.print_message(entry)
        if kind in {"reply", "stage"}:
            rule, style = ("━", f"1;{ANSI_COLORS.get(entry.color, 37)}") if kind == "reply" else ("─", "1")
            self.insert([Line(f"↑ {entry.heading}", rule=rule, style=style), Line("")])

    def write(self, text, author=None, kind="system", color=0, model=None, *, heading=None):
        text = visible(text)
        heading = visible(heading) if heading else None
        if not self.interactive:
            print(f"{heading} {text}" if heading else text, flush=True)
            return
        entry = Entry(text, author, kind, color, model, heading)
        if kind != "help":
            self.entries.append(entry)
        if self.shows(entry):
            self.print_entry(entry)

    def delta(self, author, channel, label, text, color, model=None, kind="activity"):
        if not self.interactive:
            return
        key = (author, channel)
        entry = self.streaming.get(key)
        if entry is None:
            entry = Entry("", author, kind, color, model, visible(label))
            self.streaming[key] = entry
            self.entries.append(entry)
        text = visible(text)
        if kind == "message" and self.view == "chat":
            if self.speech is None:
                self.speech = Speech(entry)
                self.speak(entry.text)
            if self.speech.entry is entry:
                self.speak(text)
        elif self.shows(entry):
            if self.live is not entry:
                self.finish_live()
                self.live = entry
                self.pending.append(entry.header())
                if kind == "message":
                    self.response = ResponseFormat()
                    self.response.skip(entry.text)
            parts = (self.partial + text).split("\n")
            self.partial = parts.pop()
            for paragraph in parts:
                self.pending.extend(self.live_lines(paragraph))
            entry.shown = len(entry.text) + len(text)
        entry.text += text
        if len(entry.text) > (MAX_REPLY if kind == "message" else 16_000):
            dropped = len(entry.text) - 12_000
            entry.text = "…" + entry.text[-12_000:]
            if entry.shown is not None:
                entry.shown = max(0, entry.shown - dropped + 1)

    def live_lines(self, text):
        if self.response is not None:
            return self.response.feed(text)
        return (Line(text, style=GRAY if self.live.kind == "thought" else ""),)

    def finish_live(self):
        if self.live is None:
            return
        if self.partial:
            self.pending.extend(self.live_lines(self.partial))
        if self.response is not None:
            self.pending.extend(self.response.finish())
            self.pending.append(Line(""))
        self.live = None
        self.partial = ""
        self.response = None

    def boundary(self, author, channel=None):
        keys = [key for key in self.streaming if key[0] == author] if channel is None else [(author, channel)]
        for key in keys:
            entry = self.streaming.pop(key, None)
            if entry is self.live:
                self.finish_live()
            if self.speech is not None and entry is self.speech.entry:
                self.finish_speech()
            if entry is not None and entry.kind == "message":
                if not entry.body().strip():
                    # Only notes for the team: the message before it can still be the reply.
                    entry.kind, entry.shown = "interim", len(entry.text)
                    continue
                self.settle(author)
                self.held[author] = entry
        if self.speech is None and self.view == "chat":
            self.next_speech()

    def set_view(self, view):
        if view == self.view:
            return
        self.finish_speech()
        self.finish_live()
        self.view = view
        if not self.interactive:
            return
        self.pending.append(Line(f"── {self.view_label} ──", style="1"))
        for entry in self.entries:
            if not self.shows(entry):
                continue
            if view in {"chat", "all"}:
                if entry.shown == len(entry.text):
                    continue
                start = entry.shown or 0
            else:
                if entry.kind == "system":
                    continue
                start = 0
            self.print_entry(entry, start)

    def toggle_thoughts(self):
        """Show reasoning from now on. What came before is in the full log."""
        self.finish_live()
        self.thoughts = not self.thoughts
        self.toast(tr("公開思考・進捗 {0}", 'ON' if self.thoughts else 'OFF'))

    def toast(self, text):
        """Tell something that is not worth keeping in the conversation."""
        now = time.monotonic()
        text = " · ".join(line.strip() for line in visible(text).splitlines() if line.strip())
        if self.toasts and now - self.toasts[-1][0] > 0.5:
            self.toasts.clear()
        self.toasts.append((now, text))

    def current_toast(self):
        if self.toasts and time.monotonic() - self.toasts[-1][0] > TOAST_SECONDS:
            self.toasts.clear()
        return " · ".join(dict.fromkeys(text for _, text in self.toasts))

    def open_page(self, title, build, follow=False, view=None):
        """Open something to read and close again. build returns its lines."""
        self.page = Page(title, build, None if follow else 0, follow, view)

    def open_text(self, title, text):
        lines = [Line(line, style=DIFF_STYLES.get(line[:1], "") if title == tr("変更") else "") for line in text.split("\n")]
        self.open_page(title, lambda: lines)

    def open_view(self, view):
        def build():
            for entry in self.entries:
                if entry.text.strip() and self.shows(entry, view):
                    yield from entry.lines()

        self.open_page(tr(VIEW_LABELS.get(view, view)), build, follow=True, view=view)

    def close_page(self):
        self.page = None
        self.leave_screen()

    def leave_screen(self):
        self.separate = False
        self.last_status = None
        self.terminal.leave_screen()

    def paint_page(self, note):
        height, width = self.terminal.size()
        page, columns, room = self.page, width - 1, max(1, height - 2)
        now = time.monotonic()
        if page.columns != columns or page.follow and now - page.built > PAGE_REFRESH:
            rows = [row for line in page.build() for row in line.rows(columns)]
            page.rows, page.columns, page.built = rows or [tr("（まだ何もありません）")], columns, now
        last = max(0, len(page.rows) - room)
        page.room = room
        top = last if page.top is None else min(page.top, last)
        shown = page.rows[top:top + room]
        end = top + len(shown)
        bar = tr("{0}  {1}-{2} / {3}行", page.title, top + 1, end, len(page.rows))
        foot = tr("Esc で閉じる") + (tr("  ↑↓ PgUp PgDn で移動") if last else "") + (f"  {note}" if note else "")
        rows = [*Line(bar, style="7", limit=1).rows(columns), *shown, *[""] * (room - len(shown)),
                *Line(foot, style="1", limit=1).rows(columns)]
        self.draw_separate(rows, None, height)

    def draw_separate(self, rows, cursor, height):
        signature = (rows, cursor, height)
        if signature != self.last_status:
            self.last_status = signature
            self.separate = True
            self.terminal.show_screen(rows, cursor)

    def scroll(self, step):
        page = self.page
        last = max(0, len(page.rows) - page.room)
        top = last if page.top is None else page.top
        top = min(max(0, top + step), last)
        # Reading at the end of a growing log keeps following it.
        page.top = None if page.follow and top == last else top

    def drain(self, columns):
        rows = [row for line in self.pending for row in line.rows(columns)]
        self.printed.extend(self.pending)
        self.pending.clear()
        return rows

    def redraw_due(self, width):
        """Whether the conversation has to be printed again, because the rows on the screen have another width."""
        now = time.monotonic()
        if self.width is None:
            self.width = width
        elif width != self.width:
            self.width, self.width_changed = width, now
        return self.width_changed is not None and now - self.width_changed >= REDRAW_DELAY

    def reprint(self, columns):
        self.width_changed = None
        self.printed.extend(self.pending)
        self.pending.clear()
        rows = deque()
        for line in reversed(self.printed):
            rows.extendleft(reversed(list(line.rows(columns))))
            if len(rows) >= REDRAW_ROWS:
                break
        return list(rows)

    def reset_session(self):
        self.finish_speech()
        self.finish_live()
        self.entries.clear()
        self.streaming.clear()
        self.held.clear()
        self.view = "chat"
        self.last_status = None

    def paint(self, status, input_text, cursor, approvals=(), question=(), menu=(), *, waiting=(), notice="",
              target="依頼", menu_label="再開", suggestions=(),
              hint=""):
        if self.page is not None:
            self.paint_page(" · ".join(rows[0] for rows in (approvals, waiting) if rows))
            return
        height, width = self.terminal.size()
        columns = width - 1
        if menu:
            editor, row, column = editor_rows(input_text, cursor, columns, f"{menu_label}> ", 1)
            rows = [next(Line(text, style="1" if index == 0 else "").rows(columns))
                    for index, text in enumerate(menu[:max(1, height - 2)])]
            self.draw_separate([*editor, *rows], (row, column), height)
            return
        if self.separate:
            self.leave_screen()
        redraw = self.redraw_due(width)
        toast = self.current_toast()
        signature = (tuple(status), input_text, cursor, height, width, approvals, question, menu,
                     waiting, notice, target, menu_label, suggestions, hint, toast, self.partial,
                     self.speech is not None and self.speech.rest, self.live is not None)
        if not self.pending and not redraw and signature == self.last_status:
            return
        self.last_status = signature

        prompt = "> "
        if columns >= 8:
            if menu:
                prompt = f"{menu_label}> "
            else:
                prompt = tr("回答> ") if question else f"{target}> "
        editor, row, column = editor_rows(input_text, cursor, columns, prompt, min(6, max(1, height // 3)))
        suggested = [next(Line(text, style="1" if chosen else GRAY).rows(columns))
                     for text, chosen in suggestions[:max(0, height - len(editor) - 4)]]
        if toast and not suggested and height - len(editor) > 6:
            suggested = list(Line(toast, style="1;33", limit=2).rows(columns))
        elif hint and not (menu or question or suggested) and height - len(editor) > 6:
            suggested = list(Line(hint, style=GRAY, limit=1).rows(columns))
        available = max(0, height - len(editor) - len(suggested) - 1)
        header, *members = status
        panel = menu or question or waiting
        panel_limit = min(available, max(4, height // 2) if question or menu else 4)
        controls = []
        if (question or waiting) and not menu:
            *panel, actions = panel
            controls = list(islice(Line(notice or actions, style="1").rows(columns),
                                   min(2, max(0, panel_limit - 1))))
        elif notice and not menu:
            controls = list(islice(Line(notice, style="1").rows(columns), min(2, panel_limit)))
        panel_lines = (Line(text, style="1" if i == 0 else "", markdown=not menu)
                       for i, text in enumerate(panel))
        panel_rows = list(islice((row for line in panel_lines for row in line.rows(columns)),
                                  panel_limit - len(controls))) + controls
        # The operation may be long, but how to answer always has to be visible.
        approval_lines = (row for index, text in enumerate(approvals)
                          for row in Line(text, style="1", limit=3 if 0 < index < len(approvals) - 1 else 0).rows(columns))
        pinned = [] if question or menu else list(islice(approval_lines, min(7, available - len(panel_rows))))
        limit = min(available - len(pinned) - len(panel_rows), max(1, height // 2))
        footer = list(islice(Line(header[0], style="7", limit=1).rows(columns), limit))
        if members:
            for text, color, model, *accents in members:
                line = Line(text, color, model) if model else Line(text, style=str(ANSI_COLORS.get(color, GRAY)), limit=1,
                                                                   accents=tuple(accents))
                rows = list(line.rows(columns))
                if len(footer) > 1 and len(footer) + len(rows) > limit:
                    break
                footer.extend(rows[:limit - len(footer)])
                if len(footer) >= limit:
                    break
        preview = []
        if self.live is not None and self.partial:
            lines = self.response.preview(self.partial) if self.response is not None else (Line(self.partial),)
            room = min(4, available - len(pinned) - len(footer) - len(panel_rows))
            if room:
                preview = [row for line in lines for row in line.rows(columns)][-room:]
        elif self.speech is not None:
            # Tall enough for a paragraph on a phone, so that it moves up into the log without a jump.
            room = min(max(4, height // 2), available - len(pinned) - len(footer) - len(panel_rows))
            if room > 0:
                lines = self.speech.preview()
                if lines and self.spaced and lines[0] is GAP:
                    lines = lines[1:]
                preview = [row for line in lines for row in line.rows(columns)][-room:]
        overlay = [*preview, *pinned, *footer, *panel_rows, *suggested, *editor]
        position = len(overlay) - len(editor) + row, column
        if redraw:
            self.terminal.redraw(self.reprint(columns), overlay, position, height)
        else:
            self.terminal.update(self.drain(columns), overlay, position, height)

    def execute(self, callback, plain=False):
        if plain or not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("TERM", "") in {"dumb", ""}:
            return callback(self)
        with NativeTerminal() as terminal:
            display = Display(terminal)
            try:
                return callback(display)
            finally:
                display.close_page()
                display.finish_speech()
                display.finish_live()
                height, width = terminal.size()
                terminal.update(display.drain(width - 1), (), (0, 0), height)

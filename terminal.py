from collections import deque
from dataclasses import dataclass, replace
from itertools import islice
import os
import re
import sys
import unicodedata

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
TABLE_TOKEN = re.compile(INLINE_CODE + r"|\\\||(?P<pipe>\|)")
MEMO_START = r"\[\[memo(?: @(?P<target>[A-Za-z0-9][A-Za-z0-9_-]{0,23}))?:[ \t]*"
MEMO_BODY = r"(?P<body>(?:(?!\[\[memo|\]\]|(?m:^ {0,3}(?:`{3,}|~{3,}))).)*?)"
MEMO = re.compile(MEMO_START + MEMO_BODY + r"\]\]", re.DOTALL)
MAX_REPLY = 200_000
STAGE_LINES = 4
TABLE_RULE = re.compile(r":?-{3,}:?")


def visible(text):
    text = TERMINAL_ESCAPES.sub("", text)
    return "".join(char for char in text if char in "\t\n" or
                   (ord(char) >= 32 and not 127 <= ord(char) <= 159))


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


def inline_styles(text, full_line):
    bold = list(strong_ranges(text))
    links = [match for match in LINKS.finditer(text) if match["url"]]
    if not bold and not links:
        return text, []
    hidden = bytearray(len(text))
    for start, end in bold:
        hidden[start - 2:start] = b"\1\1"
        hidden[end:end + 2] = b"\1\1"
    for link in links:
        start, end = link.span("label")
        hidden[link.start():start] = b"\1" * (start - link.start())
        hidden[end:link.end()] = b"\1" * (link.end() - end)
    positions = [0]
    plain = []
    for char, omit in zip(text, hidden):
        if not omit:
            plain.append(char)
        positions.append(len(plain))
    spans = [] if full_line else [(positions[start], positions[end], "\x1b[1m", "\x1b[22m") for start, end in bold]
    for link in links:
        start, end = link.span("label")
        spans.append((positions[start], positions[end], f"\x1b]8;;{link['url']}\x1b\\", "\x1b]8;;\x1b\\"))
    return "".join(plain), spans


def markdown_rows(text, columns, full_line=False, indent=0):
    prefix = " " * min(indent, max(0, columns - 2))
    for paragraph in visible(text).expandtabs(4).split("\n"):
        plain, spans = inline_styles(paragraph, full_line)
        offset = 0
        for row in wrap(plain, max(1, columns - len(prefix))):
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
            fence = delimiter
        elif delimiter.startswith(fence) and not suffix.strip():
            fence = ""
    title = MARKDOWN_HEADING.match(text) if not fence else None
    if not fence and (question := QUESTION_MARKER.fullmatch(text)):
        return Line("質問 " + question[1], markdown=True), fence
    return Line(text[title.end():] if title else text, style="1" if title else "", markdown=not fence), fence


TOOL_STYLES = {"+": "32", "-": "31"}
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

    def rows(self, columns):
        if self.limit:
            rows = list(islice(replace(self, limit=0, style="").rows(max(1, columns - self.indent - 1)), self.limit + 1))
            if len(rows) > self.limit:
                rows = rows[:self.limit]
                rows[-1] += "…"
            for row in rows:
                yield f"\x1b[{self.style}m{' ' * self.indent}{row}\x1b[0m"
            return
        if self.rule:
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


class ResponseFormat:
    def __init__(self):
        self.fence = ""
        self.header = None
        self.candidate = None

    def table_row(self, cells):
        lines = [Line(cells[0] or self.header[0] or "項目", style="1", markdown=True)]
        for index, cell in enumerate(cells[1:len(self.header)], 1):
            if cell:
                label = f"{self.header[index]}  " if len(self.header) > 2 and self.header[index] else ""
                lines.append(Line(label + cell, markdown=True, indent=2))
        return (*lines, Line(""))

    def feed(self, text):
        row, self.fence = response_line(text, self.fence)
        cells = table_cells(text) if not self.fence and not FENCE.match(text) else []
        if self.candidate is not None:
            pending, header = self.candidate
            self.candidate = None
            if len(cells) == len(header) and all(TABLE_RULE.fullmatch(cell) for cell in cells):
                self.header = header
                return
            yield pending
        if self.header is not None:
            if cells:
                yield from self.table_row(cells)
                return
            self.header = None
        if len(cells) > 1:
            if all(TABLE_RULE.fullmatch(cell) for cell in cells):
                self.header = [""] * len(cells)
            else:
                self.candidate = row, cells
        else:
            yield row

    def preview(self, text):
        if self.header is not None and (cells := table_cells(text)):
            return self.table_row(cells)[:-1]
        return (response_line(text, self.fence)[0],)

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
        yield Line("", rule="─", style="2")
        yield Line("")

    def body(self):
        return MEMO.sub("", self.text).strip("\n")

    @staticmethod
    def formatted(text):
        formatter = ResponseFormat()
        for paragraph in text.split("\n"):
            yield from formatter.feed(paragraph)
        yield from formatter.finish()

    def brief(self):
        """What the conversation shows of work that leads to the reply. None when nothing is shortened."""
        if self.kind == "interim":
            return [Line(f"{self.author}  {' '.join(self.body().split())}", style="2", indent=2, limit=2)]
        if self.kind == "memo":
            return [Line(f"{self.heading} {self.text}", style="2", indent=2, limit=1)]
        if self.kind == "stage":
            body = [line for line in self.body().split("\n") if line.strip()]
            rest = len(body) - STAGE_LINES
            more = [Line(f"… ほか{rest}行（F2 で全文）", style="2", indent=2, limit=1)] if rest > 0 else []
            return [Line(self.heading, rule="─", style="2"),
                    *(Line(line, style="2", indent=2, limit=2) for line in body[:STAGE_LINES]), *more, Line("")]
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
                yield Line(content, style=TOOL_STYLES.get(content[:1], "2"), indent=len(paragraph) - len(content), limit=1)
        else:
            yield Line(self.text[start:], 0 if self.heading else self.color, self.model)
        if self.heading and self.kind not in {"activity", "thought"}:
            yield Line("")


class Display:
    def __init__(self, terminal=None):
        self.terminal = terminal
        self.entries = deque(maxlen=800)
        self.streaming = {}
        self.held = {}
        self.draft = None
        self.pending = []
        self.live = None
        self.partial = ""
        self.response = None
        self.view = "chat" if self.interactive else "all"
        self.thoughts = False
        self.muted = False
        self.last_status = None

    @property
    def interactive(self):
        return self.terminal is not None

    @property
    def view_label(self):
        return VIEW_LABELS.get(self.view, self.view)

    def bell(self):
        if self.interactive and not self.muted:
            self.terminal.bell()

    def shows(self, entry):
        if entry.kind == "help":
            return True
        if entry.kind == "tool":
            return self.view == "chat"
        if entry.kind == "thought":
            return self.thoughts and (self.view in VIEW_LABELS or self.view == entry.author)
        if self.view == "history":
            return entry.kind in {"instruction", "answer", "message", "reply", "interim", "stage", "note", "memo",
                                  "excerpt"}
        # A streamed message joins the conversation once it is known to be a reply or a step on the way.
        return (self.view == "all" or entry.kind in {"system", "alert"}
                or (self.view == "chat" and entry.kind not in {"activity", "excerpt"} and not self.undecided(entry))
                or (self.view == "notes" and entry.kind in {"note", "memo", "excerpt"})
                or self.view == entry.author)

    def undecided(self, entry):
        return any(entry is other for other in (*self.streaming.values(), *self.held.values())
                   if other.kind == "message")

    def print_entry(self, entry, start=0):
        brief = entry.brief() if self.view == "chat" else None
        self.pending.extend(entry.lines(start) if brief is None else brief)
        entry.shown = len(entry.text)

    def settle(self, author, kind="interim", heading=None):
        """Decide what the author's last finished message was: a step ("interim"), a "stage" or the "reply"."""
        entry = self.held.pop(author, None)
        if entry is None:
            return
        if entry is self.draft:
            self.draft = None
        entry.kind = kind
        if heading:
            entry.heading = visible(heading)
        if entry.shown != len(entry.text) and self.shows(entry) and entry.body().strip():
            self.finish_live()
            self.print_entry(entry)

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
            self.finish_live()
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
            self.draft = entry
        if self.shows(entry):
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
        return self.response.feed(text) if self.response is not None else (Line(text),)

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
            if entry is not None and entry.kind == "message":
                if entry is self.draft and not entry.body().strip():
                    self.draft = self.held.get(author)
                if not entry.body().strip():
                    # Only notes for the team: the message before it can still be the reply.
                    entry.kind, entry.shown = "interim", len(entry.text)
                    continue
                self.settle(author)
                self.held[author] = entry

    def set_view(self, view):
        if view == self.view:
            return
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
        self.finish_live()
        self.thoughts = not self.thoughts
        self.pending.append(Line(f"公開思考・進捗 {'ON' if self.thoughts else 'OFF'}", style="1"))
        if self.thoughts:
            for entry in self.entries:
                if entry.kind == "thought" and self.shows(entry) and entry.shown != len(entry.text):
                    self.pending.extend(entry.lines(entry.shown or 0))
                    entry.shown = len(entry.text)

    def drain(self, columns):
        rows = [row for line in self.pending for row in line.rows(columns)]
        self.pending.clear()
        return rows

    def reset_session(self):
        self.finish_live()
        self.entries.clear()
        self.streaming.clear()
        self.held.clear()
        self.draft = None
        self.view = "chat"
        self.last_status = None

    def paint(self, status, input_text, cursor, approvals=(), question=(), menu=(), *, waiting=(), notice="",
              target="依頼", menu_label="再開", suggestions=(),
              hint=""):
        height, width = self.terminal.size()
        columns = width - 1
        signature = (tuple(status), input_text, cursor, height, width, approvals, question, menu,
                     waiting, notice, target, menu_label, suggestions, hint, self.partial,
                     self.draft is not None and len(self.draft.text), self.live is not None)
        if not self.pending and signature == self.last_status:
            return
        self.last_status = signature

        prompt = "> "
        if columns >= 8:
            if menu:
                prompt = f"{menu_label}> "
            else:
                prompt = "回答> " if question else f"{target}> "
        editor, row, column = editor_rows(input_text, cursor, columns, prompt, min(6, max(1, height // 3)))
        suggested = [next(Line(text, style="1" if chosen else "2").rows(columns))
                     for text, chosen in suggestions[:max(0, height - len(editor) - 4)]]
        if hint and not (menu or question or suggested) and height - len(editor) > 6:
            suggested = list(Line(hint, style="2", limit=1).rows(columns))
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
        approval_lines = (row for text in approvals for row in Line(text, style="1").rows(columns))
        pinned = [] if question or menu else list(islice(approval_lines, min(4, available - len(panel_rows))))
        limit = min(available - len(pinned) - len(panel_rows), max(1, height // 2))
        footer = list(islice(Line(header[0], style="7", limit=1).rows(columns), limit))
        if members:
            for text, color, model in members:
                line = Line(text, color, model) if model else Line(text, style=str(ANSI_COLORS.get(color, 2)), limit=1)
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
        elif self.view == "chat" and self.draft is not None:
            room = min(max(4, height // 3), available - len(pinned) - len(footer) - len(panel_rows))
            recent = MEMO.sub("", self.draft.text[-3000:]).strip("\n").split("\n")[-room - 1:]
            rows = [row for line in recent for row in Line(line, markdown=True).rows(columns)]
            if room > 1 and any(line.strip() for line in recent):
                preview = [*Line(f"{self.draft.author} が書いています…", style="2", limit=1).rows(columns),
                           *rows[-(room - 1):]]
        overlay = [*preview, *pinned, *footer, *panel_rows, *suggested, *editor]
        self.terminal.update(self.drain(columns), overlay, (len(overlay) - len(editor) + row, column), height)

    def execute(self, callback, plain=False):
        if plain or not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("TERM", "") in {"dumb", ""}:
            return callback(self)
        with NativeTerminal() as terminal:
            display = Display(terminal)
            try:
                return callback(display)
            finally:
                display.finish_live()
                height, width = terminal.size()
                terminal.update(display.drain(width - 1), (), (0, 0), height)

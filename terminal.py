from collections import deque
from dataclasses import dataclass
from itertools import islice
import os
import re
import sys
import unicodedata

from native_terminal import NativeTerminal


TERMINAL_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
VIEW_LABELS = {"chat": "会話", "all": "全体", "notes": "共有メモ", "history": "履歴"}
MARKDOWN_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(?=\S)")
MARKDOWN_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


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


def response_line(text, fence):
    marker = MARKDOWN_FENCE.match(text)
    if marker:
        delimiter, suffix = marker.groups()
        if not fence:
            fence = delimiter
        elif delimiter.startswith(fence) and not suffix.strip():
            fence = ""
    title = MARKDOWN_HEADING.match(text) if not fence else None
    return Line(text[title.end():] if title else text, style="1" if title else ""), fence


ANSI_COLORS = {1: 36, 2: 35, 3: 32, 4: 34}


@dataclass(frozen=True)
class Line:
    text: str
    color: int = 0
    model: str | None = None
    style: str = ""

    def rows(self, columns):
        for line, span in wrap_model(self.text, columns, self.color, self.model):
            prefix = f"\x1b[{self.style}m" if self.style else ""
            if span:
                first, last, color = span
                line = (line[:first] + f"\x1b[{ANSI_COLORS[color]}m" + line[first:last]
                        + "\x1b[39m" + line[last:])
            yield prefix + line + ("\x1b[0m" if prefix else "")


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
        return Line(self.heading, self.color, self.model, "1" if self.kind != "activity" else "")

    def lines(self, start=0):
        if self.heading:
            yield self.header()
        if self.kind == "message":
            fence = ""
            for paragraph in self.text[:start].splitlines():
                _, fence = response_line(paragraph, fence)
            for paragraph in self.text[start:].rstrip("\n").split("\n"):
                row, fence = response_line(paragraph, fence)
                yield row
        else:
            yield Line(self.text[start:], 0 if self.heading else self.color, self.model)
        if self.heading and self.kind != "activity":
            yield Line("")


class Display:
    def __init__(self, terminal=None):
        self.terminal = terminal
        self.entries = deque(maxlen=800)
        self.streaming = {}
        self.pending = []
        self.live = None
        self.partial = ""
        self.fence = ""
        self.view = "chat" if self.interactive else "all"
        self.last_status = None
        self.footer_view = 0

    @property
    def interactive(self):
        return self.terminal is not None

    @property
    def view_label(self):
        return VIEW_LABELS.get(self.view, self.view)

    def shows(self, entry):
        if self.view == "history":
            return entry.kind in {"instruction", "message", "note", "excerpt"}
        return (self.view == "all" or entry.kind == "system"
                or (self.view == "chat" and entry.kind not in {"activity", "excerpt"})
                or (self.view == "notes" and entry.kind in {"note", "excerpt"})
                or self.view == entry.author)

    def write(self, text, author=None, kind="system", color=0, model=None, *, heading=None):
        text = visible(text)
        heading = visible(heading) if heading else None
        if not self.interactive:
            print(f"{heading} {text}" if heading else text, flush=True)
            return
        entry = Entry(text, author, kind, color, model, heading)
        self.entries.append(entry)
        if self.shows(entry):
            self.finish_live()
            self.pending.extend(entry.lines())
            entry.shown = len(entry.text)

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
        if self.shows(entry):
            if self.live is not entry:
                self.finish_live()
                self.live = entry
                self.pending.append(entry.header())
                if kind == "message":
                    for paragraph in entry.text.splitlines():
                        _, self.fence = response_line(paragraph, self.fence)
            parts = (self.partial + text).split("\n")
            self.partial = parts.pop()
            self.pending.extend(self.live_line(paragraph) for paragraph in parts)
            entry.shown = len(entry.text) + len(text)
        entry.text += text
        if len(entry.text) > 16_000:
            dropped = len(entry.text) - 12_000
            entry.text = "…" + entry.text[-12_000:]
            if entry.shown is not None:
                entry.shown = max(0, entry.shown - dropped + 1)

    def live_line(self, text):
        if self.live.kind == "message":
            line, self.fence = response_line(text, self.fence)
            return line
        return Line(text)

    def finish_live(self):
        if self.live is None:
            return
        if self.partial:
            self.pending.append(self.live_line(self.partial))
        if self.live.kind == "message":
            self.pending.append(Line(""))
        self.live = None
        self.partial = self.fence = ""

    def boundary(self, author, channel=None):
        keys = [key for key in self.streaming if key[0] == author] if channel is None else [(author, channel)]
        for key in keys:
            entry = self.streaming.pop(key, None)
            if entry is self.live:
                self.finish_live()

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
            self.pending.extend(entry.lines(start))
            entry.shown = len(entry.text)

    def drain(self, columns):
        rows = [row for line in self.pending for row in line.rows(columns)]
        self.pending.clear()
        return rows

    def paint(self, status, input_text, cursor, approvals=(), question=()):
        height, width = self.terminal.size()
        columns = width - 1
        signature = (tuple(status), input_text, cursor, self.footer_view, height, width, approvals, question,
                     self.partial, self.live is not None)
        if not self.pending and signature == self.last_status:
            return
        self.last_status = signature

        # The last row always holds the editable prompt. Leave room for transcript above it.
        available = max(0, height - 2)
        header, *members = status
        pinned = list(islice((row for text in question or approvals for row in Line(text, style="1").rows(columns)),
                             min(available, max(4, height // 2) if question else 4)))
        limit = min(available - len(pinned), max(1, height // 2))
        footer = list(islice(Line(header[0], style="7").rows(columns), min(2, limit)))
        if members:
            first = self.footer_view % len(members)
            for text, color, model in members[first:] + members[:first]:
                rows = list(Line(text, color, model).rows(columns))
                if len(footer) > 1 and len(footer) + len(rows) > limit:
                    break
                footer.extend(rows[:limit - len(footer)])
                if len(footer) >= limit:
                    break
        preview = []
        if self.live is not None and self.partial:
            line = response_line(self.partial, self.fence)[0] if self.live.kind == "message" else Line(self.partial)
            room = min(4, available - len(pinned) - len(footer))
            if room:
                preview = list(line.rows(columns))[-room:]
        prompt = "回答> " if question and columns >= 8 else "> "
        prompt_width = text_width(prompt)
        first = cursor
        while first and text_width(input_text[first - 1:cursor]) + prompt_width < columns:
            first -= 1
        input_line = next(wrap(input_text[first:], columns - prompt_width))
        overlay = [*preview, *pinned, *footer, prompt + input_line]
        x = min(columns, prompt_width + text_width(input_text[first:cursor]))
        self.terminal.update(self.drain(columns), overlay, (len(overlay) - 1, x), height)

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

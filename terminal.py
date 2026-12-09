from collections import deque
from dataclasses import dataclass, field
from itertools import islice
import os
import re
import sys
import unicodedata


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


def wrap_response(text, width):
    fence = ""
    for paragraph in text.split("\n"):
        marker = MARKDOWN_FENCE.match(paragraph)
        if marker:
            delimiter, suffix = marker.groups()
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not suffix.strip():
                fence = ""
        title = MARKDOWN_HEADING.match(paragraph) if not fence else None
        for line in wrap(paragraph[title.end():] if title else paragraph, width):
            yield line, None, title is not None


@dataclass
class Entry:
    text: str
    author: str | None
    kind: str
    color: int
    model: str | None
    heading: str | None = None
    wrap_width: int = field(default=0, init=False)
    wrapped: tuple = field(default=(), init=False)

    def lines(self, columns):
        if columns != self.wrap_width:
            if self.heading:
                heading = wrap_model(self.heading, columns, self.color, self.model)
                body = self.text.rstrip("\n")
                lines = (wrap_response(body, columns) if self.kind == "message"
                         else ((line, None, False) for line in wrap(body, columns)))
                self.wrapped = (
                    *((line, color, True) for line, color in heading),
                    *lines,
                    ("", None, False),
                )
            else:
                self.wrapped = tuple((line, color, False) for line, color in
                                     wrap_model(self.text, columns, self.color, self.model))
            self.wrap_width = columns
        return self.wrapped


@dataclass(frozen=True)
class Scrollbar:
    height: int
    total: int
    offset: int

    @property
    def size(self):
        return max(1, self.height * self.height // self.total)

    @property
    def travel(self):
        return self.height - self.size

    @property
    def top(self):
        return round((1 - self.offset / (self.total - self.height)) * self.travel)


class Display:
    def __init__(self, screen=None, curses=None):
        self.screen = screen
        self.curses = curses
        self.entries = deque(maxlen=800)
        self.streaming = {}
        self.view = "chat" if screen is not None else "all"
        self.anchor = None
        self.scroll_delta = 0
        self.scroll_fraction = None
        self.scrollbar = None
        self.drag = None
        self.page_size = 1
        self.dirty = True
        self.last_status = None
        self.footer_view = 0
        if screen is not None:
            screen.timeout(0)
            if curses.has_colors():
                curses.start_color()
                background = -1
                try:
                    curses.use_default_colors()
                except curses.error:
                    background = curses.COLOR_BLACK
                for number, foreground in enumerate((
                    curses.COLOR_CYAN, curses.COLOR_MAGENTA, curses.COLOR_GREEN,
                    curses.COLOR_BLUE,
                ), start=1):
                    curses.init_pair(number, foreground, background)

    def write(self, text, author=None, kind="system", color=0, model=None, *, heading=None):
        text = visible(text)
        if heading is not None:
            heading = visible(heading)
        if self.screen is None:
            print(f"{heading} {text}" if heading else text, flush=True)
            return
        self.entries.append(Entry(text, author, kind, color, model, heading))
        self.dirty = True

    def delta(self, author, channel, label, text, color, model=None, kind="activity"):
        if self.screen is None:
            return
        key = (author, channel)
        entry = self.streaming.get(key)
        if entry is None:
            entry = (Entry("", author, kind, color, model, label) if kind == "message"
                     else Entry(label + " ", author, kind, color, model))
            self.streaming[key] = entry
            self.entries.append(entry)
        entry.text += visible(text)
        if len(entry.text) > 16_000:
            entry.text = ("…" if entry.heading else label + " …") + entry.text[-12_000:]
            entry.model = model
        entry.wrap_width = 0
        self.dirty = True

    def boundary(self, author, channel=None):
        keys = [key for key in self.streaming if key[0] == author] if channel is None else [(author, channel)]
        for key in keys:
            self.streaming.pop(key, None)

    def filtered_entries(self, reverse=False):
        for entry in (reversed(self.entries) if reverse else self.entries):
            if self.view == "history":
                if entry.kind in {"instruction", "message", "note", "excerpt"}:
                    yield entry
                continue
            if (self.view == "all" or entry.kind == "system" or
                    (self.view == "chat" and entry.kind not in {"activity", "excerpt"}) or
                    (self.view == "notes" and entry.kind in {"note", "excerpt"}) or
                    (self.view == entry.author)):
                yield entry

    def set_view(self, view):
        self.view = view
        self.follow_latest()

    @property
    def view_label(self):
        return VIEW_LABELS.get(self.view, self.view)

    def follow_latest(self):
        self.anchor = None
        self.scroll_delta = 0
        self.scroll_fraction = None
        self.drag = None
        self.dirty = True

    def scroll(self, rows):
        self.scroll_delta += rows
        self.dirty = True

    def scroll_mouse(self):
        try:
            _, x, y, _, buttons = self.curses.getmouse()
        except self.curses.error:
            return
        curses = self.curses
        if buttons & curses.BUTTON4_PRESSED:
            self.scroll(1)
        elif buttons & getattr(curses, "BUTTON5_PRESSED", 0):
            self.scroll(-1)
        elif buttons & curses.BUTTON1_RELEASED:
            self.drag = None
        elif buttons & curses.REPORT_MOUSE_POSITION and self.drag is not None:
            if self.drag[0] == "bar":
                self.drag_scrollbar(y, self.drag[1])
            else:
                self.scroll(y - self.drag[1])
                self.drag = ("log", y)
        elif buttons & curses.BUTTON1_PRESSED and self.scrollbar and 0 <= y < self.scrollbar.height:
            if x >= self.screen.getmaxyx()[1] - 2:
                bar = self.scrollbar
                on_thumb = bar.top <= y < bar.top + bar.size
                grab = y - bar.top if on_thumb else bar.size // 2
                self.drag = ("bar", grab)
                if not on_thumb:
                    self.drag_scrollbar(y, grab)
            else:
                self.drag = ("log", y)

    def drag_scrollbar(self, row, grab):
        if self.scrollbar and self.scrollbar.travel:
            self.scroll_delta = 0
            self.scroll_fraction = min(1.0, max(0.0, (row - grab) / self.scrollbar.travel))
            self.dirty = True

    def log_window(self, columns, height):
        # While browsing, locate the bottom visible line even if newer entries have grown.
        anchor_entry, anchor_row = self.anchor or (None, 0)
        offset = None if self.anchor else 0
        groups = []
        total = 0
        for entry in self.filtered_entries(reverse=True):
            wrapped = entry.lines(columns)
            if entry is anchor_entry:
                offset = total + max(0, len(wrapped) - 1 - anchor_row)
            groups.append((entry, wrapped))
            total += len(wrapped)

        oldest = max(0, total - height)
        if self.scroll_fraction is not None:
            offset = round((1 - self.scroll_fraction) * oldest)
        elif offset is None:
            offset = oldest
        skip = min(oldest, max(0, offset + self.scroll_delta))
        following = skip == 0
        self.scrollbar = Scrollbar(height, total, skip) if oldest else None
        self.anchor = None
        self.scroll_delta = 0
        self.scroll_fraction = None

        rows = []
        for entry, wrapped in groups:
            end = len(wrapped) - skip
            if end <= 0:
                skip -= len(wrapped)
                continue
            skip = 0
            if not rows and not following:
                self.anchor = (entry, end - 1)
            start = max(0, end - (height - len(rows)))
            rows.extend(reversed(wrapped[start:end]))
            if len(rows) == height:
                break
        return reversed(rows)

    def paint(self, status, input_text, cursor, approvals=(), question=()):
        size = self.screen.getmaxyx()
        signature = (tuple(status), input_text, cursor, self.footer_view, size, approvals, question)
        if not self.dirty and signature == self.last_status:
            return
        self.dirty = False
        self.last_status = signature
        height, width = size
        self.screen.erase()
        if height < 3 or width < 5:
            self.scrollbar = None
            self.screen.refresh()
            return
        columns = width - 1
        header, *members = status
        pinned_text = question or approvals
        pinned_length = min(max(5, height // 2) if question else 4, height - 2)
        pinned = list(islice((line for text in pinned_text for line in wrap_model(text, columns)), pinned_length))
        footer = list(islice(wrap_model(header[0], columns, *header[1:]), min(2, height - len(pinned) - 2)))
        limit = min(max(1, height // 2), height - len(pinned) - 2)
        if members:
            rotated = members[self.footer_view % len(members):] + members[:self.footer_view % len(members)]
            for text, color, model in rotated:
                lines = list(wrap_model(text, columns, color, model))
                if len(footer) + len(lines) > limit and len(footer) > 1:
                    break
                footer.extend(lines[:max(0, limit - len(footer))])
                if len(footer) >= limit:
                    break
        content_rows = height - len(pinned) - len(footer) - 1
        self.page_size = max(1, content_rows - 1)
        for y, (line, highlight, heading) in enumerate(self.log_window(width - 3, content_rows)):
            self.draw(y, line, highlight, self.curses.A_BOLD if heading else 0)
        if self.scrollbar:
            bar = self.scrollbar
            top = bar.top
            for y in range(bar.height):
                thumb = top <= y < top + bar.size
                self.draw(y, "█" if thumb else "│", style=self.curses.A_BOLD if thumb else self.curses.A_DIM,
                          column=width - 2)
        for y, (line, highlight) in enumerate(pinned, start=content_rows):
            self.draw(y, line, highlight, self.curses.A_BOLD)
        prompt = "回答> " if question else "> "
        prompt_width = text_width(prompt)
        input_row = content_rows + len(pinned)
        first = cursor
        while first and text_width(input_text[first - 1:cursor]) + prompt_width < columns:
            first -= 1
        input_line = next(wrap(input_text[first:], max(1, columns - prompt_width)))
        self.draw(input_row, prompt + input_line)
        for i, (line, highlight) in enumerate(footer, start=input_row + 1):
            self.draw(i, line, highlight, self.curses.A_REVERSE if i == input_row + 1 else 0)
        x = min(columns, prompt_width + text_width(input_text[first:cursor]))
        try:
            self.screen.move(input_row, x)
            self.screen.refresh()
        except self.curses.error:
            self.dirty = True

    def draw(self, row, text, highlight=None, style=0, *, column=0):
        try:
            self.screen.addstr(row, column, text, style)
            if highlight and self.curses.has_colors():
                first, last, color = highlight
                self.screen.addstr(row, column + text_width(text[:first]), text[first:last],
                                   style | self.curses.color_pair(color))
        except self.curses.error:
            pass

    def execute(self, callback, plain=False):
        if plain or not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("TERM", "") in {"dumb", ""}:
            return callback(self)
        import curses

        def run(screen):
            display = Display(screen, curses)
            mask, _ = curses.mousemask(curses.BUTTON4_PRESSED | getattr(curses, "BUTTON5_PRESSED", 0)
                                       | curses.BUTTON1_PRESSED | curses.BUTTON1_RELEASED
                                       | curses.REPORT_MOUSE_POSITION)
            curses.mouseinterval(0)
            sgr_mouse = mask and curses.tigetstr("kmous") == b"\x1b[<"
            if sgr_mouse:
                sys.stdout.write("\x1b[?1002h")
                sys.stdout.flush()
            try:
                return callback(display)
            finally:
                if sgr_mouse:
                    sys.stdout.write("\x1b[?1002l")
                    sys.stdout.flush()
                curses.mousemask(0)

        return curses.wrapper(run)

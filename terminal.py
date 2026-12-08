from collections import deque
from dataclasses import dataclass
from itertools import islice
import os
import re
import sys
import unicodedata


TERMINAL_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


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


@dataclass
class Entry:
    text: str
    author: str | None
    kind: str
    color: int


class Display:
    def __init__(self, screen=None, curses=None):
        self.screen = screen
        self.curses = curses
        self.entries = deque(maxlen=800)
        self.streaming = {}
        self.view = "all"
        self.offset = 0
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
                    curses.COLOR_YELLOW, curses.COLOR_BLUE,
                ), start=1):
                    curses.init_pair(number, foreground, background)

    def write(self, text, author=None, kind="system", color=0):
        text = visible(text)
        if self.screen is None:
            print(text, flush=True)
            return
        self.entries.append(Entry(text, author, kind, color))
        self.dirty = True

    def delta(self, author, channel, label, text, color):
        if self.screen is None:
            return
        key = (author, channel)
        entry = self.streaming.get(key)
        if entry is None:
            entry = Entry(label + " ", author, "activity", color)
            self.streaming[key] = entry
            self.entries.append(entry)
        entry.text += visible(text)
        if len(entry.text) > 16_000:
            entry.text = label + " …" + entry.text[-12_000:]
        self.dirty = True

    def boundary(self, author, channel=None):
        keys = [key for key in self.streaming if key[0] == author] if channel is None else [(author, channel)]
        for key in keys:
            self.streaming.pop(key, None)

    def filtered_entries(self, reverse=False):
        for entry in (reversed(self.entries) if reverse else self.entries):
            if (self.view == "all" or entry.kind == "system" or
                    (self.view == "notes" and entry.kind == "note") or
                    (self.view == entry.author)):
                yield entry

    def set_view(self, view):
        self.view = view
        self.offset = 0
        self.dirty = True

    def paint(self, status, input_text, cursor):
        status = [(visible(text), color) for text, color in status]
        size = self.screen.getmaxyx()
        signature = (tuple(status), input_text, cursor, self.offset, self.footer_view, size)
        if not self.dirty and signature == self.last_status:
            return
        self.dirty = False
        self.last_status = signature
        height, width = size
        self.screen.erase()
        if height < 3 or width < 5:
            self.screen.refresh()
            return
        columns = width - 1
        header, *members = status
        footer = [(line, header[1]) for line in list(wrap(header[0], columns))[:2]]
        limit = min(max(1, height // 2), max(1, height - len(footer) - 2))
        if members:
            rotated = members[self.footer_view % len(members):] + members[:self.footer_view % len(members)]
            for text, color in rotated:
                lines = list(wrap(text, columns))
                if len(footer) + len(lines) > limit + 1 and len(footer) > 1:
                    break
                footer.extend((line, color) for line in lines[:max(1, limit + 1 - len(footer))])
                if len(footer) >= limit + 1:
                    break
        footer = footer[:height - 2]
        content_rows = height - len(footer) - 1
        lines = list(islice(
            ((line, entry.color) for entry in self.filtered_entries(reverse=True)
             for line in reversed(list(wrap(entry.text, columns)))),
            content_rows + min(self.offset, 4000),
        ))
        offset = min(self.offset, max(0, len(lines) - content_rows))
        self.offset = offset
        rows = reversed(lines[offset:offset + content_rows])
        for y, (line, color) in enumerate(rows):
            self.draw(y, line, color)
        prompt = "> "
        first = cursor
        while first and text_width(input_text[first - 1:cursor]) + len(prompt) < columns:
            first -= 1
        input_line = next(wrap(input_text[first:], max(1, columns - len(prompt))))
        self.draw(content_rows, prompt + input_line, 0)
        for i, (line, color) in enumerate(footer, start=content_rows + 1):
            self.draw(i, line, color, self.curses.A_REVERSE if i == content_rows + 1 else 0)
        x = min(columns, len(prompt) + text_width(input_text[first:cursor]))
        self.screen.move(content_rows, x)
        self.screen.refresh()

    def draw(self, row, text, color, style=0):
        if color and self.curses.has_colors():
            style |= self.curses.color_pair(color)
        try:
            self.screen.addstr(row, 0, text, style)
        except self.curses.error:
            pass

    def execute(self, callback, plain=False):
        if plain or not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("TERM", "") in {"dumb", ""}:
            return callback(self)
        import curses
        return curses.wrapper(lambda screen: callback(Display(screen, curses)))

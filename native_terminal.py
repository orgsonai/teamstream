from dataclasses import dataclass
from enum import Enum, auto
import codecs
import os
import re
import select
import sys
import termios
import time


class Key(Enum):
    LEFT = auto()
    RIGHT = auto()
    UP = auto()
    DOWN = auto()
    SHIFT_LEFT = auto()
    HOME = auto()
    END = auto()
    DELETE = auto()
    SUBMIT = auto()
    NEWLINE = auto()
    SHIFT_TAB = auto()
    PAGE_UP = auto()
    PAGE_DOWN = auto()
    WORD_LEFT = auto()
    WORD_RIGHT = auto()
    F1 = auto()
    F2 = auto()
    F3 = auto()
    F4 = auto()
    F5 = auto()
    F6 = auto()
    EOF = auto()


@dataclass(frozen=True)
class Paste:
    text: str


PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"
PASTE_TIMEOUT = 1

KEYS = {
    "\x1b[D": Key.LEFT, "\x1bOD": Key.LEFT,
    "\x1b[C": Key.RIGHT, "\x1bOC": Key.RIGHT,
    "\x1b[A": Key.UP, "\x1bOA": Key.UP,
    "\x1b[B": Key.DOWN, "\x1bOB": Key.DOWN,
    "\x1b[1;2D": Key.SHIFT_LEFT, "\x1b[2D": Key.SHIFT_LEFT, "\x1b[d": Key.SHIFT_LEFT, "\x1bO2D": Key.SHIFT_LEFT,
    "\x1b[H": Key.HOME, "\x1bOH": Key.HOME, "\x1b[1~": Key.HOME, "\x1b[7~": Key.HOME,
    "\x1b[F": Key.END, "\x1bOF": Key.END, "\x1b[4~": Key.END, "\x1b[8~": Key.END,
    "\x1b[3~": Key.DELETE,
    "\x1b[13;5u": Key.SUBMIT, "\x1b[27;5;13~": Key.SUBMIT,
    "\x1b[Z": Key.SHIFT_TAB, "\x1b[5~": Key.PAGE_UP, "\x1b[6~": Key.PAGE_DOWN,
    "\x1b\r": Key.NEWLINE, "\x1b[13;2u": Key.NEWLINE, "\x1b[27;2;13~": Key.NEWLINE, "\x1b[13;3u": Key.NEWLINE,
    "\x1b[1;5D": Key.WORD_LEFT, "\x1b[1;3D": Key.WORD_LEFT, "\x1bb": Key.WORD_LEFT,
    "\x1b[1;5C": Key.WORD_RIGHT, "\x1b[1;3C": Key.WORD_RIGHT, "\x1bf": Key.WORD_RIGHT,
    "\x1bOP": Key.F1, "\x1b[11~": Key.F1, "\x1b[[A": Key.F1,
    "\x1bOQ": Key.F2, "\x1b[12~": Key.F2, "\x1b[[B": Key.F2,
    "\x1bOR": Key.F3, "\x1b[13~": Key.F3, "\x1b[[C": Key.F3,
    "\x1bOS": Key.F4, "\x1b[14~": Key.F4, "\x1b[[D": Key.F4,
    "\x1b[15~": Key.F5, "\x1b[[E": Key.F5,
    "\x1b[17~": Key.F6,
}
MODIFIED_KEY = re.compile(r"\x1b\[1;(\d+)(?::\d+)?([A-DFH])")
LOCK_KEYS = 64 | 128
ESCAPE_KEY = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O[@-~])")


def position(row, column=1):
    return f"\x1b[{row};{column}H"


class NativeTerminal:
    def __init__(self):
        self.input = sys.stdin.fileno()
        self.output = sys.stdout
        self.saved_mode = None
        self.decoder = codecs.getincrementaldecoder(sys.stdin.encoding or "utf-8")(errors="replace")
        self.keys = ""
        self.escape_since = None
        self.paste_since = None
        self.alternate = False
        self.log_row = None
        self.overlay_row = None
        self.height = 0

    def __enter__(self):
        self.saved_mode = termios.tcgetattr(self.input)
        mode = termios.tcgetattr(self.input)
        # Preserve Enter (CR) and Ctrl+J (LF) as distinct input.
        mode[0] &= ~(termios.ICRNL | termios.INLCR | termios.IGNCR)
        mode[3] &= ~(termios.ICANON | termios.ECHO | termios.IEXTEN)
        mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
        # Ctrl+C reaches the input line instead of ending every running AI.
        mode[6][termios.VINTR] = b"\0"
        termios.tcsetattr(self.input, termios.TCSANOW, mode)
        self.output.write("\x1b[?2004h")
        self.output.flush()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.leave_screen()
        self.output.write("\x1b[?2004l")
        self.output.flush()
        termios.tcsetattr(self.input, termios.TCSADRAIN, self.saved_mode)

    def size(self):
        size = os.get_terminal_size(self.output.fileno())
        return max(1, size.lines), max(5, size.columns)

    def read_key(self):
        pasting = self.paste_since is not None
        if (not self.keys or self.escape_since is not None or pasting) and select.select([self.input], [], [], 0)[0]:
            data = os.read(self.input, 65_536)
            if not data:
                return Key.EOF
            self.keys += self.decoder.decode(data)
            if pasting:
                self.paste_since = time.monotonic()
        if not self.keys:
            return None
        if self.keys.startswith(PASTE_START):
            return self.read_paste()
        if not self.keys.startswith("\x1b"):
            key, self.keys = self.keys[0], self.keys[1:]
            return key
        if modified := MODIFIED_KEY.match(self.keys):
            # Some terminals also report Caps Lock and Num Lock as modifiers.
            modifiers = (int(modified[1]) - 1) & ~LOCK_KEYS
            code = f"\x1b[1;{modifiers + 1}{modified[2]}" if modifiers else f"\x1b[{modified[2]}"
            self.keys = code + self.keys[modified.end():]
        for code, key in KEYS.items():
            if self.keys.startswith(code):
                self.keys = self.keys[len(code):]
                self.escape_since = None
                return key
        match = ESCAPE_KEY.match(self.keys)
        if match and not any(code.startswith(self.keys) for code in KEYS):
            self.keys = self.keys[match.end():]
        elif len(self.keys) > 1 and self.keys[1] not in "[O":
            if self.keys[1] == "\x1b":
                self.keys = self.keys[1:]
                self.escape_since = None
                return "\x1b"
            # Keep Alt chords distinct from a standalone Esc.
            self.keys = self.keys[2:]
        else:
            now = time.monotonic()
            if self.escape_since is None:
                self.escape_since = now
            if now - self.escape_since < 0.05:
                return None
            key = self.keys if self.keys == "\x1b" else None
            self.keys = ""
            self.escape_since = None
            return key
        self.escape_since = None
        return None

    def show_screen(self, rows, cursor=None):
        """Draw a separate screen. The conversation and its scrollback stay as they are underneath."""
        output = ["" if self.alternate else "\x1b[?1049h"]
        self.alternate = True
        output.extend(f"{position(index)}\x1b[2K{row}" for index, row in enumerate(rows, 1))
        output.append("\x1b[J")
        output.append(position(cursor[0] + 1, cursor[1] + 1) + "\x1b[?25h" if cursor else "\x1b[?25l")
        self.output.write("".join(output))
        self.output.flush()

    def leave_screen(self):
        if self.alternate:
            self.alternate = False
            self.output.write("\x1b[?25h\x1b[?1049l")
            self.output.flush()

    def bell(self, message=""):
        """Ring, and ask the terminal for a notification. One that does not know the sequence ignores it."""
        message = "".join(char if char.isprintable() and char != ";" else " " for char in message)
        # The notification goes first: z2term shows only the first call of a tab within some seconds.
        self.output.write((f"\x1b]777;notify;Teamstream;{message}\x1b\\" if message else "") + "\a")
        self.output.flush()

    def read_paste(self):
        self.escape_since = None
        body, closed, rest = self.keys[len(PASTE_START):].partition(PASTE_END)
        now = time.monotonic()
        if self.paste_since is None:
            self.paste_since = now
        if not closed and now - self.paste_since < PASTE_TIMEOUT:
            return None
        self.keys = rest
        self.paste_since = None
        return Paste(body.replace("\r\n", "\n").replace("\r", "\n"))

    def redraw(self, log, overlay, cursor, height):
        """Replace everything printed so far, the scrollback included."""
        self.output.write("\x1b[?2026h\x1b[H\x1b[2J\x1b[3J")
        self.overlay_row, self.height = None, height
        self.log_row = max(1, height - len(overlay) - len(log) + 1)
        self.update(log, overlay, cursor, height)
        self.output.write("\x1b[?2026l")
        self.output.flush()

    def update(self, log, overlay, cursor, height):
        change = height - self.height
        self.log_row = height if self.log_row is None else min(height, max(1, self.log_row + change))
        output = []
        if self.overlay_row is not None:
            start = min(height, max(1, self.overlay_row + change))
            output.append(position(start) + "\x1b[J")
        if log:
            output.append(position(self.log_row) + "".join(line + "\r\n" for line in log))
            self.log_row = min(height, self.log_row + len(log))

        # Move the transcript up with full-screen line feeds so the emulator records it.
        self.overlay_row = height - len(overlay) + 1 if overlay else None
        if self.overlay_row is not None:
            extra = max(0, self.log_row - self.overlay_row)
            if extra:
                output.append(position(height) + "\r\n" * extra)
                self.log_row -= extra
            output.append(position(self.overlay_row) + "\r\n".join(overlay))
            output.append(position(self.overlay_row + cursor[0], 1 + cursor[1]))
        else:
            output.append(position(self.log_row))
        self.output.write("".join(output))
        self.output.flush()
        self.height = height

import re

from i18n import tr


def word_left(text, cursor):
    return re.search(r"(?:\w+|[^\w\s]+)?\s*$", text[:cursor]).start()


def word_right(text, cursor):
    return cursor + re.match(r"\s*(?:\w+|[^\w\s]+)?", text[cursor:]).end()


class InputRecall:
    def __init__(self):
        self.reset()

    def reset(self):
        self.index = None
        self.draft = ("", 0)

    def move(self, entries, direction, text, cursor):
        if not entries or (self.index is None and direction > 0):
            return text, cursor
        if self.index is None:
            self.draft = text, cursor
            self.index = len(entries)
        self.index = min(len(entries), max(0, self.index + direction))
        if self.index == len(entries):
            return self.draft
        text = entries[self.index]
        return text, len(text)


SHOWN_SUGGESTIONS = 6
MAX_MATCHES = 50


def rank(query, value):
    """Order candidates by how directly they match, or None when they do not."""
    query, value = query.casefold(), value.casefold()
    if value.startswith(query):
        return 0
    if value.rpartition("/")[2].startswith(query):
        return 1
    return 2 if query in value else None


class Completion:
    """Candidates for the /command or the @name / @file being typed."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.matches = ()
        self.index = None
        self.source = self.inserted = self.files = None

    def update(self, text, cursor, names=(), commands=(), files=()):
        """Commands and names are (value, description) pairs. Files are plain paths."""
        same_files = self.files is files or self.index is not None
        if (text, cursor) == self.source and same_files or self.inserted is not None and (text, cursor) == self.inserted:
            return
        self.reset()
        self.source = text, cursor
        self.files = files
        if command := re.match(r"/([\w:-]*)$", text[:cursor]):
            self.prefix, start, query, groups = "/", 0, command[1], (commands,)
        elif mention := re.search(r"(?<!\S)@([^\s@]*)$", text[:cursor]):
            paths = ((path, "") for path in files)
            self.prefix, start, query, groups = "@", mention.start(), mention[1], (names, paths)
        else:
            return
        found = []
        for group in groups:
            ranked = [(order, len(value), value, detail) for value, detail in group
                      if (order := rank(query, value)) is not None]
            found.extend((value, detail) for _, _, value, detail in sorted(ranked)[:MAX_MATCHES])
        if len(found) == 1 and found[0][0] == query:
            return
        self.matches = tuple(found[:MAX_MATCHES])
        end = re.match(r"\S*", text[cursor:]).end() + cursor
        self.before, self.after = text[:start], text[end:]

    def open(self):
        return bool(self.matches) and self.inserted is None

    def move(self, step):
        self.index = (0 if step > 0 else len(self.matches) - 1) if self.index is None else (
            (self.index + step) % len(self.matches))

    def accept(self):
        """Insert the selected candidate. Repeated calls replace it with the next one."""
        if not self.matches:
            return None
        if self.inserted is not None:
            self.move(1)
        elif self.index is None:
            self.index = 0
        value = self.prefix + self.matches[self.index][0]
        separator = "" if self.after[:1].isspace() else " "
        self.inserted = self.before + value + separator + self.after, len(self.before) + len(value) + 1
        return self.inserted

    def rows(self):
        start = min(max(0, (self.index or 0) - SHOWN_SUGGESTIONS + 1), max(0, len(self.matches) - SHOWN_SUGGESTIONS))
        return tuple((f"{'›' if index == self.index else ' '} {self.prefix}{value}" + (f"  {' '.join(detail.split())}" if detail else ""),
                      index == self.index)
                     for index, (value, detail) in enumerate(self.matches[start:start + SHOWN_SUGGESTIONS], start))


class Menu:
    """A list to choose from, narrowed down by typing."""

    def __init__(self, label, title, items, select):
        self.label, self.title, self.items, self.select = label, title, list(items), select
        self.query = ""
        self.selected = 0

    def matches(self):
        return [item for item in self.items if self.query.casefold() in f"{item[0]} {item[1]}".casefold()]

    def move(self, step):
        self.selected = min(max(0, self.selected + step), max(0, len(self.matches()) - 1))

    def type(self, query):
        self.query = query
        self.selected = 0

    def rows(self, limit):
        found = self.matches()
        start = min(max(0, self.selected - limit // 2), max(0, len(found) - limit))
        rows = [tr("{0}  {1}/{2}  ↑↓ 選択 · Enter 決定 · 入力で絞り込み · Esc", self.title, self.selected + 1 if found else 0, len(found))]
        for index, (value, detail) in enumerate(found[start:start + limit], start):
            rows.append(f"{'> ' if index == self.selected else '  '}{' '.join(value.split())}"
                        + (f"  {' '.join(detail.split())}" if detail else ""))
        return rows

    def choose(self):
        found = self.matches()
        return found[self.selected][0] if found else None

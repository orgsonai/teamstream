import re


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


class MentionCompletion:
    def __init__(self):
        self.reset()

    def reset(self):
        self.matches = ()
        self.selection = 0
        self.previous = None

    def complete(self, text, cursor, names, commands=()):
        if self.previous == (text, cursor):
            self.selection = (self.selection + 1) % len(self.matches)
        else:
            self.reset()
            mention = re.search(r"(?<!\S)@([A-Za-z0-9_-]*)$", text[:cursor])
            self.prefix = "@"
            if not mention:
                mention = re.match(r"/([a-z-]*)$", text[:cursor])
                self.prefix, names = "/", commands
            if not mention:
                return None
            self.matches = tuple(name for name in names if name.casefold().startswith(mention[1].casefold()))
            if not self.matches:
                return None
            end = re.match(r"[A-Za-z0-9_-]*", text[cursor:]).end() + cursor
            self.before = text[:mention.start()]
            self.after = text[end:]
        completion = self.prefix + self.matches[self.selection]
        separator = "" if self.after[:1].isspace() else " "
        text = self.before + completion + separator + self.after
        cursor = len(self.before) + len(completion) + 1
        self.previous = text, cursor
        return self.previous

"""The requests that were not finished, kept next to the notes so that a restart does not lose them."""
from contextlib import suppress
import json

from workspace import atomic_json


KINDS = {"message", "parallel", "delegated", "team"}
DEFAULTS = {"started": False, "author": "", "paths": [], "read_only": False, "roles": None, "long": 0, "report": ""}


def queue_path(notebook):
    return notebook.with_name(notebook.name + ".queue.json")


def entry(kind, members, text, **details):
    return {**DEFAULTS, "kind": kind, "members": list(members), "text": text, **details}


def valid(item):
    def names(value):
        return isinstance(value, list) and all(isinstance(name, str) for name in value)

    if not (isinstance(item, dict) and item.get("kind") in KINDS and isinstance(item.get("text"), str) and item["text"]
            and names(item.get("members"))):
        return False
    item = {**DEFAULTS, **item}
    roles = item["roles"]
    return (names(item["paths"]) and all(isinstance(item[key], bool) for key in ("started", "read_only"))
            and all(isinstance(item[key], str) for key in ("author", "report"))
            and (item["long"] == "unlimited" or type(item["long"]) is int and item["long"] >= 0)
            and (roles is None or isinstance(roles, dict) and isinstance(roles.get("plan"), str)
                 and isinstance(roles.get("build"), str) and names(roles.get("review"))))


def load(notebook):
    try:
        items = json.loads(queue_path(notebook).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [{**DEFAULTS, **item} for item in items if valid(item)] if isinstance(items, list) else []


def store(notebook, entries):
    if entries:
        atomic_json(queue_path(notebook), entries)
    else:
        with suppress(FileNotFoundError):
            queue_path(notebook).unlink()

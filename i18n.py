"""The language of the screen. The Japanese text in the source is the key into the other catalogs."""
from importlib import import_module
import json
import os
from pathlib import Path


LANGUAGES = {"ja": "日本語", "en": "English", "zh": "简体中文"}
DEFAULT = "ja"
# The instructions for the AIs stay as they are, so the language of their replies has to be named.
REPLY_LANGUAGE = {
    "ja": "",
    "en": "\nThe user works in English. Write replies, progress notes, plans, reviews, questions and memos in English, "
          "even though these instructions are in Japanese. Use another language only when the user writes in it.",
    "zh": "\n用户使用简体中文。即使这些说明是日语，回复、进度说明、计划、评审、提问和备忘也请用简体中文书写。"
          "只有当用户使用其他语言时才改用该语言。",
}
_language = DEFAULT


def catalog(code):
    return import_module(f"messages_{code}") if code != DEFAULT else None


def language():
    return _language


def set_language(code):
    global _language
    if code not in LANGUAGES:
        raise ValueError(code)
    _language = code


def tr(text, *values):
    """Translate text. Numbered fields are filled in afterwards, because their order differs by language."""
    messages = catalog(_language)
    if messages is not None:
        text = messages.TEXT.get(text, text)
    return text.format(*values) if values else text


def page(name, default):
    """A long text, which the catalogs keep under a name."""
    messages = catalog(_language)
    return default if messages is None else messages.PAGES[name]


def variants(text):
    """The text in every language, to recognize what an AI was told to write before the language changed."""
    return {text, *(catalog(code).TEXT[text] for code in LANGUAGES if code != DEFAULT)}


def settings_path():
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "teamstream" / "settings.json"


def saved_language():
    try:
        code = json.loads(settings_path().read_text(encoding="utf-8"))["language"]
        return code if code in LANGUAGES else DEFAULT
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT


def save_language(code):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps({"language": code}) + "\n", encoding="utf-8")

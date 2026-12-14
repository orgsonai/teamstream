"""What the user chose for every project: the display language, and whether the terminal rings."""
import json
import os
from pathlib import Path


def settings_path():
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "teamstream" / "settings.json"


def load_settings():
    try:
        values = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return values if isinstance(values, dict) else {}


def save_setting(name, value):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps({**load_settings(), name: value}) + "\n", encoding="utf-8")
    temporary.replace(path)


def bell_enabled():
    return load_settings().get("bell") is not False

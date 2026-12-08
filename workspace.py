from contextlib import suppress
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile


def state_directory(cwd):
    base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    project_id = hashlib.sha256(os.fsencode(cwd)).hexdigest()[:20]
    return base / "teamstream" / project_id


def atomic_json(path, value):
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix=".teamstream-", dir=path.parent, delete=False,
    )
    scratch = Path(handle.name)
    try:
        with handle:
            json.dump(value, handle, ensure_ascii=False)
            handle.write("\n")
        scratch.replace(path)
    finally:
        with suppress(FileNotFoundError):
            scratch.unlink()


class Workspace:
    def __init__(self, cwd, notebook=None, resume=False):
        if cwd is not None:
            self.directory = state_directory(cwd)
            self.latest = self.directory / "latest.json"
        self.data = {}
        self.resume = resume is not False
        if self.resume:
            if resume is None:
                if not self.latest.is_file():
                    raise ValueError(f"この作業先に再開できるメモがありません: {cwd}")
                resume = Path(json.loads(self.latest.read_text(encoding="utf-8"))["notebook"])
            self.notebook = resume.expanduser().resolve()
            self.data = json.loads(self.metadata.read_text(encoding="utf-8"))
            saved = Path(self.data["cwd"])
            if cwd is not None and saved != cwd:
                raise ValueError(f"このメモの作業先は {saved} です")
            self.cwd = saved
            self.directory = state_directory(self.cwd)
            self.latest = self.directory / "latest.json"
        else:
            self.cwd = cwd
            timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
            self.notebook = (notebook.expanduser().resolve() if notebook is not None
                             else self.directory / f"{timestamp}.md")
            self.data = {"cwd": str(cwd), "participants": {}, "share": False}

    @property
    def metadata(self):
        return self.notebook.with_name(self.notebook.name + ".teamstream.json")

    def begin(self, configuration, sharing, models=None):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.data["selected"] = [name for name, _, _ in configuration]
        for name, adapter, _ in configuration:
            entry = self.data["participants"].setdefault(name, {"type": adapter.provider})
            if models and name in models:
                entry["requested_model"] = models[name]
        self.data["share"] = sharing
        self.save()
        atomic_json(self.latest, {"notebook": str(self.notebook)})

    def save(self):
        atomic_json(self.metadata, self.data)

    def remember(self, name, field, value):
        if not isinstance(value, str) or not value or "\0" in value:
            return
        entry = self.data["participants"][name]
        if entry.get(field) != value:
            entry[field] = value
            self.save()

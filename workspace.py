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


def notebook_metadata(notebook):
    return notebook.with_name(notebook.name + ".teamstream.json")


class Workspace:
    def __init__(self, cwd, notebook=None, resume=False):
        if cwd is not None:
            self.directory = state_directory(cwd)
            self.latest = self.directory / "latest.json"
        self.data = {}
        self.resume = resume is not False
        self.legacy = False
        if self.resume:
            if resume is None:
                resume = self.indexed_notebook(cwd)
            self.notebook = resume.expanduser().resolve()
            if self.metadata.is_file():
                self.data = json.loads(self.metadata.read_text(encoding="utf-8"))
            else:
                with self.notebook.open(encoding="utf-8") as handle:
                    if handle.readline().strip() != "# Teamstream 共有メモ":
                        raise ValueError(f"Teamstream の共有メモを指定してください: {self.notebook}")
                self.legacy = True
                self.data = {"cwd": str(cwd or Path.cwd().resolve()), "participants": {}, "share": False}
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
        return notebook_metadata(self.notebook)

    def indexed_notebook(self, cwd):
        try:
            note = Path(json.loads(self.latest.read_text(encoding="utf-8"))["notebook"])
            if note.is_file() and notebook_metadata(note).is_file():
                return note
        except (OSError, ValueError, KeyError, TypeError):
            pass
        metadata_files = sorted(self.directory.glob("*.md.teamstream.json"),
                                key=lambda path: path.stat().st_mtime, reverse=True)
        for metadata in metadata_files:
            note = metadata.with_name(metadata.name.removesuffix(".teamstream.json"))
            if note.is_file():
                return note
        raise ValueError(f"この作業先に再開できるメモがありません: {cwd}\n"
                         "保存場所が分かっている場合は --resume にメモのフルパスを指定してください。")

    def begin(self, configuration, sharing, models=None):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        providers = {name: adapter.provider for name, adapter, _ in configuration}
        self.set_roster(providers, providers, models, share=sharing)
        atomic_json(self.latest, {"notebook": str(self.notebook)})

    def set_roster(self, selected, providers=None, models=None, **settings):
        participants = self.data["participants"].copy()
        for name, provider in (providers or {}).items():
            entry = participants.get(name, {"type": provider}).copy()
            if models and name in models:
                entry["requested_model"] = models[name]
            participants[name] = entry
        updated = {**self.data, **settings, "participants": participants, "selected": list(selected)}
        atomic_json(self.metadata, updated)
        self.data = updated

    def save(self):
        atomic_json(self.metadata, self.data)

    def remember(self, name, field, value):
        if not isinstance(value, str) or not value or "\0" in value:
            return
        entry = self.data["participants"][name]
        if entry.get(field) != value:
            entry[field] = value
            self.save()

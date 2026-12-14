from contextlib import suppress
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile

from i18n import language, tr


TEAM_RULES_NAME = "TEAMSTREAM.md"
TEAM_RULES_MAX_BYTES = 6_000
TEMPLATES = {"ja": "TEAMSTREAM.example.md", "en": "TEAMSTREAM.example.en.md", "zh": "TEAMSTREAM.example.zh.md"}


def read_team_rules(path):
    try:
        source = path.resolve(strict=True)
    except FileNotFoundError:
        return ""
    if not source.is_relative_to(path.parent.resolve()) or not source.is_file():
        raise ValueError(tr("作業先のフォルダ内にある通常のファイルを使ってください"))
    with source.open("rb") as handle:
        data = handle.read(TEAM_RULES_MAX_BYTES + 1)
    if len(data) > TEAM_RULES_MAX_BYTES:
        raise ValueError(tr("UTF-8 で {0:,} バイト以内にまとめてください", TEAM_RULES_MAX_BYTES))
    return data.decode("utf-8").strip()


def init_team_rules(path):
    template = Path(__file__).with_name(TEMPLATES[language()]).read_text(encoding="utf-8")
    with path.open("x", encoding="utf-8") as handle:
        handle.write(template)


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
                        raise ValueError(tr("Teamstream の共有メモを指定してください: {0}", self.notebook))
                self.legacy = True
                self.data = {"cwd": str(cwd or Path.cwd().resolve()), "participants": {}, "share": False}
            saved = Path(self.data["cwd"])
            if cwd is not None and saved != cwd:
                raise ValueError(tr("このメモの作業先は {0} です", saved))
            self.cwd = saved
            self.directory = state_directory(self.cwd)
            self.latest = self.directory / "latest.json"
        else:
            self.cwd = cwd
            timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
            self.notebook = (notebook.expanduser().resolve() if notebook is not None
                             else self.directory / f"{timestamp}.md")
            self.data = {"cwd": str(cwd), "participants": {}, "share": True}
            # A new conversation goes on with the permission modes and efforts of the previous one.
            with suppress(OSError, ValueError, KeyError, TypeError):
                previous = notebook_metadata(self.indexed_notebook(cwd))
                self.data["preferences"] = json.loads(previous.read_text(encoding="utf-8"))["preferences"]

    @property
    def metadata(self):
        return notebook_metadata(self.notebook)

    @staticmethod
    def title_for(notebook):
        with suppress(OSError, ValueError, AttributeError):
            title = json.loads(notebook_metadata(notebook).read_text(encoding="utf-8")).get("title")
            if isinstance(title, str) and title.isprintable():
                return title[:80]
        return ""

    def rename(self, title):
        if not title.isprintable() or len(title) > 80:
            raise ValueError(tr("会話名は1〜80文字の1行で指定してください"))
        updated = {**self.data, "title": title}
        atomic_json(self.metadata, updated)
        self.data = updated

    def indexed_notebook(self, cwd):
        try:
            note = Path(json.loads(self.latest.read_text(encoding="utf-8"))["notebook"])
            if note.is_file() and notebook_metadata(note).is_file():
                return note
        except (OSError, ValueError, KeyError, TypeError):
            pass
        for note in self.resume_notebooks():
            if notebook_metadata(note).is_file():
                return note
        raise ValueError(tr("この作業先に再開できるメモがありません: {0}\n保存場所が分かっている場合は --resume にメモのフルパスを指定してください。", cwd))

    def resume_notebooks(self):
        indexed = [self.latest, *self.directory.glob("external-*.json")]
        paths = {path.with_name(path.name.removesuffix(".teamstream.json"))
                 for path in self.directory.glob("*.md.teamstream.json")}
        for pointer in indexed:
            with suppress(OSError, ValueError, KeyError, TypeError):
                paths.add(Path(json.loads(pointer.read_text(encoding="utf-8"))["notebook"]))
        if hasattr(self, "notebook"):
            paths.add(self.notebook)
        available = []
        for path in paths:
            with suppress(OSError):
                if path.is_file():
                    available.append((path.stat().st_mtime_ns, str(path), path))
        return [path for _, _, path in sorted(available, reverse=True)]

    def begin(self, configuration, sharing, models=None):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        providers = {name: adapter.provider for name, adapter, _ in configuration}
        self.save_acp_launches({name: command for name, adapter, command in configuration if adapter.provider == "acp"})
        self.set_roster(providers, providers, models, share=sharing)
        if self.notebook.parent != self.directory:
            identifier = hashlib.sha256(os.fsencode(self.notebook)).hexdigest()[:20]
            atomic_json(self.directory / f"external-{identifier}.json", {"notebook": str(self.notebook)})
        atomic_json(self.latest, {"notebook": str(self.notebook)})

    @property
    def acp_launch_path(self):
        identifier = hashlib.sha256(os.fsencode(self.notebook)).hexdigest()[:20]
        return self.directory / f"acp-{identifier}.json"

    def acp_launches(self):
        # Only the local startup state supplies executable arguments on resume.
        with suppress(OSError, ValueError):
            data = json.loads(self.acp_launch_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {name: argv for name, argv in data.items()
                        if isinstance(argv, list) and argv and argv[0]
                        and all(isinstance(arg, str) and "\0" not in arg for arg in argv)}
        return {}

    def save_acp_launches(self, commands):
        if commands:
            atomic_json(self.acp_launch_path, {**self.acp_launches(), **commands})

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

    def preferences(self, name, provider):
        """The permission mode and effort the user chose for an AI. They also outlast its absence."""
        saved = self.data.get("preferences")
        entry = saved.get(name) if isinstance(saved, dict) else None
        return entry if isinstance(entry, dict) and entry.get("type") == provider else {}

    def prefer(self, name, provider, field, value):
        """Keep a choice, or drop it with None."""
        entry = self.preferences(name, provider)
        if entry.get(field) == value:
            return
        updated = {"type": provider, **entry, field: value}
        if value is None:
            del updated[field]
        saved = self.data.get("preferences")
        self.data["preferences"] = {**(saved if isinstance(saved, dict) else {}), name: updated}
        self.save()

    def forget(self, name, *fields):
        entry = self.data["participants"][name]
        if any([entry.pop(field, None) is not None for field in fields]):
            self.save()

    def remember(self, name, field, value):
        if not isinstance(value, str) or not value or "\0" in value:
            return
        entry = self.data["participants"][name]
        if entry.get(field) != value:
            entry[field] = value
            self.save()

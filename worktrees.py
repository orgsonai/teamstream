"""A copy of the project for one request, so that its AI may change the same files as the others.

The copy is a Git worktree that starts with the current state of the files, uncommitted changes included. Afterwards its
changes are merged into the project. Files that both sides changed in the same place are sorted out in the copy, so
the project never holds a conflict.
"""
from contextlib import suppress
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil

from undo import Snapshot, Undo
from workspace import atomic_json


CONFLICT_START = re.compile(rb"^<{7} ", re.MULTILINE)
CONFLICT_END = re.compile(rb"^>{7} ", re.MULTILINE)
IDENTITY = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "teamstream"), ("EMAIL", "teamstream@localhost"))}


@dataclass
class Merge:
    done: list[str] = field(default_factory=list)
    # What could not be brought over: changed in the project at this moment, ignored there, or very large.
    kept: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


class Worktree:
    def __init__(self, project, folder, number):
        self.project = project
        self.number = number
        self.path = folder / str(number)
        self.record = folder / f"{number}.json"
        self.data = {}
        # Both sides keep their objects in the repository, because the copy has to outlive this session.
        self.main = Undo(project, private=False)
        self.copy = None

    @property
    def cwd(self):
        return self.path / self.data["prefix"]

    def open(self):
        self.copy = Undo(self.cwd, private=False)

    @classmethod
    async def create(cls, project, folder, author, request):
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        number = next(n for n in range(1, 1000) if not (folder / str(n)).exists() and not (folder / f"{n}.json").exists())
        tree = cls(project, folder, number)
        # Taken before anything is awaited, so that two requests never get the same number.
        atomic_json(tree.record, {})
        try:
            state = await tree.main.snapshot()
            base = await tree.commit(state)
            prefix = (await tree.main.git("rev-parse", "--show-prefix", index=None)).decode().strip("\n")
            tree.data = {"project": str(project), "prefix": prefix, "base": base, "author": author, "request": request,
                         "conflicts": []}
            tree.save()
            # Hooks of the project are made for the folder of the user.
            await tree.main.git("-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(tree.path), base, index=None)
            tree.cwd.mkdir(parents=True, exist_ok=True)
            tree.open()
        except BaseException:
            await tree.remove()
            raise
        return tree

    @classmethod
    def load(cls, project, folder):
        """The copies that are left for this project, by number."""
        found = {}
        for record in folder.glob("*.json"):
            with suppress(OSError, ValueError, KeyError, TypeError):
                tree = cls(project, folder, int(record.stem))
                data = json.loads(record.read_text(encoding="utf-8"))
                if data["project"] == str(project) and tree.path.is_dir() and all(
                        isinstance(data[key], str) for key in ("prefix", "base", "author", "request")):
                    tree.data = data
                    tree.open()
                    found[tree.number] = tree
        return dict(sorted(found.items()))

    def save(self):
        atomic_json(self.record, self.data)

    async def commit(self, state):
        parent = ["-p", state.head] if state.head else []
        return (await self.main.git("commit-tree", state.tree, *parent, "-m", "teamstream", index=None,
                                    extra=IDENTITY)).decode().strip()

    async def changed(self):
        """Whether there is anything in the copy that the project does not have."""
        state = await self.copy.snapshot()
        return bool(state.unrecorded or await self.copy.changes(Snapshot(self.data["base"], ""), state))

    def unresolved(self):
        """The files that still have marks of a conflict."""
        found = []
        for name in self.data["conflicts"]:
            with suppress(OSError):
                data = (self.path / name).read_bytes()
                if CONFLICT_START.search(data) and CONFLICT_END.search(data):
                    found.append(name)
        return self.shown(found)

    def shown(self, names):
        """Names from the top of the repository as the AI sees them from its folder."""
        return [os.path.relpath(self.path / name, self.cwd) for name in names]

    async def merge(self):
        """Bring the changes into the project. With conflicts, only the copy changes: it then holds both sides.

        Nobody may work in the project meanwhile.
        """
        theirs, ours = await self.copy.snapshot(), await self.main.snapshot()
        # Git names the files relative to where it runs, so it runs at the top.
        output = await self.main.git("-C", str(self.path), "merge-tree", "--write-tree", "-z", "--name-only", f"--merge-base={self.data['base']}",
                                     ours.tree, theirs.tree, success=(0, 1))
        tree, *names = output.decode("utf-8", errors="surrogateescape").split("\0")
        conflicts = names[:names.index("")] if "" in names else []
        merged = Snapshot(tree, ours.head)
        if not conflicts:
            done, kept = await self.main.move(ours, merged, (theirs,))
            return Merge(done, sorted({*kept, *theirs.unrecorded}))
        base = await self.commit(ours)
        _, kept = await self.copy.move(theirs, merged, (theirs,))
        if kept:
            raise ValueError(", ".join(kept))
        # The state of the project is the new starting point, and the conflicts are among the changes to it.
        await self.copy.git("reset", "-q", "--mixed", base, index=None)
        self.data.update(base=base, conflicts=conflicts)
        self.save()
        return Merge(conflicts=self.shown(conflicts))

    async def close(self):
        await self.main.close()
        if self.copy is not None:
            await self.copy.close()

    async def remove(self):
        with suppress(OSError, TimeoutError, ValueError):
            await self.main.git("worktree", "remove", "--force", "--force", str(self.path), index=None)
        if self.path.exists():
            shutil.rmtree(self.path, ignore_errors=True)
            with suppress(OSError, TimeoutError, ValueError):
                await self.main.git("worktree", "prune", index=None)
        self.record.unlink(missing_ok=True)
        await self.close()

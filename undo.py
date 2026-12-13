"""What the files looked like before and after each request, to take the changes of one request back.

The snapshots are Git trees. Their index and their objects live in a folder of this session, so the repository of the
project is only read. Commits, branches and the staging area stay as they are: only files are written.
"""
import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import tempfile

from i18n import tr


TIME_LIMIT = 30
# A new file above this size, such as a model or a video, is not copied for every request.
LARGE_FILE = 20_000_000
MAX_SPANS = 50
PATCH_LIMIT = 48_000
SUBMODULE = "160000"


@dataclass(frozen=True)
class Snapshot:
    tree: str
    head: str
    # Files and folders that are not in the tree although they may exist: ignored, very large, or another repository.
    left_out: frozenset[str] = frozenset()
    # Those among them that Git does not ignore.
    unrecorded: tuple[str, ...] = ()

    def covers(self, path):
        return path not in self.left_out and not any(
            f"{parent}/" in self.left_out for parent in (path, *map(str, Path(path).parents)))


@dataclass
class Span:
    """The time from the start of a request until nobody worked any more. Requests that overlap share one."""
    before: Snapshot
    requests: list[str] = field(default_factory=list)
    after: Snapshot | None = None


@dataclass(frozen=True)
class Change:
    path: str
    old_mode: str
    new_mode: str
    status: str


class Undo:
    def __init__(self, cwd, *, private=True):
        self.cwd = cwd
        # Whether the objects stay out of the repository. They are gone with the session then.
        self.private = private
        self.folder = None
        self.objects = None
        self.lock = asyncio.Lock()
        self.running = 0
        self.span = None
        self.spans = []
        self.undone = []
        self.problem = ""
        self.tasks = set()

    async def begin(self, request=""):
        """Note the state of the files before work starts. Returns what end() needs, because either may be left out."""
        await self.settled()
        async with self.lock:
            if self.span is None:
                try:
                    self.span = Span(await self.snapshot())
                    self.problem = ""
                except (OSError, TimeoutError, ValueError) as error:
                    self.problem = str(error) or tr("Git から応答がありません")
                    return None
            if request:
                self.span.requests.append(request)
            self.running += 1
            return self.span

    def end(self, span):
        if span is None:
            return
        self.running -= 1
        if not self.running:
            task = asyncio.create_task(self.finish())
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def settled(self):
        """Wait until the state after the last work is noted. It may not even have started yet."""
        if self.tasks:
            await asyncio.wait(tuple(self.tasks))

    async def finish(self):
        async with self.lock:
            # Work that started before this took the lock belongs to the same span.
            if self.running or self.span is None:
                return
            span, self.span = self.span, None
            try:
                span.after = await self.snapshot()
            except (OSError, TimeoutError, ValueError) as error:
                self.problem = str(error) or tr("Git から応答がありません")
                return
            if span.after.tree != span.before.tree:
                self.spans = [*self.spans, span][-MAX_SPANS:]
                self.undone.clear()

    async def close(self):
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)

    async def git(self, *args, index="index", data=None, success=(0,), extra=None):
        """Run Git with an index of our own, or with the one of the repository if index is None."""
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", **(extra or {})}
        if self.objects is not None and index is not None:
            env["GIT_INDEX_FILE"] = str(self.folder / index)
            if self.private:
                env.update(GIT_OBJECT_DIRECTORY=str(self.folder / "objects"),
                           GIT_ALTERNATE_OBJECT_DIRECTORIES=str(self.objects))
        process = await asyncio.create_subprocess_exec(
            "git", "--no-pager", "--literal-pathspecs", "-c", "core.fsmonitor=false", "-c", "core.safecrlf=false", *args,
            cwd=self.cwd, env=env, stdin=asyncio.subprocess.DEVNULL if data is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            output, errors = await asyncio.wait_for(process.communicate(data), TIME_LIMIT)
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if process.returncode not in success:
            raise ValueError(errors.decode("utf-8", errors="replace").strip() or tr("Git 終了コード {0}", process.returncode))
        return output

    async def names(self, *args):
        output = await self.git("ls-files", "-z", "--others", "--exclude-standard", *args, "--", ".")
        return [os.fsdecode(name) for name in output.split(b"\0") if name]

    async def snapshot(self):
        self.objects = None
        lines = os.fsdecode(await self.git("rev-parse", "--git-path", "index", "--git-path", "objects")).splitlines()
        index, objects = (self.cwd / line for line in lines)
        head = (await self.git("rev-parse", "--verify", "--quiet", "HEAD", success=(0, 1))).decode().strip()
        if self.folder is None:
            self.folder = Path(tempfile.mkdtemp(prefix="teamstream-undo-", dir="/tmp"))
            (self.folder / "objects").mkdir()
        self.objects = objects.resolve()
        copy = self.folder / "index"
        try:
            shutil.copyfile(index, copy)
        except FileNotFoundError:
            copy.unlink(missing_ok=True)
        # Git refuses a path without any file that it knows.
        if await self.git("ls-files", "-z", "--", "."):
            await self.git("add", "-u", "--", ".")
        left_out = set(await self.names("--ignored", "--directory"))
        added, unrecorded = [], []
        for name in await self.names():
            path = self.cwd / name
            try:
                usable = not name.endswith("/") and (path.is_symlink() or path.is_file() and path.stat().st_size <= LARGE_FILE)
            except OSError:
                usable = False
            if usable:
                added.append(os.fsencode(name) + b"\0")
            else:
                left_out.add(name)
                unrecorded.append(name)
        await self.git("update-index", "--add", "--remove", "-z", "--stdin", data=b"".join(added))
        tree = (await self.git("write-tree")).decode().strip()
        return Snapshot(tree, head, frozenset(left_out), tuple(unrecorded))

    async def changes(self, before, after):
        output = await self.git("diff-tree", "-r", "-z", "--no-renames", "--relative", before.tree, after.tree)
        parts = output.split(b"\0")
        found = []
        for details, path in zip(parts[::2], parts[1::2]):
            old_mode, new_mode, _, _, status = details.decode().lstrip(":").split()
            found.append(Change(os.fsdecode(path), old_mode, new_mode, status))
        return found

    async def describe(self, span):
        """The changed files of a span and its patch."""
        async with self.lock:
            patch = await self.git("diff-tree", "-r", "-p", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv",
                                   "--relative", span.before.tree, span.after.tree)
            return await self.changes(span.before, span.after), patch[:PATCH_LIMIT].decode("utf-8", errors="replace")

    async def undo(self):
        async with self.lock:
            span = self.spans[-1]
            done, kept = await self.move(span.after, span.before, (span.before, span.after))
            if done or not kept:
                self.spans.pop()
                self.undone.append((span, frozenset(done)))
            return span, done, kept

    async def redo(self):
        async with self.lock:
            span, paths = self.undone[-1]
            done, kept = await self.move(span.before, span.after, (span.before, span.after), paths)
            if done or not kept:
                self.undone.pop()
                self.spans.append(span)
            return span, done, kept

    async def move(self, source, target, snapshots, only=None):
        """Bring the files that still are as in source to their state in target. Returns what moved and what did not.

        A file that somebody changed afterwards is never touched.
        """
        current = await self.snapshot()
        snapshots = (*snapshots, current)
        changes = [change for change in await self.changes(source, target) if only is None or change.path in only]
        touched = {change.path for change in await self.changes(source, current)}
        differs = {change.path for change in await self.changes(target, current)}
        removed, written, kept = [], [], []
        for change in changes:
            path = change.path
            if SUBMODULE in (change.old_mode, change.new_mode) or not all(shot.covers(path) for shot in snapshots):
                kept.append(path)
            elif path not in differs:
                continue
            elif path in touched:
                kept.append(path)
            else:
                (removed if change.status == "D" else written).append(path)
        for path in removed:
            file = self.cwd / path
            file.unlink(missing_ok=True)
            for parent in file.parents:
                if parent == self.cwd:
                    break
                try:
                    parent.rmdir()
                except OSError:
                    break
        # Git would remove whatever is in the way, also files that nobody has seen yet.
        blocked = {path for path in written if self.blocked(path)}
        written = [path for path in written if path not in blocked]
        kept.extend(sorted(blocked))
        if written:
            await self.git("read-tree", target.tree, index="restore")
            await self.git("checkout-index", "-f", "-z", "--stdin", index="restore",
                           data=b"".join(os.fsencode(path) + b"\0" for path in written))
        return sorted([*removed, *written]), kept

    def blocked(self, path):
        file = self.cwd / path
        if file.is_dir() and not file.is_symlink():
            return True
        for parent in file.parents:
            if parent == self.cwd:
                return False
            if parent.is_symlink() or parent.exists() and not parent.is_dir():
                return True
        return False

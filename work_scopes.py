import asyncio
from dataclasses import dataclass
from pathlib import Path

from i18n import tr


@dataclass(frozen=True)
class WorkScope:
    paths: tuple[Path, ...] = ()
    read_only: bool = False

    def conflicts(self, other):
        if self.read_only and other.read_only:
            return False
        if not self.paths or not other.paths:
            return True
        return any(left.is_relative_to(right) or right.is_relative_to(left)
                   for left in self.paths for right in other.paths)

    @classmethod
    def from_paths(cls, cwd, paths, *, read_only):
        root = cwd.resolve()
        resolved = tuple(dict.fromkeys((root / path).resolve() for path in paths))
        if any(not path.is_relative_to(root) for path in resolved):
            raise ValueError(tr("担当パスは作業先の中から指定してください"))
        return cls(resolved, read_only)

    def prompt(self, cwd):
        if self.read_only:
            text = "この分担は読み取り専用です。ファイルや Git の状態を変更しないでください。"
        else:
            text = "ほかのAIと並行作業中です。書き込みは担当パスに限り、範囲外の変更は利用者に確認してください。"
        if self.paths:
            text += "\n担当パス " + "、".join(str(path.relative_to(cwd.resolve())) for path in self.paths)
        return text


class WorkGate:
    def __init__(self):
        self.running = {}
        self.paused = {}
        self.waiting = {}
        self.changed = asyncio.Event()

    def locked(self):
        return bool(self.running)

    def notify(self):
        event, self.changed = self.changed, asyncio.Event()
        event.set()

    async def acquire(self, scope, still_needed, forced=lambda: False):
        ticket = object()
        self.waiting[ticket] = scope
        try:
            while still_needed():
                earlier = []
                for key, pending in self.waiting.items():
                    if key is ticket:
                        break
                    earlier.append(pending)
                if forced() or not any(scope.conflicts(other) for other in (*self.running.values(), *earlier)):
                    self.running[ticket] = scope
                    return ticket
                await self.changed.wait()
            return None
        finally:
            del self.waiting[ticket]
            self.notify()

    def pause(self, ticket):
        """Let other work start while this turn waits for the user."""
        if ticket in self.running:
            self.paused[ticket] = self.running.pop(ticket)
            self.notify()

    def resume(self, ticket):
        if ticket in self.paused:
            self.running[ticket] = self.paused.pop(ticket)

    def release(self, ticket):
        self.running.pop(ticket, None)
        self.paused.pop(ticket, None)
        self.notify()

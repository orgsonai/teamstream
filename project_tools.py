"""Local helpers for the input line: project file names and commands the user runs directly."""
import asyncio
from contextlib import suppress
import os
import signal

from i18n import tr


MAX_FILES = 20_000
SKIPPED_FOLDERS = {".git", "node_modules", "__pycache__", ".venv", "target", "build"}
MAX_SHELL_OUTPUT = 30_000


def walk_files(root):
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(name for name in folders if name not in SKIPPED_FOLDERS)
        prefix = os.path.relpath(folder, root)
        found.extend(name if prefix == "." else f"{prefix}/{name}" for name in sorted(names))
        if len(found) >= MAX_FILES:
            break
    return found[:MAX_FILES]


async def project_files(root):
    """Files of the project without the ones Git ignores. Names with spaces cannot be typed after @."""
    paths = None
    with suppress(OSError):
        process = await asyncio.create_subprocess_exec(
            "git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            output, _ = await process.communicate()
        except asyncio.CancelledError:
            with suppress(ProcessLookupError):
                process.kill()
            raise
        if process.returncode == 0:
            paths = [os.fsdecode(path) for path in output.split(b"\0") if path][:MAX_FILES]
    if paths is None:
        paths = await asyncio.to_thread(walk_files, root)
    return tuple(path for path in dict.fromkeys(paths) if path.isprintable() and not any(c.isspace() for c in path))


async def run_shell(command, cwd):
    """Run a command the user typed. Returns its exit code and combined output."""
    process = await asyncio.create_subprocess_exec(
        os.environ.get("SHELL") or "/bin/sh", "-c", command, cwd=cwd, start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    head, tail, total = bytearray(), bytearray(), 0
    half = MAX_SHELL_OUTPUT // 2
    try:
        while chunk := await process.stdout.read(65_536):
            total += len(chunk)
            room = half - len(head)
            head += chunk[:max(0, room)]
            tail += chunk[max(0, room):]
            del tail[:-half]
        await process.wait()
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()
    omitted = total - len(head) - len(tail)
    middle = tr("\n… {0:,} バイト省略 …\n", omitted).encode() if omitted else b""
    return process.returncode, (bytes(head) + middle + bytes(tail)).decode("utf-8", errors="replace").rstrip()

import asyncio
from contextlib import suppress
import os


DIFF_LIMIT = 48_000


async def git_output(cwd, args, *, limit=DIFF_LIMIT, success=(0,)):
    process = await asyncio.create_subprocess_exec(
        "git", "--no-pager", "--literal-pathspecs", "-c", "core.quotepath=false", "-c", "core.fsmonitor=false", *args,
        cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    try:
        try:
            data = await asyncio.wait_for(process.stdout.readexactly(limit + 1), 15)
        except asyncio.IncompleteReadError as end:
            data = end.partial
            code = await process.wait()
            if code not in success:
                raise ValueError(data.decode("utf-8", errors="replace").strip() or f"Git 終了コード {code}")
            return code, data, False
        return None, data[:limit], True
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
        await process.communicate()


async def working_diff(cwd, path="."):
    head, _, _ = await git_output(cwd, ["rev-parse", "--verify", "--quiet", "HEAD"], success=(0, 1))
    options = ["diff", "--no-color", "--no-ext-diff", "--no-textconv"]
    ranges = [("未コミットの差分", ["HEAD"])] if head == 0 else [
        ("ステージ済みの差分", ["--cached"]), ("未ステージの差分", []),
    ]
    sections = []
    for title, target in ranges:
        _, patch, truncated = await git_output(cwd, [*options, *target, "--", path])
        if patch:
            sections.append(f"{title}\n{patch.decode('utf-8', errors='replace').rstrip()}")
        if truncated:
            sections.append("差分が長いため途中まで表示しました。/diff パス で絞り込めます")
    _, names, truncated = await git_output(cwd, ["ls-files", "--others", "--exclude-standard", "-z", "--", path])
    if names:
        files = names.decode("utf-8", errors="replace").split("\0")[:-1]
        sections.append("未追跡ファイル\n" + "\n".join(name.replace("\n", "\\n") for name in files))
        if truncated:
            sections.append("未追跡ファイル一覧は途中まで表示しました")
    return "\n\n".join(sections) or "作業先に未コミットの変更はありません"

"""Tell whether a newer release is out, and update a git clone of Teamstream to it."""
import asyncio
import json
import re
import urllib.request
from pathlib import Path

from git_changes import git_output
from i18n import tr


LATEST = "https://api.github.com/repos/orgsonai/teamstream/releases/latest"
HOME = Path(__file__).resolve().parent
TAG = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def version_key(tag):
    found = TAG.fullmatch(tag.strip())
    return tuple(map(int, found.groups())) if found else None


def is_newer(tag, current):
    latest, now = version_key(tag), version_key(current)
    return latest is not None and now is not None and latest > now


def fetch_latest(timeout=5):
    """The tag of the latest release, such as v1.0.1."""
    request = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": "teamstream"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        tag = str(json.load(response).get("tag_name", ""))
    if version_key(tag) is None:
        raise ValueError(tr("最新版の版数を読めません: {0}", tag or "-"))
    return tag


async def latest_release():
    return await asyncio.to_thread(fetch_latest)


async def update_to(tag):
    """Move this clone forward to the release, without touching changes of one's own."""
    if not (HOME / ".git").exists():
        raise ValueError(tr("git clone した Teamstream ではないため、自動では更新できません。{0} から取得してください",
                            "https://github.com/orgsonai/teamstream/releases"))
    await git_output(HOME, ["fetch", "--quiet", "--tags"])
    _, output, _ = await git_output(HOME, ["merge", "--ff-only", f"{tag}^{{commit}}"])
    return output.decode("utf-8", errors="replace").strip()

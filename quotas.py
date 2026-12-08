import asyncio
import json
import math


WINDOWS = {"five_hour": "5h", "weekly": "週", "seven_day": "週"}


def percent(value, multiplier=1):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        scaled = value * multiplier
        if 0 <= scaled <= 100:
            return scaled
    return None


def codex_quota(payload):
    by_id = payload.get("rateLimitsByLimitId") or {}
    snapshot = by_id.get("codex") or payload.get("rateLimits") or {}
    if snapshot.get("limitId") not in {None, "codex"}:
        return {}
    quota = {}
    for part in ("primary", "secondary"):
        item = snapshot.get(part) or {}
        label = {300: "5h", 10080: "週"}.get(item.get("windowDurationMins"))
        used = percent(item.get("usedPercent"))
        if label and used is not None:
            quota[label] = used
    return quota


def claude_quota(info):
    quota = {}
    windows = info.get("unifiedWindows") or {}
    for name, label in (("five_hour", "5h"), ("seven_day", "週")):
        item = (windows.get(name) or {}) if isinstance(windows, dict) else {}
        used = percent(item.get("utilization"), 100)
        if used is not None:
            quota[label] = used
    label = WINDOWS.get(info.get("rateLimitType"))
    used = percent(info.get("utilization"), 100)
    if label and used is not None:
        quota[label] = used
    return quota


def agy_quota(groups, model):
    if not model:
        return {}
    model = model.casefold()
    groups = [group for group in groups if isinstance(group, dict)]
    quota = {}
    for group in groups:
        group_name = group.get("name", "").casefold()
        if not any(family in model and family in group_name for family in ("gemini", "claude", "gpt")):
            continue
        for item in group.get("buckets", []):
            identifier = item.get("id", "").casefold()
            window = item.get("window", "").casefold()
            label = WINDOWS.get(window)
            if window in {"five-hour", "5h", "5_hour"} or "five-hour" in identifier or "5h" in identifier:
                label = "5h"
            remaining = percent(item.get("remaining_fraction"), 100)
            if label and remaining is not None:
                quota[label] = 100 - remaining
    return quota


async def agy_groups(executable, cwd):
    process = await asyncio.create_subprocess_exec(
        executable, "usage", "--json", cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), 15)
        if process.returncode:
            return []
        return json.loads(stdout).get("command", {}).get("data", {}).get("groups") or []
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()

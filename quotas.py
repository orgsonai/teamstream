import asyncio
import json
import math
import re


# From this share on, work that goes on by itself moves to another AI. What is left of a week lasts longer.
HANDOVER_AT = {"5h": 90, "週": 98}
# The color of a window on the screen from each share on: red, orange and green.
USAGE_STYLES = ((90, "1;38;5;196"), (70, "38;5;208"), (0, "38;5;71"))
WINDOW_SECONDS = {"5h": 5 * 3600, "週": 7 * 24 * 3600}
# A busy server ("rate limited, try again") or a full context is not a used up allowance.
LIMIT_REACHED = re.compile(
    r"hit your .{0,40}limit|(?:usage|session|weekly|5-hour|opus|sonnet|haiku|fable) limit (?:reached|exceeded)|"
    r"reached your .{0,20}usage limit|out of .{0,12}usage|quota.{0,20}(?:exceeded|exhausted|reached)|"
    r"(?:exceeded|exhausted) .{0,30}quota|RESOURCE_EXHAUSTED", re.IGNORECASE)
WINDOWS = {"five_hour": "5h", "weekly": "週", "seven_day": "週"}


def percent(value, multiplier=1):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        scaled = value * multiplier
        if 0 <= scaled <= 100:
            return scaled
    return None


def limit_reached(text):
    return LIMIT_REACHED.search(text) is not None


def epoch(value):
    return value if type(value) in {int, float} and value > 0 else None


def codex_resets(payload):
    """When the windows start again, in seconds since the epoch."""
    snapshot = (payload.get("rateLimitsByLimitId") or {}).get("codex") or payload.get("rateLimits") or {}
    items = [snapshot.get(part) or {} for part in ("primary", "secondary")]
    found = {{300: "5h", 10080: "週"}.get(item.get("windowDurationMins")): epoch(item.get("resetsAt")) for item in items}
    return {label: when for label, when in found.items() if label and when}


def claude_resets(info):
    windows = info.get("unifiedWindows")
    windows = windows if isinstance(windows, dict) else {}
    found = {WINDOWS.get(info.get("rateLimitType")): epoch(info.get("resetsAt"))}
    for name in ("five_hour", "seven_day"):
        found[WINDOWS[name]] = epoch((windows.get(name) or {}).get("resetsAt")) or found.get(WINDOWS[name])
    return {label: when for label, when in found.items() if label and when}


def claude_share(value):
    """Usage can run past the end of a window, which still counts as all of it."""
    return percent(min(value, 1) if type(value) in {int, float} else value, 100)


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
        used = claude_share(item.get("utilization"))
        if used is not None:
            quota[label] = used
    label = WINDOWS.get(info.get("rateLimitType"))
    used = claude_share(info.get("utilization"))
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

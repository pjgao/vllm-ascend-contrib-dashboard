"""读取指定快照的 Git 提交及 numstat。"""

import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path

from .areas import Areas
from .config import ROOT, TZ, atomic

BOT = re.compile(r"\[bot\]$|bot@|vl+m+-ascend-ci|github-actions|dependabot", re.I)
PR = re.compile(r"\(#(\d+)\)")


def git(path: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", path, *args]).decode("utf8", "replace")


def collect(cfg: dict, start: date, end: date, rev: str = "HEAD") -> list[dict]:
    """一次 git log 完成窗口内提交扫描，以 NUL 分隔特殊文件名。"""
    rules = Areas(cfg)
    since = datetime.combine(start, time.min, TZ)
    until = datetime.combine(end, time.max, TZ)
    data = git(
        cfg["path"],
        "log",
        rev,
        f"--since={since.isoformat()}",
        f"--until={until.isoformat()}",
        "--numstat",
        "--no-renames",
        "-z",
        "--format=%x00@@|%H|%an|%ae|%ci|%s",
    )
    result = []
    current = None
    for record in data.split("\0"):
        if record.startswith("@@|"):
            _, sha, name, email, stamp, subject = record.split("|", 5)
            current = None
            if BOT.search(name) or BOT.search(email) or BOT.search(email.split("@")[0]):
                continue
            numbers = PR.findall(subject)
            current = dict(
                sha=sha,
                author_name=name,
                author_email=email,
                subject=subject,
                date=datetime.fromisoformat(stamp).astimezone(TZ).date().isoformat(),
                pr=int(numbers[-1]) if numbers else None,
                files=[],
                add=0,
                votes=Counter(),
            )
            current["del"] = 0
            result.append(current)
        elif current is not None and record.strip():
            add, removed, path = record.lstrip("\n").split("\t", 2)
            a, d = (0, 0) if add == "-" else (int(add), int(removed))
            area, module, excluded, test, doc = rules.classify(path)
            current["files"].append((path, a, d, area, module, excluded, test, doc))
            if not excluded:
                current["add"] += a
                current["del"] += d
                current["votes"][area] += 1
    for c in result:
        votes = c.pop("votes")
        c["area"] = max(rules.order or ["other"], key=lambda k: votes[k]) if votes else None
    return result


def cached_collect(cfg: dict, start: date, end: date, rev: str) -> list[dict]:
    """快进时只扫描新增历史；变更分类规则、扩大窗口或改写历史时重扫。"""
    path = ROOT / ".cache" / "commits.json"
    fields = ("areas", "exclude_paths", "test_path_patterns", "doc_path_patterns")
    rules = {key: cfg.get(key) for key in fields}
    signature = hashlib.sha256(
        Path(__file__).read_bytes()
        + Path(__file__).with_name("areas.py").read_bytes()
        + json.dumps(rules, sort_keys=True).encode()
    ).hexdigest()
    try:
        cache = json.loads(path.read_text())
        valid = (
            cache["path"] == str(cfg["path"])
            and cache["rules"] == signature
            and cache["start"] <= start.isoformat()
            and cache["end"] == end.isoformat()
        )
        if valid and cache["head"] == rev:
            return [c for c in cache["commits"] if c["date"] >= start.isoformat()]
        fast_forward = (
            valid
            and subprocess.run(
                ["git", "-C", cfg["path"], "merge-base", "--is-ancestor", cache["head"], rev],
                capture_output=True,
            ).returncode
            == 0
        )
    except (OSError, ValueError, KeyError, TypeError):
        fast_forward = False
    if fast_forward:
        previous = [c for c in cache["commits"] if c["date"] >= start.isoformat()]
        fresh = collect(cfg, start, end, cache["head"] + ".." + rev)
        commits = list({c["sha"]: c for c in previous + fresh}.values())
    else:
        commits = collect(cfg, start, end, rev)
    commits.sort(key=lambda c: (c["date"], c["sha"]), reverse=True)
    atomic(
        path,
        dict(
            path=str(cfg["path"]),
            start=start.isoformat(),
            end=end.isoformat(),
            rules=signature,
            head=rev,
            commits=commits,
        ),
    )
    return commits

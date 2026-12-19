"""计算团队在公司全仓提交中的占比（总体与分领域）。

两边都用**主干 git 提交**做分子分母，避免"PR 数 / 提交数"混着比：
- 分母：窗口内默认分支的全部非机器人提交；
- 分子：其中作者能归到名单成员的提交；
- 领域：按改动文件路径分类（同一套 areas 规则），一个提交按其改动文件的众数归一个领域。

作者归属同时用两条线索：roster 的别名/noreply 邮箱，以及"提交标题里的 PR 号属于谁"。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date


def email_logins(cfg: dict, commits: list, pr_owner: dict) -> dict:
    """邮箱 → 成员的 GitHub 登录名。"""
    from .identity import assign

    ids, _unknown = assign(commits, cfg["members"])
    mapping = {}
    for login, records in ids.items():
        for r in records:
            if r.get("email"):
                mapping[r["email"].lower()] = login
    # PR 号反推：提交标题里的 (#N) 属于谁，就把这个邮箱记到谁名下
    for c in commits:
        email = (c.get("author_email") or "").lower()
        owner = pr_owner.get(c.get("pr"))
        if email and owner and email not in mapping:
            mapping[email] = owner
    mapping.pop("", None)
    return mapping


def compute(cfg: dict, commits: list, pr_owner: dict, starts: list[date]) -> dict:
    n = len(starts)
    mapping = email_logins(cfg, commits, pr_owner)
    areas = [k for k in cfg.get("areas", {})]
    index = {s.isoformat(): i for i, s in enumerate(starts)}

    def week_of(day: str) -> int | None:
        try:
            return (date.fromisoformat(day) - starts[0]).days // 7
        except ValueError:
            return None

    total = Counter()
    team = Counter()
    total_w = {a: [0] * n for a in areas}
    team_w = {a: [0] * n for a in areas}
    for c in commits:
        area = c.get("area") or "other"
        if area not in total_w:
            area = "other"
        total[area] += 1
        w = week_of(c["date"])
        if w is not None and 0 <= w < n:
            total_w[area][w] += 1
        if c.get("author_email", "").lower() in mapping:
            team[area] += 1
            if w is not None and 0 <= w < n:
                team_w[area][w] += 1

    rows = []
    for key in areas:
        rule = cfg["areas"][key]
        rows.append(dict(
            id=key,
            label=rule.get("label", key),
            team=team[key],
            total=total[key],
            ratio=team[key] / total[key] if total[key] else 0.0,
            team_weekly=team_w[key],
            total_weekly=total_w[key],
        ))
    team_total = sum(team.values())
    all_total = sum(total.values())
    return dict(
        team_commits=team_total,
        total_commits=all_total,
        ratio=team_total / all_total if all_total else 0.0,
        matched_authors=len(mapping),
        areas=rows,
    )

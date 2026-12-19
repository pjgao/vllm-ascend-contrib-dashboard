"""交付健康度（P0）：返工率、评审等待与覆盖率、在途 WIP。

数据来源：
- `sync`：每人 PR 列表（createdAt / mergedAt / state / title / additions…）
- `reviews`：每人 PR 的评审记录（评审人、评审时间、结论）
- roster：判断一条评审是不是"团队内评审"

产出的 `pm` 块同时服务团队视图（交付健康度页）与成员详情（评审画像）。
"""

from __future__ import annotations

import re
from datetime import date, datetime
from statistics import median

# 机器人 / 自动评审（会秒回，不能算"人"的等待时间）
BOT = re.compile(r"\[bot\]$|bot$|^gemini-code-assist|^github-actions|^dependabot|^codecov|^vllm-ascend-ci", re.I)


def is_human(login: str | None) -> bool:
    return bool(login) and not BOT.search(login)


def _days(later: str | None, earlier: str | None) -> float | None:
    if not later or not earlier:
        return None
    a = datetime.fromisoformat(later.replace("Z", "+00:00"))
    b = datetime.fromisoformat(earlier.replace("Z", "+00:00"))
    return round((a - b).total_seconds() / 86400, 2)


def compute(cfg: dict, sync: dict, reviews: dict, today: date) -> dict:
    roster = {m["github"].lower(): m["github"] for m in cfg["members"]}
    sizes_all: list[int] = []
    review_load: dict[str, int] = {}
    out_members: dict[str, dict] = {}
    open_rows: list[dict] = []
    all_wait: list[float] = []
    all_team_wait: list[float] = []
    merged_total = reviewed_total = human_total = revert_total = 0

    for m in cfg["members"]:
        login = m["github"]
        row = (sync.get("members") or {}).get(login) or {}
        rev = (reviews or {}).get(login) or {}
        until = m.get("until")
        prs = [
            p for p in (row.get("prs") or [])
            if p.get("createdAt") and not (until and p["createdAt"][:10] >= until)
        ]
        merged = [p for p in prs if p.get("mergedAt")]
        waits, team_waits, team_reviewed, human_reviewed, reverts = [], [], 0, 0, 0
        sizes = [int((p.get("additions") or 0) + (p.get("deletions") or 0)) for p in merged]
        for p in merged:
            info = rev.get(str(p["number"])) or {}
            rows = info.get("reviews") or []
            humans = [
                r for r in rows
                if is_human(r.get("login")) and (r.get("login") or "").lower() in roster
            ]
            human_any = [r for r in rows if is_human(r.get("login"))]
            if humans:
                team_reviewed += 1
            if human_any:
                human_reviewed += 1
            if info.get("created_at"):
                if human_any:
                    wait = _days(min(r["at"] for r in human_any if r.get("at")), info["created_at"])
                    if wait is not None:
                        waits.append(wait)
                if humans:
                    t_wait = _days(min(r["at"] for r in humans if r.get("at")), info["created_at"])
                    if t_wait is not None:
                        team_waits.append(t_wait)
            if "revert" in (p.get("title") or "").lower():
                reverts += 1
        opens = [
            p for p in prs
            if not p.get("mergedAt") and str(p.get("state", "")).upper() == "OPEN"
        ]
        ages = [(_days(today.isoformat() + "T00:00:00+00:00", p["createdAt"]) or 0) for p in opens]
        for p, age in zip(opens, ages):
            open_rows.append(dict(
                login=login, name=m["name"], number=p["number"],
                title=(p.get("title") or "")[:80], created_at=p["createdAt"][:10],
                age_days=round(age, 0), url=p.get("url") or "",
            ))
        out_members[login] = dict(
            merged=len(merged),
            team_reviewed=team_reviewed,
            human_reviewed=human_reviewed,
            team_review_wait_days=round(median(team_waits), 2) if team_waits else None,
            unreviewed=len(merged) - team_reviewed,
            review_coverage=round(team_reviewed / len(merged), 3) if merged else None,
            review_wait_days=round(median(waits), 2) if waits else None,
            revert_pr=reverts,
            revert_rate=round(reverts / len(merged), 3) if merged else None,
            open_prs=len(opens),
            open_oldest_days=round(max(ages), 0) if ages else 0,
            pr_median_size=int(median(sizes)) if sizes else None,
            pr_p90_size=sorted(sizes)[int(len(sizes) * 0.9)] if sizes else None,
            small_ratio=round(sum(1 for x in sizes if x <= 100) / len(sizes), 3) if sizes else None,
            huge_pr=sum(1 for x in sizes if x > 1000),
            
        )
        sizes_all += sizes
        review_load[login] = int((row.get("reviews_given") or 0))
        all_wait += waits
        all_team_wait += team_waits
        merged_total += len(merged)
        human_total += human_reviewed
        reviewed_total += team_reviewed
        revert_total += reverts

    open_rows.sort(key=lambda r: -r["age_days"])
    ages_all = [r["age_days"] for r in open_rows]
    buckets = dict(
        le100=sum(1 for x in sizes_all if x <= 100),
        b100_400=sum(1 for x in sizes_all if 100 < x <= 400),
        b400_1000=sum(1 for x in sizes_all if 400 < x <= 1000),
        gt1000=sum(1 for x in sizes_all if x > 1000),
    )
    loads = sorted(review_load.values(), reverse=True)
    total_reviews = sum(loads) or 1
    hhi = round(sum((v / total_reviews) ** 2 for v in loads), 3)
    return dict(
        pr_size=dict(
            median=int(median(sizes_all)) if sizes_all else 0,
            p90=sorted(sizes_all)[int(len(sizes_all) * 0.9)] if sizes_all else 0,
            buckets=buckets,
            gt1000_ratio=round(buckets["gt1000"] / len(sizes_all), 3) if sizes_all else 0.0,
        ),
        review_load=dict(
            total=sum(loads),
            hhi=hhi,
            top1_share=round(loads[0] / total_reviews, 3) if loads else 0.0,
            top5_share=round(sum(loads[:5]) / total_reviews, 3) if loads else 0.0,
            by_member=review_load,
        ),
        review_coverage=round(reviewed_total / merged_total, 3) if merged_total else 0.0,
        reviewed_prs=reviewed_total,
        merged_prs=merged_total,
        review_wait_days=round(median(all_wait), 2) if all_wait else None,
        team_review_wait_days=round(median(all_team_wait), 2) if all_team_wait else None,
        human_review_coverage=round(human_total / merged_total, 3) if merged_total else 0.0,
        human_reviewed_prs=human_total,
        revert_pr=revert_total,
        revert_rate=round(revert_total / merged_total, 3) if merged_total else 0.0,
        open_prs=len(open_rows),
        open_median_days=round(median(ages_all), 0) if ages_all else 0,
        open_oldest_days=round(max(ages_all), 0) if ages_all else 0,
        open_list=open_rows[:60],
        members=out_members,
    )

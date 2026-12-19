"""按配置封顶、归一化并保留各分项贡献。"""

from collections import Counter, defaultdict
from math import log1p
from statistics import mean, pstdev

from .config import COMPONENTS

LABEL = dict(
    merged_pr="合并 PR 数",
    coauthored_pr="其中联署 PR 数",
    backport_pr="发布分支回合 PR",
    commits="提交数",
    pr_loc="PR 代码量",
    module_breadth="覆盖模块数",
    tests_docs="测试与文档改动",
    reviewed_pr="评审 PR 数",
    review_comments="评审意见数",
    active_weeks="活跃周占比",
    loc_add="新增行",
    loc_del="删除行",
    net_loc="净增行",
    active_days="活跃天数",
    tests="测试改动",
    docs="文档改动",
)
FORMULAS = dict(
    module_breadth="窗口内去重的前两级路径数",
    tests_docs="命中测试或文档的文件改动次数",
    reviewed_pr="窗口内评审过的不同 PR 数",
    coauthored_pr="本人不是发起者、但在 PR 提交里署名的合并 PR 数",
    backport_pr="合并进发布分支、主干没有对应提交的 PR（回合/backport）",
    review_comments="提交的非空评审正文和行内评审意见数",
    active_weeks="活跃周数 ÷ 窗口周数",
    loc_add="非排除文件新增行之和",
    loc_del="非排除文件删除行之和",
    net_loc="新增行 − 删除行",
    active_days="有提交、合并或评审的不同日期数",
    tests="测试路径文件改动次数",
    docs="文档路径文件改动次数",
)


def caps(cfg: dict) -> dict:
    return dict(commits_per_day=20, prs_per_day=8, loc_per_week=5000, loc_transform="log1p") | cfg.get(
        "caps", {}
    )


def inputs(cfg: dict, cs: list, prs: list, metrics: dict, modules: dict, n: int) -> dict:
    cap = caps(cfg)
    by_week = Counter()
    for p in prs:
        by_week[p["merged_at_week"]] += p["add"] + p["del"]
    loc = [min(v, cap["loc_per_week"]) for v in by_week.values()]
    return dict(
        commits=sum(min(v, cap["commits_per_day"]) for v in Counter(c["date"] for c in cs).values()),
        merged_pr=sum(min(v, cap["prs_per_day"]) for v in Counter(p["merged_at"] for p in prs).values()),
        pr_loc=sum(log1p(v) if cap["loc_transform"] == "log1p" else v for v in loc),
        module_breadth=len(modules),
        tests_docs=sum(f[6] or f[7] for c in cs for f in c["files"]),
        reviewed_pr=metrics["reviewed_pr"],
        review_comments=metrics["review_comments"],
        active_weeks=metrics["active_weeks"] / n,
    )


def scores(cfg: dict, members: list) -> None:
    """在同一比较范围内使用线性插值分位数。"""
    norm = cfg.get("normalization", {})
    cohorts = defaultdict(list)
    for m in members:
        cohorts[m["group"]["id"] if norm.get("cohort") == "group" else "team"].append(m)
        m["score"] = dict(total=0.0, components={})
    for cohort in cohorts.values():
        for key, default in COMPONENTS.items():
            weight = cfg.get("score", {}).get("components", {}).get(key, {}).get("weight", default)
            values = sorted(m["_raw"][key] for m in cohort if m["_raw"][key] is not None)
            if values:
                pos = (len(values) - 1) * norm.get("p90_percentile", 0.9)
                hi = values[int(pos)] + (pos % 1) * (
                    values[min(int(pos) + 1, len(values) - 1)] - values[int(pos)]
                )
                low = values[0]
                # 分位数退化为 0 时（多数人没有该项活动）改用最大值，避免整列被压成 0
                if hi <= low:
                    hi = values[-1]
            for m in cohort:
                raw = m["_raw"][key]
                val = None
                if raw is not None:
                    val = (min(raw, hi) - low) * 100 / (hi - low) if hi > low else 0.0
                    if norm.get("method") == "none":
                        val = raw
                    if norm.get("method") == "zscore":
                        sd = pstdev(values)
                        val = (raw - mean(values)) / sd if sd else 0.0
                contrib = None if val is None else val * weight
                m["score"]["total"] += contrib or 0
                m["score"]["components"][key] = dict(
                    raw=raw,
                    norm=None if val is None else round(val, 2),
                    weight=weight,
                    contrib=None if val is None else round(contrib, 2),
                )
        for m in cohort:
            del m["_raw"]
            m["score"]["total"] = round(m["score"]["total"], 1)


def dictionary(cfg: dict) -> list:
    c = caps(cfg)
    formulas = FORMULAS | {
        "merged_pr": f"按 PR 号去重（含联署）；评分按日已封顶 {c['prs_per_day']} 个",
        "commits": f"按提交计数；评分按日已封顶 {c['commits_per_day']} 个",
        "pr_loc": f"按周汇总 PR 增删行，已封顶 {c['loc_per_week']} 行，再应用 {c['loc_transform']} 后求和",
    }
    return [
        dict(
            key=k,
            label=v,
            formula=formulas[k],
            note="评分列展示处理后的输入值" if k in COMPONENTS else "原始统计",
        )
        for k, v in LABEL.items()
    ]

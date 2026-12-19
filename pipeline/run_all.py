"""采集、归并并原子发布本地看板数据。

两种数据源：
1. `gh` 已登录（默认）：以 GitHub 为准 —— 覆盖开放中的 PR、评审、以及本地 clone 缺失的历史；
2. `--no-github` 或 gh 不可用：只用本地 clone 的 git 历史（离线可跑，但看不到未合入的工作）。
"""

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import re

from pipeline import aggregate, ghsync, github, pm as pm_mod, share as share_mod
from pipeline.config import ROOT, TZ, atomic, load, window
from pipeline.gitcollect import cached_collect, git
from pipeline.identity import assign


def quality(cfg: dict, cs: list, members_view: list, unknown: list, warnings: list,
            share: float | None = None, repo_total: int | None = None) -> dict:
    """两个口径：

    - identity_coverage：名单成员中"有活动记录（提交或合并 PR）"的比例，衡量身份映射健康度；
    - team_commit_share：名单成员提交数 / 全仓提交数，衡量团队在这个社区仓库里的占比。
      本仓库以社区外部贡献为主，占比天然很低，不能当成"覆盖率不足"。
    """
    total_members = len(cfg["members"]) or 1
    pushes = [c for c in cs if c.get("kind", "commit") == "commit"]
    with_activity = sum(
        1 for m in members_view
        if m["metrics"]["commits"] > 0
        or m["metrics"]["merged_pr"] > 0
        or (m["metrics"]["reviewed_pr"] or 0) > 0
        or (m.get("search_counts", {}).get("opened") or 0) > 0
    )
    assigned = sum(1 for c in pushes if c.get("login"))
    return dict(
        identity_coverage=with_activity / total_members,
        team_commit_share=share if share is not None else assigned / (len(pushes) or 1),
        repo_commits=repo_total,
        members_with_commits=with_activity,
        threshold=cfg.get("data_quality", {}).get("min_identity_coverage", 0.75),
        warnings=warnings,
        unassigned_authors=unknown,
    )


def try_gh(cfg: dict, since: str, verbose: bool) -> dict | None:
    """取 GitHub 数据；网络失败时退回磁盘缓存，缓存也没有就返回 None。"""
    if not ghsync.authed():
        print("gh 未登录，回落到本地 git 数据（评审指标不可得）", file=sys.stderr)
        return None
    try:
        return ghsync.fetch(cfg, since, verbose=verbose)
    except (RuntimeError, OSError, ValueError) as e:
        print(f"GitHub 同步中断：{e}", file=sys.stderr)
        cached = ghsync.cached(since)
        if cached:
            print(f"改用本地缓存（{len(cached['members'])} 人）", file=sys.stderr)
        return cached


def branch_prs(cfg: dict, since: str) -> dict:
    """主干（HEAD）与所有分支上出现过的 PR 号，用于区分"合并"与"回合"。"""
    def collect(extra: list) -> set:
        text = git(cfg["path"], "log", *extra, f"--since={since}", "--format=%s")
        found = set()
        for line in text.splitlines():
            nums = re.findall(r"\(#(\d+)\)", line)
            if nums:
                found.add(int(nums[-1]))
        return found

    return dict(main=collect([]), all=collect(["--all"]))


def identity_from_gh(cfg: dict) -> dict:
    """在线模式下登录名即身份，不再需要别名推断。"""
    return {
        m["github"]: [dict(name=m["github"], email="", matched_by="github", confidence=1.0)]
        for m in cfg["members"]
    }


def build(args: argparse.Namespace) -> dict:
    start_time = time.monotonic()
    cfg = load(args.repo)
    target = args.out.resolve()
    if target.is_relative_to(cfg["path"]):
        raise ValueError("输出路径位于只读源仓库内，请修改 --out")
    now = datetime.now(TZ)
    starts = window(args.weeks, now.date())
    since = starts[0].isoformat()
    sha, stamp = git(cfg["path"], "show", "-s", "--format=%H%n%cI", "HEAD").splitlines()

    if args.cache_only:
        ghsync.set_cache_only(True)
    team = None if args.no_github else try_gh(cfg, since, args.verbose)
    if team and team.get("members"):
        coauthors = {}
        if args.coauthors:
            try:
                coauthors = ghsync.fetch_coauthors(cfg, since, refresh=args.refresh_coauthors,
                                                   verbose=args.verbose)
            except (RuntimeError, OSError, ValueError) as e:
                print(f"联署信息获取失败，本次不计联署：{e}", file=sys.stderr)
        texts = {}
        if args.texts:
            try:
                texts = ghsync.fetch_texts(cfg, since, refresh=args.refresh_texts, verbose=args.verbose)
            except (RuntimeError, OSError, ValueError) as e:
                print(f"PR 文本获取失败，方向判定退回文件路径：{e}", file=sys.stderr)
        cs, _pulls, api = ghsync.build(cfg, team, coauthors, texts)
        ids, unknown = identity_from_gh(cfg), []
        repo_total = team.get("repo_commits")
        pushes = [c for c in cs if c.get("kind", "commit") == "commit"]
        share = (len(pushes) / repo_total) if repo_total else None
        branches = branch_prs(cfg, since)
        git_commits = cached_collect(cfg, starts[0], now.date(), sha)
        pr_owner = {
            p["number"]: m["github"]
            for m in cfg["members"]
            for p in (team["members"].get(m["github"], {}).get("prs") or [])
        }
        share_block = share_mod.compute(cfg, git_commits, pr_owner, starts)
        try:
            review_rows = ghsync.fetch_reviews(cfg, since, verbose=args.verbose)
        except (RuntimeError, OSError, ValueError) as e:
            print(f"评审记录获取失败，交付健康度部分留空：{e}", file=sys.stderr)
            review_rows = {}
        pm_block = pm_mod.compute(cfg, team, review_rows, now.date())
        extra = dict(source_mode="github", repo_total=repo_total, synced_at=team.get("fetched_at"),
                     share=share, coauthors=bool(coauthors), branches=branches,
                     share_block=share_block, pm_block=pm_block)
        warnings = ["数据来自 GitHub API（含开放中的 PR）；评审为 PR 级计数，无周维度"]
        if texts:
            warnings.append(f"方向判定综合了 PR 标题/描述/提交标题与代码文件（{len(texts)} 人的 PR 文本）")
        if coauthors:
            warned = sum(1 for v in coauthors.values() if v)
            warnings.append(f"已合并 PR 的联合作者计入署名者（{warned} 人有联署记录）；行数按署名人数均分")
        else:
            warnings.append("本次未采集联合作者（--no-coauthors 或获取失败）")
        if not repo_total:
            warnings.append("未能取得全仓提交总数，团队占比按本团队内部计算")
    else:
        cs = cached_collect(cfg, starts[0], now.date(), sha)
        ids, unknown = assign(cs, cfg["members"])
        api = github.collect(cfg, since, True)
        if not args.no_github:
            api = github.collect(cfg, since, False)
        share_block = share_mod.compute(cfg, cs, {}, starts)
        extra = dict(source_mode="git+github" if api.get("authed") else "git",
                     repo_total=None, synced_at=None, share=None, coauthors=False,
                     branches=None, share_block=share_block)
        warnings = list(api.get("warnings", []))

    if args.verbose:
        print(
            f"数据源 {extra['source_mode']}：{len(cs)} 条事件，"
            f"耗时 {time.monotonic() - start_time:.2f} 秒；开始汇总",
            file=sys.stderr,
        )

    # 只把"本地聚合"计入 elapsed_ms；网络同步（可能十几分钟）单独用 CLI 摘要报告
    local_start = time.monotonic()

    def publish(source: dict) -> dict:
        result = snapshot(cfg, starts, now, sha, stamp, cs, ids, unknown, source, extra, warnings)
        # 首次实测时间属于数据内容，同一内容在其他输出路径也保持一致。
        content = result["meta"].copy()
        content.pop("generated_at")
        signature = hashlib.sha256(
            json.dumps(result | {"meta": content}, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        cache_path = ROOT / ".cache" / "build_times.json"
        times = github.read_cache(cache_path.name)
        if signature not in times:
            times[signature] = round((time.monotonic() - local_start) * 1000)
            atomic(cache_path, times)
        result["meta"]["elapsed_ms"] = times[signature]
        atomic(target, result)
        return result

    d = publish(api)
    print(
        f"数据源 {d['meta']['source_mode']} · 事件 {len(cs)} · "
        f"身份匹配覆盖 {d['quality']['identity_coverage']:.2%} · "
        f"团队提交占比 {d['quality']['team_commit_share']:.2%} · "
        f"生成 {d['meta']['generated_at']} · 本次耗时 {time.monotonic() - start_time:.3f} 秒"
    )
    return d


def snapshot(
    cfg: dict,
    starts: list,
    now: datetime,
    sha: str,
    stamp: str,
    cs: list,
    ids: dict,
    unknown: list,
    api: dict,
    extra: dict,
    warnings: list,
) -> dict:
    """生成完整窗口及可在浏览器直接切换的短窗口。"""
    prs, reviews = aggregate.prepare(cfg, cs, api)
    d = aggregate.aggregate(cfg, cs, prs, reviews, ids, api, starts, now.date(),
                            branches=extra.get("branches"))
    d["quality"] = quality(cfg, cs, d["members"], unknown, warnings,
                           share=extra.get("share"), repo_total=extra.get("repo_total"))
    fixed = {m["github"]: m for m in d["members"]}
    windows = {}
    for n in (4, 12, 26, 52):
        if n >= len(starts):
            continue
        w = starts[-n:]
        subset = [c for c in cs if c["date"] >= w[0].isoformat()]
        _, unassigned = assign(subset, cfg["members"])
        view = aggregate.aggregate(cfg, subset, prs, reviews, ids, api, w, now.date(), fixed)
        # 身份映射健康度用整个窗口（52 周）来算，避免选 4 周窗口时
        # 把"最近没提交"误显示成"匹配失败"；团队占比则按所选窗口计算。
        pushes = [c for c in subset if c.get("kind", "commit") == "commit"]
        window_share = (len(pushes) / extra["repo_total"]) if extra.get("repo_total") else None
        view["quality"] = quality(cfg, cs, d["members"], unknown, warnings,
                                  share=window_share, repo_total=extra.get("repo_total"))
        windows[n] = view
    commits = [c for c in cs if c.get("kind", "commit") == "commit"]
    meta = dict(
        generated_at=now.isoformat(timespec="seconds"),
        repo=cfg["meta"]["repo"],
        repo_path=str(cfg["path"]),
        head_sha=sha[:7],
        head_date=datetime.fromisoformat(stamp).astimezone(TZ).date().isoformat(),
        window_weeks=len(starts),
        source_mode=extra["source_mode"],
        github_authed=bool(api.get("authed")),
        synced_at=extra.get("synced_at"),
        counts=dict(
            commits=len(commits),
            prs=sum(starts[0].isoformat() <= p["merged_at"] <= now.date().isoformat() for p in prs),
            unassigned_commits=max(0, (extra.get("repo_total") or len(commits)) - len(commits)),
        ),
        rolling_window_weeks=cfg.get("engagement", {}).get("rolling_window_weeks", 4),
        max_stale_hours=cfg.get("data_quality", {}).get("max_stale_hours", 30),
        windows=windows,
    )
    d["share"] = extra.get("share_block") or {}
    d["pm"] = extra.get("pm_block") or {}
    d["meta"] = meta
    return d


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo")
    parser.add_argument("--weeks", type=int, default=52)
    parser.add_argument("--no-github", action="store_true")
    parser.add_argument("--cache-only", action="store_true", help="只读本地缓存，不访问 GitHub")
    parser.add_argument("--no-coauthors", dest="coauthors", action="store_false",
                        help="跳过联合作者（Co-authored-by）归属")
    parser.add_argument("--refresh-coauthors", action="store_true", help="强制重取联合作者映射")
    parser.add_argument("--no-texts", dest="texts", action="store_false",
                        help="不取 PR 描述/提交标题（方向判定只用文件路径）")
    parser.add_argument("--refresh-texts", action="store_true", help="强制重取 PR 文本")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "web/data/dataset.json")
    try:
        build(parser.parse_args())
    except (ValueError, OSError) as e:
        parser.exit(2, f"采集失败：{e}\n")


if __name__ == "__main__":
    main()

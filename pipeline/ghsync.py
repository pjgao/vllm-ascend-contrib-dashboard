"""用 gh CLI 拉取团队成员的 PR / 评审 / 提交，并把它们组装成聚合层能直接消费的事件。

本地 clone 只包含已合入默认分支的提交，看不到开放中的 PR、评审和跨分支工作，
所以在线模式下以 GitHub 为准（提交频率仍用 commit search，保证日历热力是真实的推送节奏）。

用法：
    python3 -m pipeline.ghsync --limit 4          # 先取 4 个人试用
    python3 -m pipeline.ghsync --refresh          # 全量刷新（32 人约 4 分钟）
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import classify
from pipeline.areas import Areas
from pipeline.config import ROOT, TZ, atomic, load

CACHE = ROOT / ".cache" / "gh"
TTL_HOURS = 6
SEARCH_GAP = 2.2          # 认证后 search 配额 30 次/分钟
FILES_PER_PR = 30         # 每个 PR 取多少个改动文件做区域归类

PR_QUERY = """
query($q:String!,$after:String){
  search(query:$q,type:ISSUE,first:100,after:$after){
    issueCount pageInfo{hasNextPage endCursor}
    nodes{ ... on PullRequest{
      number title state createdAt mergedAt additions deletions url
      reviews(first:1){totalCount}
      files(first:%d){totalCount nodes{path}}
    }}
  }
}
""" % FILES_PER_PR

REVIEW_QUERY = """
query($q:String!,$after:String){
  search(query:$q,type:ISSUE,first:100,after:$after){
    nodes{ ... on PullRequest{
      number createdAt mergedAt state
      reviews(first:50){ totalCount nodes{ author{login} createdAt state } }
    }}
  }
}
"""

TEXT_QUERY = """
query($q:String!,$after:String){
  search(query:$q,type:ISSUE,first:100,after:$after){
    nodes{ ... on PullRequest{
      number createdAt
      body
      commits(first:20){ nodes{ commit{ messageHeadline } } }
    }}
  }
}
"""

COAUTHOR_QUERY = """
query($q:String!,$after:String){
  search(query:$q,type:ISSUE,first:100,after:$after){
    nodes{ ... on PullRequest{
      number createdAt
      commits(first:20){ nodes{ commit{ authors(first:5){ nodes{ name email user{login} } } } } }
    }}
  }
}
"""

_last_search = [0.0]
_force_cache = False


def set_cache_only(flag: bool = True) -> None:
    """只读磁盘缓存、不访问网络（离线/断网时用）。"""
    global _force_cache
    _force_cache = flag


def gh(args: list[str], body: dict | None = None) -> dict:
    """调用 gh，返回解析后的 JSON；失败时抛出带 stderr 的异常。"""
    proc = subprocess.run(
        ["gh", *args], input=json.dumps(body) if body else None,
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} 失败：{proc.stderr.strip()[:200]}")
    return json.loads(proc.stdout or "{}")


def search(payload: dict) -> dict:
    gap = SEARCH_GAP - (time.monotonic() - _last_search[0])
    if gap > 0:
        time.sleep(gap)
    _last_search[0] = time.monotonic()
    return gh(["api", "graphql", "--input", "-"], payload)


def authed() -> bool:
    try:
        proc = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, timeout=60)
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def pull_list(repo: str, login: str, since: str, until: str | None = None) -> list:
    """该成员在窗口内创建的全部 PR（含开放中），带改动文件与评审数。"""
    nodes, after, pages = [], None, 0
    while pages < 5:
        data = search({
            "query": PR_QUERY,
            "variables": {
                "q": f"repo:{repo} is:pr author:{login} created:>={since}",
                "after": after,
            },
        })
        block = data.get("data", {}).get("search") or {}
        nodes += block.get("nodes") or []
        pages += 1
        if not block.get("pageInfo", {}).get("hasNextPage"):
            break
        after = block["pageInfo"]["endCursor"]
    # 注意：GitHub 的 search 同时给两个 created: 限定会失效，所以截止日期在本地过滤
    if until:
        nodes = [n for n in nodes if (n.get("createdAt") or "")[:10] < until]
    return nodes


def review_count(repo: str, login: str, since: str, until: str | None = None) -> int:
    """该成员参与评审的 PR 数（只看窗口内创建的 PR）。"""
    data = search({
        "query": "query($q:String!){search(query:$q,type:ISSUE,first:1){issueCount}}",
        "variables": {"q": (
            f"repo:{repo} is:pr reviewed-by:{login} created:{since}..{_day_before(until)}"
            if until
            else f"repo:{repo} is:pr reviewed-by:{login} created:>={since}"
        )},
    })
    return int((data.get("data", {}).get("search") or {}).get("issueCount") or 0)


def commit_list(repo: str, login: str, since: str, until: str | None = None) -> list:
    """该成员 push 到默认分支的提交（作者日期在窗口内）。"""
    items, page = [], 1
    while page <= 10:
        data = gh([
            "api", "-X", "GET", "search/commits",
            "-f", f"q=repo:{repo} author:{login} author-date:>={since}",
            "-f", "per_page=100", "-f", f"page={page}",
        ])
        batch = data.get("items") or []
        items += batch
        if len(batch) < 100 or len(items) >= 1000:
            break
        page += 1
        time.sleep(SEARCH_GAP)
    # GitHub 的 search/commits 在 author: 指向不存在/已改名的账号时会静默忽略该限定，
    # 返回全仓提交（曾遇到 xigorithm 返回 6288 条）。必须按返回的 author.login 再过滤一次。
    owned = [
        i for i in items
        if ((i.get("author") or {}).get("login") or "").lower() == login.lower()
    ]
    rows = [
        dict(
            sha=i["sha"],
            date=(i["commit"]["author"]["date"] or i["commit"]["committer"]["date"])[:10],
            subject=(i["commit"]["message"] or "").splitlines()[0][:180],
        )
        for i in owned
    ]
    if until:
        rows = [r for r in rows if r["date"] < until]
    return rows


def coauthor_map(repo: str, login: str, since: str, until: str | None = None) -> dict:
    """该成员窗口内已合并 PR 的联合作者（除本人外）。

    取自每个 PR 前 20 个提交的作者与 Co-authored-by  trailers；只保留有 GitHub 账号的。
    """
    out, after, pages = {}, None, 0
    while pages < 5:
        data = search({
            "query": COAUTHOR_QUERY,
            "variables": {
                "q": f"repo:{repo} is:pr author:{login} created:>={since} is:merged",
                "after": after,
            },
        })
        block = data.get("data", {}).get("search") or {}
        for node in block.get("nodes") or []:
            names = set()
            for c in (node.get("commits") or {}).get("nodes") or []:
                for a in (c["commit"].get("authors") or {}).get("nodes") or []:
                    handle = ((a.get("user") or {}).get("login") or "").lower()
                    if handle and handle != login.lower():
                        names.add(handle)
            if names and not (until and (node.get("createdAt") or "")[:10] >= until):
                out[str(node["number"])] = sorted(names)
        pages += 1
        if not block.get("pageInfo", {}).get("hasNextPage"):
            break
        after = block["pageInfo"]["endCursor"]
    return out


def pr_texts(repo: str, login: str, since: str, until: str | None = None) -> dict:
    """PR 描述与提交标题，用于方向判定（标题/描述/提交信息比文件路径更能说明方向）。"""
    out, after, pages = {}, None, 0
    while pages < 5:
        data = search({
            "query": TEXT_QUERY,
            "variables": {"q": f"repo:{repo} is:pr author:{login} created:>={since}", "after": after},
        })
        block = data.get("data", {}).get("search") or {}
        for node in block.get("nodes") or []:
            if until and (node.get("createdAt") or "")[:10] >= until:
                continue
            headlines = [
                (c["commit"].get("messageHeadline") or "")
                for c in (node.get("commits") or {}).get("nodes") or []
            ]
            out[str(node["number"])] = dict(
                body=(node.get("body") or "")[:4000],
                subjects=headlines[:20],
            )
        pages += 1
        if not block.get("pageInfo", {}).get("hasNextPage"):
            break
        after = block["pageInfo"]["endCursor"]
    return out


def pr_reviews(repo: str, login: str, since: str, until: str | None = None) -> dict:
    """每个 PR 的评审记录（谁、何时、结论），用于评审等待时长与覆盖率。"""
    out, after, pages = {}, None, 0
    while pages < 5:
        data = search({
            "query": REVIEW_QUERY,
            "variables": {"q": f"repo:{repo} is:pr author:{login} created:>={since}", "after": after},
        })
        block = data.get("data", {}).get("search") or {}
        for node in block.get("nodes") or []:
            if until and (node.get("createdAt") or "")[:10] >= until:
                continue
            rows = (node.get("reviews") or {}).get("nodes") or []
            out[str(node["number"])] = dict(
                created_at=node.get("createdAt"),
                merged_at=node.get("mergedAt"),
                state=node.get("state"),
                reviews=[
                    dict(login=(r.get("author") or {}).get("login"),
                         at=r.get("createdAt"), state=r.get("state"))
                    for r in rows
                ],
            )
        pages += 1
        if not block.get("pageInfo", {}).get("hasNextPage"):
            break
        after = block["pageInfo"]["endCursor"]
    return out


def fetch_reviews(cfg: dict, since: str, refresh: bool = False, verbose: bool = True) -> dict:
    path = CACHE / "reviews.json"
    if not refresh and path.exists():
        cached_row = json.loads(path.read_text())
        if cached_row.get("since") == since and _fresh(cached_row.get("fetched_at", "")):
            return cached_row["members"]
    repo = cfg["meta"]["repo"]
    out = {}
    for n, m in enumerate(cfg["members"], 1):
        out[m["github"]] = pr_reviews(repo, m["github"], since, m.get("until"))
        if verbose:
            print(f"[评审 {n}/{len(cfg['members'])}] {m['github']}: {len(out[m['github']])} 个 PR", file=sys.stderr)
    CACHE.mkdir(parents=True, exist_ok=True)
    atomic(path, dict(since=since, fetched_at=datetime.now(TZ).isoformat(timespec="seconds"), members=out))
    return out


def fetch_texts(cfg: dict, since: str, refresh: bool = False, verbose: bool = True) -> dict:
    path = CACHE / "texts.json"
    if not refresh and path.exists():
        cached_row = json.loads(path.read_text())
        if cached_row.get("since") == since and _fresh(cached_row.get("fetched_at", "")):
            return cached_row["members"]
    repo = cfg["meta"]["repo"]
    out = {}
    for n, m in enumerate(cfg["members"], 1):
        out[m["github"]] = pr_texts(repo, m["github"], since, m.get("until"))
        if verbose:
            print(f"[文本 {n}/{len(cfg['members'])}] {m['github']}: {len(out[m['github']])} 个 PR", file=sys.stderr)
    CACHE.mkdir(parents=True, exist_ok=True)
    atomic(path, dict(since=since, fetched_at=datetime.now(TZ).isoformat(timespec="seconds"), members=out))
    return out


def fetch_coauthors(cfg: dict, since: str, refresh: bool = False, verbose: bool = True) -> dict:
    """联合作者映射：{login: {pr号: [联合作者 login]}}，单独缓存以便快速重跑。"""
    path = CACHE / "coauthors.json"
    if not refresh and path.exists():
        cached_row = json.loads(path.read_text())
        if cached_row.get("since") == since and _fresh(cached_row.get("fetched_at", "")):
            return cached_row["members"]
    repo = cfg["meta"]["repo"]
    out = {}
    for n, m in enumerate(cfg["members"], 1):
        login = m["github"]
        out[login] = coauthor_map(repo, login, since, m.get("until"))
        if verbose:
            hits = sum(len(v) for v in out[login].values())
            print(f"[联署 {n}/{len(cfg['members'])}] {login}: {len(out[login])} 个 PR、{hits} 位联合作者", file=sys.stderr)
    CACHE.mkdir(parents=True, exist_ok=True)
    atomic(path, dict(since=since, fetched_at=datetime.now(TZ).isoformat(timespec="seconds"), members=out))
    return out


def repo_commits(repo: str, since: str) -> int | None:
    """全仓窗口内提交数（团队占比的分母）。"""
    try:
        data = gh(["api", "-X", "GET", "search/commits",
                   "-f", f"q=repo:{repo} author-date:>={since}", "-f", "per_page=1"])
        return int(data.get("total_count") or 0)
    except (RuntimeError, ValueError, KeyError):
        return None


def fetch(cfg: dict, since: str, limit: int = 0, refresh: bool = False, verbose: bool = True) -> dict:
    repo = cfg["meta"]["repo"]
    members = cfg["members"][:limit] if limit else cfg["members"]
    out = {}
    for n, m in enumerate(members, 1):
        login = m["github"]
        path = CACHE / f"{login.lower()}.json"
        if not refresh and path.exists():
            cached = json.loads(path.read_text())
            if cached.get("since") == since and _fresh(cached.get("fetched_at", "")):
                out[login] = cached
                if verbose:
                    print(f"[{n}/{len(members)}] {login} 缓存命中", file=sys.stderr)
                continue
        until = m.get("until")
        row = dict(
            login=login, since=since, until=until,
            fetched_at=datetime.now(TZ).isoformat(timespec="seconds"),
            prs=pull_list(repo, login, since, until),
            reviews_given=review_count(repo, login, since, until),
            commits=commit_list(repo, login, since, until),
        )
        CACHE.mkdir(parents=True, exist_ok=True)
        atomic(path, row)
        out[login] = row
        if verbose:
            merged = sum(1 for p in row["prs"] if p.get("mergedAt"))
            print(
                f"[{n}/{len(members)}] {login}: PR {len(row['prs'])}（合并 {merged}）"
                f" 评审 {row['reviews_given']} 提交 {len(row['commits'])}",
                file=sys.stderr,
            )
    return dict(
        repo=repo, since=since, fetched_at=datetime.now(TZ).isoformat(timespec="seconds"),
        repo_commits=repo_commits(repo, since), members=out,
    )


def _day_before(day: str) -> str:
    """搜索区间语法用；把截止日（不含）换成前一天（含）。"""
    from datetime import date, timedelta

    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def _fresh(stamp: str) -> bool:
    if _force_cache:
        return True
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - when).total_seconds() < TTL_HOURS * 3600


def cached(since: str) -> dict | None:
    """读取已落盘的本地缓存，供 run_all 在离线时复用。"""
    if not CACHE.exists():
        return None
    rows = {}
    for path in sorted(CACHE.glob("*.json")):
        row = json.loads(path.read_text())
        if row.get("since") == since:
            rows[row["login"]] = row
    return dict(repo=None, since=since, members=rows) if rows else None


def build(cfg: dict, sync: dict, coauthors: dict | None = None,
          texts: dict | None = None) -> tuple[list, list, dict]:
    """把同步结果转成 (事件列表, PR 列表, api 视图)。

    - `kind=commit`：作者本人 push 到默认分支的提交，只贡献频率与日历；
    - `kind=pr`：作者本人的 PR 改动（未匹配到提交时单独成事件）；
    - `kind=coauthor`：联合作者的改动份额，算产出与区域，但不算 push 次数；
    - `kind=open`：尚未合入的 PR，只算投入活动。

    一个 PR 的行数会在作者与联合作者之间均分，团队总行数不会因此虚增；
    但 `merged_pr` 会计给每一位署名者（团队合计按 PR 号去重）。
    """
    coauthors = coauthors or {}
    texts = texts or {}
    areas = Areas(cfg)
    roster = {m["github"].lower(): m["github"] for m in cfg["members"]}
    all_events, all_pulls = [], []
    for m in cfg["members"]:
        login = m["github"]
        row = sync["members"].get(login) or {}
        mine = {str(k): v for k, v in (coauthors.get(login) or {}).items()}
        mine_texts = texts.get(login) or {}
        until = m.get("until")
        merged = {
            p["number"]: p for p in (row.get("prs") or [])
            if p.get("mergedAt") and not (until and (p.get("createdAt") or "")[:10] >= until)
        }
        attached = {}
        for c in row.get("commits") or []:
            pr_no = pr_number(c["subject"])
            event = dict(
                sha=c["sha"], subject=c["subject"], date=c["date"], kind="commit",
                author_name=login, author_email="", login=login,
                pr=pr_no, area=None, files=[], add=0, **{"del": 0},
            )
            if pr_no in merged:
                pull = merged[pr_no]
                parties = _contributors(login, pr_no, mine, roster)
                area = _pr_area(pull, areas, mine_texts.get(str(pr_no)))
                event.update(_share(_pull_payload(pull, areas, area), 0, len(parties)))
                event["eng"] = is_engineering(pull.get("title"))
                attached[pr_no] = True
            all_events.append(event)
        for number, pull in merged.items():
            parties = _contributors(login, number, mine, roster)
            area = _pr_area(pull, areas, mine_texts.get(str(number)))
            for i, who in enumerate(parties):
                if i == 0 and number in attached:
                    continue
                payload = _share(_pull_payload(pull, areas, area), i, len(parties))
                all_events.append(dict(
                    sha="", subject=pull["title"], date=pull["mergedAt"][:10],
                    kind="pr" if i == 0 else "coauthor",
                    author_name=who, author_email="", login=who,
                    pr=number, eng=is_engineering(pull.get("title")), **payload,
                ))
            all_pulls.append(dict(
                number=pull["number"], title=pull["title"], add=pull.get("additions") or 0,
                **{"del": pull.get("deletions") or 0},
                merged_at=pull["mergedAt"][:10], login=login, url=pull["url"],
                area=area, reviews=pull.get("reviews") or 0,
                contributors=parties,
            ))
        for p in row.get("prs") or []:
            if not p.get("mergedAt"):
                # 开放中的 PR 不计产出，但算作投入活动（否则"只提了 PR 还没合入"会被显示成零活动）
                all_events.append(dict(
                    sha="", subject=p["title"], date=(p.get("createdAt") or "")[:10],
                    kind="open", author_name=login, author_email="", login=login,
                    pr=p["number"], area=None, files=[], add=0, **{"del": 0},
                ))
    api = dict(authed=True,
               pulls=[dict(number=p["number"], merged_at=p["merged_at"], title=p["title"],
                           login=p["login"], add=p["add"], **{"del": p["del"]}, reviews=[],
                           contributors=p.get("contributors") or [p["login"]])
                      for p in all_pulls],
               reviews=[], warnings=[])
    api["search"] = {
        m["github"]: dict(opened=len(sync["members"].get(m["github"], {}).get("prs") or []),
                          reviewed=sync["members"].get(m["github"], {}).get("reviews_given"))
        for m in cfg["members"]
    }
    return all_events, all_pulls, api


def _contributors(login: str, number: int, mine: dict, roster: dict) -> list:
    """署名者：作者本人 + 名单内的联合作者（去重、保序）。"""
    parties = [login]
    for handle in mine.get(str(number)) or []:
        real = roster.get(handle.lower())
        if real and real != login and real not in parties:
            parties.append(real)
    return parties


def _share(payload: dict, index: int, total: int) -> dict:
    """把 PR 的行数按署名人数均分；余数给第一署名者，保证合计不变。"""
    if total <= 1:
        return payload

    def part(value: int) -> int:
        return value // total + (value % total if index == 0 else 0)

    return dict(
        area=payload["area"],
        add=part(payload["add"]),
        **{"del": part(payload["del"])},
        files=[(f[0], part(f[1]), part(f[2]), *f[3:]) for f in payload["files"]],
    )


def pr_number(subject: str) -> int | None:
    import re

    found = re.findall(r"\(#(\d+)\)", subject or "")
    return int(found[-1]) if found else None


def _paths(pull: dict) -> list[str]:
    return [n["path"] for n in ((pull.get("files") or {}).get("nodes") or [])]


ENG = __import__("re").compile(
    r"^\s*\[(ci|doc|docs|test|tests|misc|build|chore|style)\b|nightly|pipeline|workflow|"
    r"dockerfile|cmake|packaging|release[\s_-]?note|readme|代码规范|工程|流水线",
    __import__("re").I,
)


def is_engineering(title: str | None) -> bool:
    """标题像是 CI/文档/测试/构建/发布流程这类"工程能力"工作。"""
    return bool(title and ENG.search(title))


def _pr_area(pull: dict, areas: Areas, text: dict | None) -> str | None:
    """标题 + 描述 + 提交标题 + 代码文件的加权判定（见 pipeline/classify.py）。"""
    area, _detail = classify.pr_area(areas, pull, text)
    return area


def _majority_area(pull: dict, areas: Areas) -> str | None:
    hits = Counter(areas.classify(p)[0] for p in _paths(pull))
    hits.pop("other", None)
    if not hits:
        return "other" if _paths(pull) else None
    return max(hits.items(), key=lambda kv: (kv[1], -areas.order.index(kv[0])))[0]


def _pull_payload(pull: dict, areas: Areas, area: str | None = None) -> dict:
    """PR 的改动文件与行数；单文件行数未知时按文件数均摊，仅用于模块视角。"""
    paths = _paths(pull)
    total_add, total_del = pull.get("additions") or 0, pull.get("deletions") or 0
    share_a = round(total_add / len(paths)) if paths else 0
    share_d = round(total_del / len(paths)) if paths else 0
    files = []
    for path in paths:
        file_area, module, excluded, test, doc = areas.classify(path)
        files.append((path, share_a, share_d, file_area, module, excluded, test, doc))
    return dict(area=area if area is not None else _majority_area(pull, areas),
                add=total_add, **{"del": total_del}, files=files)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", default="2025-12-01")
    parser.add_argument("--limit", type=int, default=0, help="只取前 N 人，便于试跑")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    if not authed():
        parser.exit(2, "gh 未登录：先执行 gh auth login，或设置 GH_TOKEN\n")
    cfg = load()
    sync = fetch(cfg, args.since, args.limit, args.refresh)
    target = ROOT / ".cache" / "gh_sync.json"
    atomic(target, sync)
    print(f"已写入 {target}：{len(sync['members'])} 人")


if __name__ == "__main__":
    main()

"""按成员和窗口聚合真实提交、合并记录和评审。"""

from collections import Counter
from datetime import date, timedelta

from .score import dictionary, inputs, scores


def prepare(cfg: dict, commits: list, api: dict) -> tuple:
    """按 PR 编号合并本地与远程来源，优先采用 API 作者。"""
    pulls, reviews = {}, []
    loginmap = {m["github"].lower(): m["github"] for m in cfg["members"]}
    for c in sorted(commits, key=lambda c: (c["date"], c["sha"])):
        # 只有 push 事件能反推"已合并 PR"；开放中的 PR 事件只是活动记录
        if c["pr"] and c.get("kind", "commit") == "commit":
            p = pulls.setdefault(c["pr"], dict(number=c["pr"], title=c["subject"], add=0, **{"del": 0}))
            p.update(login=c["login"], area=c["area"], merged_at=c["date"])
            p["add"] += c["add"]
            p["del"] += c["del"]
    for p in api.get("pulls", []):
        key = p["number"]
        area = p.get("area") or pulls.get(key, {}).get("area")
        if p["merged_at"]:
            pulls[key] = dict(
                number=key,
                title=p["title"],
                area=area,
                contributors=p.get("contributors") or [p["login"]],
                login=loginmap.get(p["login"].lower()),
                merged_at=p["merged_at"],
                add=p["add"],
                **{"del": p["del"]},
            )
        else:
            pulls.pop(key, None)
        for r in p["reviews"]:
            login = loginmap.get(r["login"].lower())
            if login:
                reviews.append(dict(**r, member=login, number=key))
    for p in pulls.values():
        p["merged_at_week"] = date.fromisoformat(p["merged_at"]).isocalendar()[:2]
        p["url"] = f"https://github.com/{cfg['meta']['repo']}/pull/{p['number']}"
    return list(pulls.values()), reviews


MIN_SHARE = 0.2      # 次要方向：至少占 20% 且 ≥2 个 PR
MIN_PRS = 2
ENG_SHARE = 0.4      # CI/文档/测试类 PR 占比 ≥ 40% 视为工程能力


def groups_for(m: dict, counts: Counter, cfg: dict, eng: int = 0, total_prs: int = 0) -> tuple[list, dict]:
    """返回 (组成员列表, 主组)。

    一个人可以同时属于多个组：主方向之外，占比 ≥20% 且 PR 数 ≥2 的方向也会列上；
    CI/文档/测试类占比 ≥40% 时再加「工程能力」。人工配置优先。
    """
    public = dict(id="public", label=cfg["groups"].get("public", "公共"),
                  confidence=0.0, source="fallback")
    picked = [g for g in (m.get("groups") or []) if g in cfg["groups"]]
    if picked:
        rows = [dict(id=g, label=cfg["groups"][g], confidence=1.0, source="override") for g in picked]
        return rows, rows[0]

    denom = counts.total() or 1
    rows = []
    for key, n in counts.items():
        if key not in cfg["groups"] or key == "public":
            continue
        if n >= MIN_PRS and n / denom >= MIN_SHARE:
            rows.append(dict(id=key, label=cfg["groups"][key], confidence=n / denom, source="inferred"))
    if total_prs and eng / total_prs >= ENG_SHARE and "engineering" in cfg["groups"]:
        rows.append(dict(id="engineering", label=cfg["groups"]["engineering"],
                         confidence=eng / total_prs, source="inferred"))
    if not rows:
        return [public], public
    order = {k: i for i, k in enumerate(cfg.get("areas", {}))}
    rows.sort(key=lambda r: (-r["confidence"], order.get(r["id"], 99)))
    return rows[:3], rows[0]


def member(
    cfg: dict,
    m: dict,
    cs: list,
    prs: list,
    rs: list,
    records: list,
    starts: list,
    today: date,
    api: dict,
    search: dict,
    fixed: dict | None,
    branches: dict | None = None,
) -> dict:
    n = len(starts)
    pushes = [c for c in cs if c.get("kind", "commit") == "commit"]
    days = Counter(c["date"] for c in pushes)
    # 活动日期包含 push、合并、评审与"开放中的 PR"（只算投入，不算产出）
    dates = sorted({c["date"] for c in cs if c["date"]} | {p["merged_at"] for p in prs} | {r["date"] for r in rs})
    idx = lambda day: (date.fromisoformat(day) - starts[0]).days // 7

    def series(events: list) -> list:
        counter = Counter(idx(d) for d in events)
        return [counter[i] for i in range(n)]

    full = any(r["review"] for r in rs)
    reviews = sorted({(r["number"], idx(r["date"])) for r in rs if r["review"]})
    review_weeks = Counter(w for _, w in reviews)
    add_week, del_week, test_week, doc_week = [0] * n, [0] * n, [0] * n, [0] * n
    for c in cs:
        w = idx(c["date"])
        if 0 <= w < n:
            add_week[w] += c["add"]
            del_week[w] += c["del"]
            for f in c["files"]:
                test_week[w] += f[6]
                doc_week[w] += f[7]
    weekly = dict(
        commits=series(list(days.elements())),
        prs=series([p["merged_at"] for p in prs]),
        reviews=[review_weeks[i] if full else None for i in range(n)],
        active=[int(bool(v)) for v in series(dates)],
        loc_add=add_week,
        loc_del=del_week,
        tests=test_week,
        docs=doc_week,
    )
    eng_count = sum(1 for c in cs if c.get("eng"))
    modules, modloc, area = Counter(), Counter(), Counter()
    tests = docs = 0
    for c in cs:
        if c["area"]:
            area[c["area"]] += 1
        touched = set()
        for _, a, d, _, mod, excluded, test, doc in c["files"]:
            tests += test
            docs += doc
            if not excluded:
                touched.add(mod)
                modloc[mod] += a + d
        modules.update(touched)
    # 只在发布分支上出现过、主干没有的 PR（回合/backport）
    on_main = (branches or {}).get("main") or set()
    on_all = (branches or {}).get("all") or set()
    backport = sum(1 for p in prs if p["number"] in on_all and p["number"] not in on_main) if on_all else 0
    metrics = dict(
        merged_pr=len(prs),
        backport_pr=backport,
        eng_pr=eng_count,
        coauthored_pr=sum(1 for p in prs if p.get("login") != m["github"]),
        commits=len(pushes),
        loc_add=sum(c["add"] for c in cs),
        loc_del=sum(c["del"] for c in cs),
        tests=tests,
        docs=docs,
        reviewed_pr=len({r["number"] for r in rs if r["review"]}) if full else search.get("reviewed"),
        review_comments=sum(r["comments"] for r in rs) if full else None,
        active_days=len(dates),
        active_weeks=sum(weekly["active"]),
    )
    metrics["net_loc"] = metrics["loc_add"] - metrics["loc_del"]
    flags = []
    engagement = cfg.get("engagement", {})
    if dates:
        age = (today - date.fromisoformat(fixed["first_activity"] if fixed else dates[0])).days
        if age < 90:
            flags.append("newcomer")
        if (
            age >= engagement.get("ramp_up_days", 21)
            and not any(weekly["active"][-engagement.get("stall_weeks", 3) :])
            and not search.get("reviewed")
        ):
            flags.append("stall")
    elif not metrics["reviewed_pr"]:
        flags.append("inactive")
    public_prs = [
        {k: v for k, v in p.items() if k not in ("login", "merged_at_week")}
        for p in sorted(prs, key=lambda p: (-(p["add"] + p["del"]), p["number"]))
    ]
    return dict(
        github=m["github"],
        name=m["name"],
        empno=str(m["empno"]),
        group=fixed["group"] if fixed else groups_for(m, area, cfg, eng_count, len(prs))[1],
        groups=fixed["groups"] if fixed else groups_for(m, area, cfg, eng_count, len(prs))[0],
        metrics=metrics,
        weekly=weekly,
        area_weekly={k: series([c["date"] for c in cs if c["area"] == k]) for k in cfg["areas"]},
        areas={k: area[k] / (area.total() or 1) for k in cfg["areas"]},
        modules=[
            dict(module=k, commits=v, loc=modloc[k])
            for k, v in sorted(modules.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ],
        commit_records=[{key: c[key] for key in ("sha", "subject", "date", "area")} for c in pushes],
        top_prs=public_prs[:10],
        _raw=inputs(cfg, cs, prs, metrics, modules, n),
        flags=flags or ["none"],
        first_activity=dates[0] if dates else None,
        last_activity=dates[-1] if dates else None,
        no_activity="inactive" in flags,
        left_at=m.get("until"),
        daily_commits=dict(sorted(days.items())),
        identity=dict(
            matched_by=records[0]["matched_by"] if records else None,
            aliases=sorted({r["name"] for r in records}),
            commits=len(pushes),
            records=records,
            configured_aliases=m["aliases"],
        ),
        search_counts=search,
    )


def summary(members: list, n: int, keys: list, full: bool) -> dict:
    def total(values: list, missing: bool = False) -> int | None:
        return None if any(x is None for x in values) or (not values and missing) else sum(values)

    return dict(
        members=len(members),
        metrics={
            k: total([m["metrics"][k] for m in members], k.startswith("review") and not full) for k in keys
        },
        weekly={
            k: [total([m["weekly"][k][i] for m in members], k == "reviews" and not full) for i in range(n)]
            for k in ("commits", "prs", "reviews", "loc_add", "loc_del", "tests", "docs")
        },
    )


def aggregate(
    cfg: dict,
    cs: list,
    pulls: list,
    reviews: list,
    ids: dict,
    api: dict,
    starts: list,
    today: date,
    fixed: dict | None = None,
    branches: dict | None = None,
) -> dict:
    """切片后重算原始指标和分数，固定采用完整窗口的组归属。"""
    start, end = starts[0].isoformat(), today.isoformat()
    cs = [c for c in cs if start <= c["date"] <= end and c["login"]]
    pulls = [p for p in pulls if start <= p["merged_at"] <= end and p["login"]]
    reviews = [r for r in reviews if start <= r["date"] <= end]
    n = len(starts)
    members = []
    for m in cfg["members"]:
        login = m["github"]
        mine = [c for c in cs if c["login"] == login]
        rec_counts = Counter((c["author_name"], c["author_email"]) for c in mine)
        rec = [
            r | {"commits": rec_counts[r["name"], r["email"]]}
            for r in ids[login]
            if rec_counts[r["name"], r["email"]]
        ]
        search = api.get("search", {}).get(login, {}) if not fixed else {}
        members.append(
            member(
                cfg,
                m,
                mine,
                [p for p in pulls if login in (p.get("contributors") or [p["login"]])],
                [r for r in reviews if r["member"] == login],
                rec,
                starts,
                today,
                api,
                search,
                fixed.get(login) if fixed else None,
                branches,
            )
        )
    comparison = [m.copy() for m in members]
    group_cfg = cfg | {"normalization": cfg.get("normalization", {}) | {"cohort": "group"}}
    scores(group_cfg, comparison)
    scores(cfg, members)
    for m, grouped in zip(members, comparison):
        m["group_score"] = grouped["score"]
    keys = members[0]["metrics"].keys() if members else []
    team = summary(members, n, keys, "pulls" in api)
    team["weekly"]["active_members"] = [sum(m["weekly"]["active"][i] for m in members) for i in range(n)]

    # 联署 PR 会记给每一位署名者，成员之和因此大于 PR 总数；团队与组层面按 PR 号去重。
    def week_of(day: str) -> int:
        return (date.fromisoformat(day) - starts[0]).days // 7

    team_prs = {p["number"]: p for p in pulls}
    team["metrics"]["merged_pr"] = len(team_prs)
    team_weeks = [0] * n
    for p in team_prs.values():
        team_weeks[week_of(p["merged_at"])] += 1
    team["weekly"]["prs"] = team_weeks
    groups, share = [], {}
    group_labels = cfg["groups"]
    by_login = {m["github"]: m for m in members}
    for key, label in group_labels.items():
        ms = [m for m in members if key in {g["id"] for g in m["groups"]}]
        g = summary(ms, n, keys, "pulls" in api)
        logins = {m["github"] for m in ms}
        sub = {
            num: p for num, p in team_prs.items()
            if logins & set(p.get("contributors") or [p["login"]])
        }
        g["metrics"]["merged_pr"] = len(sub)
        weeks = [0] * n
        for p in sub.values():
            weeks[week_of(p["merged_at"])] += 1
        g["weekly"]["prs"] = weeks
        groups.append(
            dict(
                id=key,
                label=label,
                **g,
                per_capita={k: g["metrics"][k] / (len(ms) or 1) for k in ("merged_pr", "commits")},
            )
        )
        if key in cfg["groups"]:
            share[key] = [v / (w or 1) for v, w in zip(g["weekly"]["commits"], team["weekly"]["commits"])]
    areas, matrix = [], []
    for key, rule in cfg["areas"].items():
        events = [c for c in cs if c["area"] == key]
        owner_hits = Counter()
        owner_commits = Counter()
        loc = 0
        for c in cs:
            count = 0
            for f in c["files"]:
                if not f[5] and f[3] == key:
                    loc += f[1] + f[2]
                    count += 1
            if count and c["date"] >= (today - timedelta(days=89)).isoformat():
                owner_hits[c["login"]] += count
                owner_commits[c["login"]] += 1
        weeks = Counter((date.fromisoformat(c["date"]) - starts[0]).days // 7 for c in events)
        owners = [
            dict(github=k, name=by_login[k]["name"], commits=owner_commits[k], files=v)
            for k, v in sorted(owner_hits.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        areas.append(
            dict(
                id=key,
                label=rule.get("label", key),
                metrics=dict(commits=len(events), loc=loc, prs=sum(p["area"] == key for p in pulls)),
                weekly=[weeks[i] for i in range(n)],
                top_owners=owners[:5],
                owner_files=dict(owner_hits),
            )
        )
        counts = Counter(
            g["id"]
            for c in events
            for g in (by_login[c["login"]]["groups"] or [dict(id="public")])
        )
        matrix.append([counts[k] for k in group_labels])
    # 仓库快照可能落后于当前日期（本仓库 HEAD 常落后数天到两周），
    # 只看"本周"会让面板空掉，因此回退到近 4 周。
    # 前端可以选任意时间段，因此这里保留整窗最近 300 个合并 PR 供筛选
    team["latest_prs"] = sorted(pulls, key=lambda p: (p["merged_at"], p["number"]), reverse=True)[:300]
    return dict(
        weeks=[d.strftime("%G-W%V") for d in starts],
        week_starts=[d.isoformat() for d in starts],
        team=team,
        groups=groups,
        members=members,
        areas=areas,
        matrix=dict(areas=list(cfg["areas"]), groups=list(group_labels), values=matrix),
        share_by_group=share,
        metric_docs=dictionary(cfg),
        disclaimer="本看板不作考核依据。引用时请附原始 PR 和人工说明。",
    )

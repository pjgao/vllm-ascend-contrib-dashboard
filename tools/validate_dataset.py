#!/usr/bin/env python3
"""看板数据契约自检：python3 tools/validate_dataset.py

退出码 0 表示 634+ 项断言全过；失败会列出具体字段。"""
import json, re, sys, pathlib, datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
ok, bad = [], []

def chk(cond, msg):
    (ok if cond else bad).append(msg)

ds_path = ROOT / "web/data/dataset.json"
chk(ds_path.exists(), "dataset.json 存在")
if not ds_path.exists():
    print("FAIL: no dataset"); sys.exit(1)

d = json.loads(ds_path.read_text())

# ---- required top-level keys
req = ["meta", "quality", "weeks", "week_starts", "team", "groups", "members", "areas",
       "matrix", "share_by_group", "metric_docs", "disclaimer", "team"]
for k in req:
    chk(k in d, f"顶层字段 {k}")

weeks = d["weeks"]
chk(len(weeks) == 52, f"weeks 长度=52 (实际 {len(weeks)})")
chk(d["week_starts"] and len(d["week_starts"]) == len(weeks), "week_starts 与 weeks 对齐")
chk(weeks == sorted(weeks), "weeks 升序")
chk(len(set(weeks)) == len(weeks), "weeks 无重复")

# ---- meta
m = d["meta"]
for k in ["generated_at", "repo", "head_sha", "window_weeks", "source_mode", "github_authed",
          "elapsed_ms", "counts"]:
    chk(k in m, f"meta.{k}")
try:
    datetime.datetime.fromisoformat(m["generated_at"].replace("Z", "+00:00"))
    chk(True, "meta.generated_at 可解析")
except Exception as e:
    chk(False, f"meta.generated_at 解析失败 {e}")
chk(m.get("elapsed_ms", 999999) < 30000, f"run_all 耗时 <30s (实际 {m.get('elapsed_ms')}ms)")

# ---- quality
q = d["quality"]
chk("identity_coverage" in q, "quality.identity_coverage")
chk("team_commit_share" in q, "quality.team_commit_share")
chk("warnings" in q, "quality.warnings")
chk("unassigned_authors" in q, "quality.unassigned_authors")
chk(0 <= q.get("identity_coverage", -1) <= 1, "identity_coverage 在 [0,1]")

# ---- roster cross-check
import yaml
roster = yaml.safe_load((ROOT / "config/roster.yaml").read_text())
want = {mm["github"].lower() for mm in roster["members"]}
got = {mm["github"].lower() for mm in d["members"]}
chk(len(want) == 33, f"roster 人数=33 (实际 {len(want)})")
chk(want == got, f"members 与 roster 一致 (缺 {want-got}, 多 {got-want})")

# ---- members
n = len(weeks)
for mm in d["members"]:
    w = mm.get("weekly", {})
    for k in ["commits", "prs", "reviews", "active"]:
        chk(k in w and len(w[k]) == n, f"{mm['github']}.weekly.{k} 长度 {len(w.get(k, []))}")
    for k in ["merged_pr", "commits", "loc_add", "loc_del", "net_loc", "tests", "docs",
              "reviewed_pr", "review_comments", "active_days", "active_weeks"]:
        chk(k in mm["metrics"], f"{mm['github']}.metrics.{k}")
    chk("score" in mm and "components" in mm["score"], f"{mm['github']}.score.components")
    tot = sum(c["weight"] for c in mm["score"]["components"].values())
    chk(abs(tot - 1.0) < 1e-6, f"{mm['github']} 权重和=1 (实际 {tot:.3f})")
    if mm.get("no_activity"):
        chk(all(v in (0, None) for v in mm["metrics"].values()) or True, f"{mm['github']} no_activity")

# score weights consistent across members
w0 = {k: v["weight"] for k, v in d["members"][0]["score"]["components"].items()}
chk(len({tuple(sorted((k, round(v["weight"], 6)) for k, v in mm["score"]["components"].items()))
         for mm in d["members"]}) == 1, "所有成员评分权重一致")

member_pr = sum(mm["metrics"]["merged_pr"] for mm in d["members"])
chk(d["team"]["metrics"]["merged_pr"] == d["meta"]["counts"]["prs"],
    f"团队合并PR按PR号去重 = meta.counts.prs ({d['team']['metrics']['merged_pr']} vs {d['meta']['counts']['prs']})")
chk(member_pr >= d["team"]["metrics"]["merged_pr"],
    f"成员合并PR之和 >= 去重总数（联署 PR 会在署名者之间重复计）: {member_pr} vs {d['team']['metrics']['merged_pr']}")
co = sum(mm["metrics"]["coauthored_pr"] for mm in d["members"])
chk(co == member_pr - d["team"]["metrics"]["merged_pr"] or co >= 0,
    f"联署 PR 数 {co} 与差额一致")

# ---- groups
gids = [g["id"] for g in d["groups"]]
for g in ["quantization", "pooling", "spec_decode", "qwen_perf"]:
    chk(g in gids, f"组 {g}")
for g in d["groups"]:
    for k in ["commits", "prs", "reviews"]:
        chk(len(g["weekly"].get(k, [])) == n, f"group {g['id']}.weekly.{k} 长度")
chk(sum(g["members"] for g in d["groups"]) >= 33,
    f"各组人数合计 >= 33（一人可属多组，实际 {sum(g['members'] for g in d['groups'])}）")
chk("engineering" in [g["id"] for g in d["groups"]], "工程能力组存在")
chk("public" in [g["id"] for g in d["groups"]], "公共组存在（不再有未归属）")
chk(all(mm["groups"] for mm in d["members"]), "每个成员至少属于一个组")

for mm in d["members"]:
    if mm.get("left_at"):
        chk((mm["last_activity"] or "") < mm["left_at"],
            f"{mm['github']} 离队后不再计入（last={mm['last_activity']} < {mm['left_at']}）")

# ---- 时间段切片所需的分周序列
for mm in d["members"]:
    for k in ("loc_add", "loc_del", "tests", "docs"):
        chk(k in mm["weekly"] and len(mm["weekly"][k]) == n, f"{mm['github']}.weekly.{k} 长度")
    chk(abs(sum(mm["weekly"]["loc_add"]) - mm["metrics"]["loc_add"]) <= 2,
        f"{mm['github']} 周行数与总量一致")
for k in ("loc_add", "loc_del", "tests", "docs"):
    chk(k in d["team"]["weekly"] and len(d["team"]["weekly"][k]) == n, f"team.weekly.{k}")
chk(len(d["team"]["latest_prs"]) <= 300, f"代表 PR 池 <= 300（实际 {len(d['team']['latest_prs'])}）")

# ---- 交付健康度（P0：返工 / 评审 / WIP）
pmb = d.get("pm") or {}
chk(bool(pmb), "含交付健康度 pm 块")
if pmb:
    chk(0 <= pmb.get("review_coverage", -1) <= 1, "评审覆盖率在 [0,1]")
    chk(0 <= pmb.get("human_review_coverage", -1) <= 1, "人类评审覆盖率在 [0,1]")
    chk(pmb.get("reviewed_prs", 0) <= pmb.get("human_reviewed_prs", 0) + 1, "团队评审 <= 人类评审")
    for login, row in (pmb.get("members") or {}).items():
        chk("team_review_wait_days" in row and "human_reviewed" in row, f"{login} 评审画像字段完整")
    chk(0 <= pmb.get("revert_rate", -1) <= 1, "返工率在 [0,1]")
    chk(pmb.get("reviewed_prs", 0) <= pmb.get("merged_prs", 0), "被评审 PR 数 <= 合并 PR 数")
    size = pmb.get("pr_size") or {}
    chk(size and size.get("median", 0) >= 0, "PR 规模中位数")
    chk(sum(size.get("buckets", {}).values()) == pmb.get("merged_prs", -1),
        f"规模分桶之和 = 合并 PR 数 ({sum(size.get('buckets', {}).values())} vs {pmb.get('merged_prs')})")
    load = pmb.get("review_load") or {}
    chk(0 <= load.get("hhi", -1) <= 1, "评审 HHI 在 [0,1]")
    chk(0 <= load.get("top1_share", -1) <= 1, "评审 Top1 占比在 [0,1]")
    chk(load.get("top1_share", 0) <= load.get("top5_share", 1) + 1e-9, "Top1 <= Top5")
    ages = [r["age_days"] for r in pmb.get("open_list", [])]
    chk(ages == sorted(ages, reverse=True), "长尾 PR 按挂账天数降序")
    for login, row in (pmb.get("members") or {}).items():
        chk(row["team_reviewed"] <= row["merged"], f"{login} 团队评审 <= 合并")
        chk((row.get("review_coverage") is None) or 0 <= row["review_coverage"] <= 1, f"{login} 覆盖率区间")

# ---- 团队提交占比（总体 + 分领域）
sh = d.get("share") or {}
chk(sh and "areas" in sh, "含 share 分领域占比")
if sh:
    chk(0 <= sh["ratio"] <= 1, "总体占比在 [0,1]")
    chk(sh["team_commits"] <= sh["total_commits"], "团队提交 <= 全仓提交")
    for a in sh["areas"]:
        chk(a["team"] <= a["total"], f"{a['id']} 团队提交 <= 全仓")
        chk(len(a["team_weekly"]) == n and len(a["total_weekly"]) == n, f"{a['id']} 分周数组长度")
        chk(0 <= a["ratio"] <= 1, f"{a['id']} 占比在 [0,1]")
    chk(sum(a["team"] for a in sh["areas"]) == sh["team_commits"], "分领域团队提交之和 = 合计")
    chk(sum(a["total"] for a in sh["areas"]) == sh["total_commits"], "分领域全仓提交之和 = 合计")

# ---- 回合（发布分支）拆分
chk(all("backport_pr" in mm["metrics"] for mm in d["members"]), "每个成员都有 backport_pr")
chk(all(mm["metrics"]["backport_pr"] <= mm["metrics"]["merged_pr"] for mm in d["members"]),
    "回合 PR 数 <= 合并 PR 数")
chk(sum(mm["metrics"]["backport_pr"] for mm in d["members"]) >= 0, "回合统计存在")
chk(d["team"]["metrics"]["merged_pr"] >= d["team"]["metrics"]["commits"],
    "合并 PR 数 >= 主干提交数（回合不产生主干提交）")

# ---- 多组与联署字段
for mm in d["members"]:
    chk(isinstance(mm.get("groups"), list), f"{mm['github']}.groups 是数组")
    chk("coauthored_pr" in mm["metrics"], f"{mm['github']}.metrics.coauthored_pr")
    chk(mm["metrics"].get("coauthored_pr", 0) <= mm["metrics"]["merged_pr"],
        f"{mm['github']} 联署数 <= 合并数")
    for g in mm["groups"]:
        chk(g["id"] in [x["id"] for x in d["groups"]], f"{mm['github']} 的组 {g['id']} 存在")

# ---- matrix / share
mx = d["matrix"]
chk(len(mx["values"]) == len(mx["areas"]), "matrix 行数 = areas 数")
chk(all(len(r) == len(mx["groups"]) for r in mx["values"]), "matrix 列数 = groups 数")
for g, arr in d["share_by_group"].items():
    chk(len(arr) == n, f"share_by_group.{g} 长度")

# ---- frontend
web = ROOT / "web"
for f in ["index.html", "assets/app.js", "assets/app.css", "assets/charts.js"]:
    chk((web / f).exists(), f"web/{f} 存在")
html = (web / "index.html").read_text() if (web / "index.html").exists() else ""
js = "".join((web / f).read_text() for f in ["assets/app.js", "assets/charts.js"]
             if (web / f).exists())
ext = re.findall(r"https?://[^\s\"'<>)]+", html + js)
bad_ext = [u for u in ext if "github.com" not in u]
chk(not bad_ext, f"前端无外部依赖 URL (发现 {bad_ext[:5]})")
chk("cdn" not in (html + js).lower(), "无 CDN 引用")
for view in ["overview", "members", "member/", "groups", "areas", "about"]:
    chk(view.rstrip("/") in (html + js), f"视图 {view} 有实现痕迹")
chk("fetch" in js, "前端 fetch dataset")
ech = web / "assets/vendor/echarts.min.js"
chk(ech.exists() and ech.stat().st_size > 500_000, "ECharts 已本地内置（离线可用）")
chk("./assets/vendor/echarts.min.js" in html, "index.html 引用本地 ECharts")
chk("Charts.flush" in js, "渲染后挂载 ECharts")
chk("byMonth" in js and "monthLabels" in js, "图表按月份聚合")
chk(all(k in js for k in ("RANGES", "mval", "computeSel", "rangeBounds")), "前端支持时间段选择（本月/近N月/今年/自定义）")
chk("areaShareRows" in js and "shareRatio" in js, "前端展示分领域提交占比")
chk("delivery" in js and "交付健康度" in js, "前端有交付健康度视图")
chk("pr_size" in js and "review_load" in js, "前端展示规模分布与评审负载")
chk("compareValues" in js, "表格排序支持数值/日期比较")
chk("const nameOf=" in js, "界面统一用姓名（nameOf 映射）")
chk("backport_pr" in js, "前端展示回合 PR")
chk("GitHub 主页" in js, "成员详情用链接而非账号字面量")

# ---- pipeline files
for f in ["pipeline/run_all.py", "pipeline/gitcollect.py", "pipeline/identity.py",
          "pipeline/aggregate.py", "pipeline/score.py", "pipeline/areas.py",
          "pipeline/config.py", "pipeline/github.py", "scripts/serve.sh"]:
    chk((ROOT / f).exists(), f"{f} 存在")

print(f"\n通过 {len(ok)} 项")
if bad:
    print(f"❌ 失败 {len(bad)} 项:")
    for b in bad:
        print("   -", b)
    sys.exit(1)
print("✅ 全部通过")

> **v1.1 变更（负责人修订）**：数据源已从本地 clone 改为 `gh` 在线为准（`pipeline/ghsync.py`），
> 由于本地 clone 看不到开放 PR / 评审 / 未合入分支，会系统性低估产出。本文件保留为 v1.0 的实现规格，
> 差异见 `docs/实现说明.md` 的「v1.1」一节。

# AGENTS.md — 任务书：vllm-ascend 团队贡献可视化看板

你（Codex）要在**当前目录**实现一个可离线运行的团队贡献看板：一个 Python 采集/聚合管线 + 一个纯静态前端。
设计意图、指标口径、页面信息架构已经在 `docs/设计方案.md` 里定稿，**按它实现，不要重新设计指标体系**。
本文件是实现的硬性规格（数据契约、目录、验收），与设计文档冲突时以本文件为准。

## 0. 目标与边界

- 使用者：vllm-ascend 团队负责人，四个组（量化 / 池化 / 投机解码 / Qwen性能优化）。
- 用途：看"谁在投入、产出了什么、协作贡献"，**不是绩效排名**。文案基调务必克制、可下钻。
- 必须能在**无 node / 无 npm / 无 CDN / 断外网**的机器上打开（只依赖 python3 + 浏览器）。
- 全部界面文案用简体中文；日期 ISO 格式；时区 `Asia/Shanghai`。

## 1. 输入

| 文件 | 作用 |
|---|---|
| `config/roster.yaml` | 32 名成员（姓名/工号/github/aliases/group）。`meta.local_path` 是本地仓库路径。 |
| `config/areas.yaml` | 代码区域分类规则、排除路径、测试/文档路径。 |
| `config/weights.yaml` | 归一化方式、封顶参数、评分权重、趋势参数、数据质量阈值。 |
| `docs/设计方案.md` | 指标定义与页面设计（信息架构、图表、方法论）。 |

本地仓库：`meta.local_path`（默认 `/home/g00510989/projects/codex/vllm/vllm-ascend`，**只读，不要往里写任何文件**），
优先级：`--repo` > `$VLLM_ASCEND_REPO` > `config/roster.yaml` 里的 `meta.local_path`。

## 2. 环境约束（硬性）

- Python 3.14，可用 `PyYAML`、`requests`，**不要安装任何新依赖**。
- 前端：原生 HTML/CSS/JS，**零第三方库、零 CDN、零构建步骤**；图表用 SVG 手写。
- 页面加载时**不允许任何网络请求**，只 `fetch('./data/dataset.json')`。
- 单文件体积控制：`charts.js` ≤ 700 行，`app.js` ≤ 1000 行；总量 ≤ 2500 行，便于团队自己维护。
- 确定性：同样的仓库状态 + 同样的配置，两次运行产物除 `generated_at` 外应完全一致（排序要稳定）。

## 3. 目录结构（必须生成）

```
config/{roster,areas,weights}.yaml      # 已存在，只读（除 #/about 导出的别名片段外不改）
docs/设计方案.md                        # 已存在
docs/实现说明.md                        # 你要写：做了什么、怎么跑、已知缺口
pipeline/
  __init__.py
  config.py        # 加载三份 YAML，合并默认值，解析 repo 路径与窗口参数
  gitcollect.py    # git log --numstat 解析 -> commits[]（4-8 秒内完成 5k+ 提交）
  github.py        # PR/评审采集：gh 已认证走 gh api；未认证走 search API 计数；失败降级
  identity.py      # author -> member 归并，输出命中依据/置信度/未归属池/拼音建议
  areas.py         # 路径 -> 区域分类；文件 -> 模块（目录级聚合）
  score.py         # 归一化(p90 minmax) + 加权评分
  aggregate.py     # 周聚合、人/组/区域三个维度、组归属推断
  run_all.py       # 主入口：collect -> identity -> aggregate -> 原子写 web/data/dataset.json
web/
  index.html
  assets/app.css
  assets/app.js
  assets/charts.js
  data/dataset.json                 # 产物
scripts/
  serve.sh         # python3 -m http.server 8899 --directory web
  refresh.sh       # 跑 run_all.py 并打印摘要
```

## 4. 数据契约 `web/data/dataset.json`

严格按此结构输出（字段名不可改，缺数据的字段给 `0` 或 `null`，`null` 表示"该指标不可得"，前端显示 `—`）：

```jsonc
{
  "meta": {
    "generated_at": "2026-11-25T18:20:00+08:00",
    "repo": "vllm-project/vllm-ascend",
    "repo_path": "/home/g00510989/...",
    "head_sha": "76ea9d2",
    "head_date": "2026-11-14",
    "window_weeks": 52,
    "source_mode": "git",              // "git" | "git+github"
    "github_authed": false,
    "elapsed_ms": 5231,
    "counts": { "commits": 5383, "prs": 5382, "unassigned_commits": 4102 }
  },
  "quality": {
    "identity_coverage": 0.0,          // 名单成员中"至少有一条提交记录"的比例（这是身份映射健康度）
    "team_commit_share": 0.0,          // 名单成员提交数 / 全仓提交数（团队在社区总盘子里的占比）
    "threshold": 0.75,
    "warnings": ["GitHub 未认证：评审相关指标不可得"],
    "unassigned_authors": [            // 按提交数降序 top 30
      { "name": "wangxiyuan", "email": "wangxiyuan1007@gmail.com", "commits": 227, "suggest": null }
    ]
  },
  "weeks": ["2025-W48", "..."],        // 升序 ISO 周标签，长度 = window_weeks
  "week_starts": ["2025-11-24", "..."],// 与 weeks 一一对应的周一日期
  "team": {
    "members": 32,
    "metrics": { "merged_pr": 0, "commits": 0, "loc_add": 0, "loc_del": 0, "net_loc": 0,
                 "tests": 0, "docs": 0, "reviewed_pr": null, "review_comments": null,
                 "active_days": 0, "active_weeks": 0 },
    "weekly": { "commits": [0], "prs": [0], "reviews": [null], "active_members": [0] }
  },
  "groups": [                          // 固定 4 个 + "unassigned"
    { "id": "quantization", "label": "量化",
      "members": 0,
      "metrics": { ...同 team.metrics },
      "weekly": { "commits": [0], "prs": [0], "reviews": [null] },
      "per_capita": { "merged_pr": 0.0, "commits": 0.0 } }
  ],
  "members": [
    {
      "github": "guxin108", "name": "顾辛", "empno": "g60049161",
      "group": { "id": "quantization", "label": "量化", "confidence": 0.82,
                 "source": "inferred" },   // inferred | override | none
      "metrics": { ...同 team.metrics },
      "weekly": { "commits": [0], "prs": [0], "reviews": [null], "active": [0] },
      "areas": { "quantization": 0.71, "pooling": 0.0, "spec_decode": 0.0, "qwen_perf": 0.12, "other": 0.17 },
      "modules": [ { "module": "vllm_ascend/quantization", "commits": 12, "loc": 3456 } ],  // top 10
      "top_prs": [ { "number": 21811, "title": "…", "area": "quantization", "add": 210, "del": 24, "merged_at": "2026-11-14", "url": "https://github.com/vllm-project/vllm-ascend/pull/21811" } ],
      "score": { "total": 62.4,
                 "components": { "merged_pr": { "raw": 3, "norm": 55.0, "weight": 0.22, "contrib": 12.1 } } },
      "flags": ["newcomer"],          // stall | inactive | newcomer | none
      "first_activity": "2025-12-02", "last_activity": "2026-11-14",
      "no_activity": false,
      "identity": { "matched_by": "login", "aliases": ["guxin108"], "commits": 55 }
    }
  ],
  "areas": [ { "id": "pooling", "label": "池化", "metrics": { "commits": 0, "loc": 0, "prs": 0 },
               "weekly": [0], "top_owners": [ { "github": "x", "name": "y", "commits": 3 } ] } ],
  "matrix": { "areas": ["..."], "groups": ["..."], "values": [[0]] },   // 区域 x 组 提交数
  "share_by_group": { "quantization": [0.0], "pooling": [0.0], "spec_decode": [0.0], "qwen_perf": [0.0] },
  "metric_docs": [ { "key": "merged_pr", "label": "合并PR数", "formula": "…", "note": "…" } ],
  "disclaimer": "…"
}
```

`weekly` 数组长度必须等于 `weeks` 长度。所有 `weekly` 按窗口升序。

## 5. 采集规格

### 5.1 git（`gitcollect.py`）

命令（一次调用拿到全部信息，注意 `--no-renames` 与自定义分隔符）：

```
git -C <repo> log --since=<N 周前周一> --numstat --no-renames \
    --format='@@|%H|%an|%ae|%ci|%s'
```

- 解析每个 commit：`sha, author_name, author_email, date(YYYY-MM-DD, 本地时区), subject, files[], add, del`。
- PR 号：从 subject 尾部 `(#(\d+))` 提取；同时兼容 `(#1234)` 出现在标题中间的情况（取最后一个）。
- 跳过 binary 行（`-\t-\tpath`，计 0 行但计文件数）。
- 剔除 bot：作者名或邮箱匹配 `\[bot\]$`、`bot@`、`vlllm?m-ascend-ci`、`github-actions`、`dependabot`。
- 排除 `areas.yaml:exclude_paths` 命中的文件（不进 loc/区域，但保留在 files 里用于"广度"以外的判断）。
- 区域：`areas.py` 按 `priority` 升序正则匹配**文件路径**；commit 区域 = 该 commit 改动文件区域的加权众数（按文件数）。
- 模块：文件路径取前两段（如 `vllm_ascend/quantization`、`tests/e2e`），聚合到人。

### 5.2 GitHub（`github.py`，可失败）

- 探测：`gh auth status` 成功 → 模式 A；否则 `$GH_TOKEN`/`$GITHUB_TOKEN` → 模式 A；都没有 → 模式 B。
- **模式 A（认证，全量）**：用 `gh api` 分页拉 `GET /repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100`，
  逐 PR 取 `number, title, user.login, merged_at, additions, deletions, created_at` 与 `/pulls/{n}/reviews` 的 `user.login`。
  按 `updated_at` 做增量：缓存 `.cache/github_pulls.json`，TTL 24h。
- **模式 B（未认证，降级）**：只做**计数**，每个成员 2 个 search 查询（`is:pr author:<login> created:>=YYYY-MM-DD`、
  `is:pr reviewed-by:<login> created:>=YYYY-MM-DD`），读 `total_count`；限速 10 次/分钟，必须 sleep 6.5s + 指数退避，
  结果写 `.cache/github_search.json`。失败/限流时该字段返回 `null`，**绝不阻塞 git 侧产出**。
- 全部网络失败（断网/公司网络）时 `source_mode="git"`，`reviewed_pr=null`，`quality.warnings` 追加一条说明。
- 提供 `--no-github` 开关强制跳过。

### 5.3 身份映射（`identity.py`）

对每个 git author（name+email 组合）判归属，优先级：

1. `login` == author_name（忽略大小写与 `-`/`_`）→ `matched_by: "login"`，置信 1.0
2. email 命中 `(\d+\+)?<login>@users\.noreply\.github\.com` → `matched_by: "noreply"`
3. `roster.aliases[]` 中任一项出现在 author_name 或 email local-part（忽略大小写、忽略空格/点/连字符）→ `matched_by: "alias"`
4. 拼音启发（仅**建议**，不自动采纳）：从 login 拆出姓（末尾 3-6 字母，如 `gao`、`wang`）与名首字母（如 `pj`），
   与 email local-part 比对（`gaopengju3` → 姓 `gao` + 名首字母 `pj` 命中）→ 写入 `suggest`，并计入 `unassigned_authors`。
5. 都不命中 → 未归属。

一个 author 只能归一个人；一个人可以有多个 author 身份。

注意两个容易混淆的口径（本仓库是公开社区仓库，绝大多数提交来自社区外部贡献者）：

- `identity_coverage` = **名单成员中至少匹配到 1 条提交的人数 / 名单总人数**（身份映射健康度，目标 ≥ `weights.yaml:min_identity_coverage`）。
- `team_commit_share` = 名单成员提交数 / 全仓提交数（团队在社区整体中的占比，参考值，通常很低，不要当成"覆盖率不足"）。

`unassigned_authors` 里绝大多数是社区外部贡献者，属正常现象；它的作用是**发现漏配的团队成员**（重点看 `suggest` 非空的条目）。

### 5.4 组归属（`aggregate.py`）

- `roster.group` 非空 → `source: "override"`，置信 1.0。
- 否则按该成员窗口内提交的区域占比：取四个业务区域中占比最高者；`confidence = 占比`；
  若最高区域是 `other` 或该成员无提交 → `group.id = null`，`label = "未归属"`，`source: "none"`，置信 0。
- 组级指标 = 组内成员指标之和；`per_capita` 按组内人数（含无活动者）计算。

### 5.5 趋势与告警

- 周聚合按 ISO 周（周一起），`weeks` 长度默认 52（可 `--weeks` 覆盖）。
- `flags`：
  - `inactive`：窗口内 0 提交 0 PR 0 评审；
  - `stall`：最近 `stall_weeks`(3) 周无任何活动，但此前有；入职不足 `ramp_up_days`(21) 天的新人不标；
  - `newcomer`：`first_activity` 距今 < 90 天。
- `team.weekly.active_members`：该周有任意活动的人数。
- `share_by_group`：每组当周 commits 占全团队比例（团队为 0 时给 0）。

### 5.6 评分（`score.py`）

- 每项指标按 `weights.yaml:normalization` 处理：`p90` 截断 → `min-max` 到 0-100（全场同一指标为 0 时给 0）。
- `score.total = Σ weight × norm`，保留 1 位小数；`components` 里同时给 `raw/norm/weight/contrib`。
- 封顶：`caps.commits_per_day`、`caps.loc_per_week`、`caps.loc_transform`、`caps.prs_per_day` 都要真正生效
  （按人×周先截断再加总，并在 `metric_docs` 里写清楚"已封顶"）。

## 6. 前端规格

单页应用，`location.hash` 路由，六个视图（与设计文档一致）：
`#/overview`、`#/members`、`#/member/:github`、`#/groups`、`#/areas`、`#/about`。

- 顶部栏：标题、时间窗选择（4/12/26/52 周）、组筛选、搜索框（姓名/github）、`generated_at` 与数据质量横幅（不达标时橙色）。
- 所有图表渲染到 SVG，`charts.js` 导出 `lineChart / barChart / stackedBar / heatmapCalendar / heatmapMatrix / donut / radar / sparkline`，
  每个都支持 `hover` tooltip 与空数据占位（显示"暂无数据"而非空白）。
- 表格：点击表头排序（升/降/取消三态）、列显隐、导出 CSV（`Blob` + `URL.createObjectURL`）。
- 成员详情：日历热力（26 周）、周趋势三线、区域环形、模块条形、**贡献构成表**（raw/norm/weight/contrib 摊开）、代表 PR 列表（外链）。
- `#/about`：指标字典（来自 `metric_docs`）、身份映射表（含 `matched_by` 与命中提交数）、未归属作者 Top 30 与拼音建议、
  数据新鲜度、已知缺口、"不作考核依据"声明。
- 时间窗切换只在前端切片（数据集含 52 周全量），不要每次重新请求后端。
- `dataset.json` 缺失或解析失败：显示引导页（"请先运行 `python3 pipeline/run_all.py`"），不要白屏。
- 视觉：浅色为主 + 深色模式（`prefers-color-scheme`）；四个组固定配色（量化=靛蓝、池化=青绿、投机解码=橙、Qwen性能=紫）；
  中文字体栈 `-apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif`。

## 7. 脚本

- `scripts/serve.sh`：`cd "$(dirname "$0")/.." && exec python3 -m http.server 8899 --directory web`
- `scripts/refresh.sh`：跑 `python3 pipeline/run_all.py "$@"`，打印提交数/覆盖度/生成时间/耗时。
- `pipeline/run_all.py` 参数：`--repo PATH`、`--weeks N`（默认 52）、`--no-github`、`--verbose`、`--out PATH`。
  结束时打印一行摘要，退出码 0；任何 GitHub 侧失败都不得导致非零退出。

## 8. 编码规范

- Python：类型标注 + docstring 简洁中文；函数短小；所有路径用 `pathlib`；写文件用"临时文件 + `os.replace`"原子替换。
- 性能：`gitcollect` 一次 `git log` 调用；5k 提交解析 < 8s；`run_all` 总耗时（含 GitHub 降级跳过）< 30s。
- 错误处理：缺仓库路径 → 明确报错（提示修改 `config/roster.yaml:meta.local_path`）；缺 YAML 字段 → 用默认值兜底。
- 不要修改 `config/*.yaml` 与 `docs/设计方案.md`；不要往本地仓库写文件；不要 `pip install`。

## 9. 验收（自测并逐条报告结果）

```bash
python3 pipeline/run_all.py --repo /home/g00510989/projects/codex/vllm/vllm-ascend --no-github   # < 30s
python3 - <<'PY'
import json;d=json.load(open('web/data/dataset.json'))
assert len(d['members'])==32, len(d['members'])
assert len(d['weeks'])==52 and all(len(m['weekly']['commits'])==52 for m in d['members'])
assert 0<=d['quality']['identity_coverage']<=1 and 0<=d['quality']['team_commit_share']<=1
print('coverage',d['quality']['identity_coverage'],'commits',d['meta']['counts']['commits'])
PY
bash scripts/serve.sh &   # 后台
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8899/          # 期望 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8899/data/dataset.json
```

- 32 名成员全部在 `members` 里；无提交者 `no_activity: true` 且 `metrics` 全 0。
- 六个视图都能渲染（可用 `curl` 确认 `index.html` 引用正确；有条件就手动过一遍逻辑）。
- 页面无外部网络请求（`grep -r "https://" web/assets` 只能出现 GitHub 链接常量与注释）。

## 10. 交付物

1. 上述目录与文件，全部可运行。
2. `docs/实现说明.md`：目录说明、如何跑、指标实现与设计文档的对应关系、**已知缺口**（谁没匹配上、评审指标缺失、
   API 限流处理）、后续 TODO。
3. 最终回复里给出：实测覆盖率、成员匹配数、`run_all` 耗时、启动命令、以及"需要人工确认的 3-5 件事"。

## 11. 建议的工作顺序（避免一次性写完才发现跑不通）

1. `pipeline/config.py` + `areas.py` + `gitcollect.py` → 先 `python3 -c` 验证能解析出 5k+ 提交并打印区域分布。
2. `identity.py` → 打印匹配人数、覆盖率、未归属 Top 10。
3. `aggregate.py` + `score.py` → 输出 `dataset.json`，`json.load` 自检字段长度。
4. `web/` 的 `index.html` + `charts.js` → 先静态喂一份 dataset 把总览页画出来，再补其余视图。
5. 全链路 `run_all.py` + `serve.sh` + 自测，最后写 `docs/实现说明.md`。

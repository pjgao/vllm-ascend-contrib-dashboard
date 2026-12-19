# vllm-ascend 团队贡献看板

四个中心组（量化 / 池化 / 投机解码 / Qwen性能优化）的投入与产出可视化。
数据以 **GitHub API（gh CLI）为准**（含开放中的 PR、评审、以及本地 clone 看不到的分支工作），
本地 git 作为离线降级方案。纯静态站点、断网可用：唯一的第三方库是**已内置到仓库里的 ECharts 5.5.1**（`web/assets/vendor/`），
不访问任何 CDN。图表支持 tooltip、图例开关、框选缩放；时间轴统一按**月份**；所有表格列都能点击表头排序（数字按大小、日期按时间）。
界面上凡是指人的地方一律显示**姓名**，GitHub 账号只在「数据说明 → 成员身份映射」里作为映射依据（默认隐藏，可展开）。

```bash
cd ~/projects/dsh/all/vllm-contrib-dashboard
bash scripts/serve.sh          # 打开 http://127.0.0.1:8899/
```

刷新数据（约 5 秒冷跑 / 0.5 秒缓存）：

```bash
bash scripts/refresh.sh                  # gh 在线：PR / 评审 / 提交（缓存 6 小时）
bash scripts/refresh.sh --no-github      # 纯本地 git，离线可用
python3 -m pipeline.ghsync --refresh     # 只刷新 GitHub 缓存（32 人约 10-15 分钟）
python3 tools/validate_dataset.py        # 数据契约自检（636 项）
```

## 一眼看懂

| | |
|---|---|
| 名单 | 33 人（`config/roster.yaml`，含已离队的王盈聪） |
| 有公开活动 | 30/33（90.9%）；3 人零足迹，见下 |
| 团队产出（52 周） | 合并 PR 408（按 PR 去重）· 评审 560 个 PR · 推送 309 · 净增 6.1 万行 |
| 团队提交占比 | 309 / 5,650（5.5%），其余是社区外部贡献者 |
| 组 | 量化 7 · 池化 7 · 投机解码 4 · Qwen 4 · 工程能力 1 · 公共 10（支持一人多组） |
| 数据窗口 | 采集 52 周原始数据；页面可选 本月 / 近 3·6·12 个月 / 今年 / 全部 / 自定义起止日期（按周对齐） |
| 仓库快照 | HEAD `f328153`，最后提交 2026-11-25（已 `git pull`） |

## 六个视图

`#/overview` 团队总览（KPI、四条趋势、区域热度、近期代表 PR）·
`#/members` 成员对比（可排序可导出、2–4 人雷达对比）·
`#/member/<github>` 成员详情（日历热力、趋势、区域分布、贡献构成拆解、代表 PR、原始提交）·
`#/groups` 中心组（组间对比、组内条形、周份额漂移）·
`#/areas` 代码区域（**各领域提交占比：团队 / 全仓**、区域×月、区域×组、owner 与单点风险）·
`#/delivery` 交付健康度（评审覆盖率、首评等待、返工率、在途 WIP 与长尾 PR）·
`#/about` 数据说明（指标字典、身份映射、未归属作者、别名导出）

## 需要人工确认的事

1. **3 位零足迹成员**：滕函、王浩、徐茂军。在 vllm-ascend 里既没有提交、PR、联署，也没有评审。
   需要确认是否在别的仓库、内部分支，或岗位不直接产出代码（设计/测试/合作）。
   （张欣冉原先也是零足迹，接入联合作者统计后查到她是 #21314 KV 池化重构的联署者。）
2. **组归属**：默认按代码区域自动推断；在 `config/roster.yaml` 给成员填 `groups: [quantization, engineering]`
   即改为人工指定，**可以填多个组**（组视图里会在每个组各计一次，团队合计仍按 PR 去重）。
   顾辛已指定为「工程能力」；推断不出方向的人归入「公共」，不再出现"未归属"。
3. **离队成员的截止日**：`roster.yaml` 里给成员加 `until: "2026-09-01"`，采集与统计都会只算该日期之前的贡献
   （王盈聪 drslark 即如此，详情页会标注"已离队"）。
3. **在线模式前提**：`gh auth status` 必须成功（当前账号 pjgao，scope 含 repo）。
   没登录时 `run_all.py` 自动退回纯 git 模式，评审列显示 `—`，并提示降级原因。

## 目录

```
config/{roster,areas,weights}.yaml   人员、区域规则、评分权重（都可改，改完重跑）
pipeline/ghsync.py                   gh 拉取 PR/评审/提交（每人一个缓存文件，6 小时 TTL）
pipeline/gitcollect.py               本地 git 兜底（离线模式）
pipeline/                          identity → aggregate → score → 原子写 JSON
web/                                 静态站点（index.html + assets + data/dataset.json）
web/assets/vendor/echarts.min.js     内置 ECharts，离线可用
tools/validate_dataset.py            数据契约自检
scripts/{serve,refresh}.sh           起服务 / 刷新
docs/设计方案.md                     指标口径、页面设计、公平性设计、演进路线
docs/团队贡献分析与管理视角.md       管理/项目双视角的贡献分析、外部框架调研、新增维度建议
docs/实现说明.md                     实现细节、逐项验收结果、已知缺口
docs/screenshots/                    六个视图的无头 Chrome 截图
```

## 边界

- 分数默认折叠，仅供参考，**不作考核依据**；引用时请附原始 PR 与人工说明。
- 只采集代码与评审行为，不采集在线时长、IDE 活动、聊天记录。
- 工号在成员详情默认脱敏（显示后四位）。
- 单仓数据无法覆盖跨仓设计、答疑、方案评审等工作，P2 规划里再扩多仓。

## 时间范围

顶部「时间范围」支持：本月 / 近 3 个月 / 近 6 个月 / 今年 / 近 12 个月 / 全部（52 周）/ 自定义起止日期。
也可以用链接分享某个时间段：`#/members?r=ytd`、`#/overview?from=2026-06-01&to=2026-08-31`。

- 采集粒度是**周**（周一为桶起点），选范围时取"周一起点落在范围内"的桶，边界对齐到自然周。
- 随时间范围变化：合并 PR、主干提交、增删行、测试、文档、活跃周，以及全部图表。
- 不随时间范围变化（界面用 ＊ 标注）：评审、联署、回合、贡献分 —— 这几项的日期信息 GitHub 不返回，只能按整窗统计。
- 想统计更长的历史（比如两年），需要按更长的窗口重新采集：`python3 -m pipeline.ghsync` 的 `--since` 与 `run_all.py --weeks`。

"""综合 PR 标题、描述、提交标题与改动文件判断技术方向。

只看文件路径会误判：量化适配的代码常常写在 attention/worker 目录下，
文件名里没有 quant/mxfp 字样。标题、描述和提交信息里的措辞（"mxfp4"、"C8"、
"w4a8"、"KV pool"、"eagle"…）能显著提升准确率，因此这里做加权投票：

    标题 ×3 · 描述 ×2 · 提交标题 ×1（最多计 3 条）· 代码文件 ×1

文件投票会忽略测试 / 文档 / 被排除的路径，避免"测试里提到量化"把方向带偏。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

# 每个方向的强/弱关键词；命中强词权重翻倍
WORDS = {
    # 用子串而不是 \b 边界：仓库里大量 token 是 "dynamic_quant"、"kv_pool" 这类下划线连接
    "quantization": (
        r"quant", r"w8a8", r"w4a8", r"w4a4", r"mxfp", r"int8", r"hif8", r"fp8",
        r"awq", r"gptq", r"smoothquant", r"量化", r"低精度", r"反量化", r"c8",
    ),
    "spec_decode": (
        r"spec[\s_-]?decod", r"eagle", r"mtp", r"dspark", r"dflash", r"medusa",
        r"suffix[\s_-]?decod", r"投机", r"推测解码", r"草稿",
    ),
    "pooling": (
        r"kv[\s_-]?pool", r"kpool", r"pooling", r"kv[\s_-]?offload", r"kv[\s_-]?transfer",
        r"kvpp", r"prefix[\s_-]?cach", r"disaggregat", r"pd[\s_-]?分", r"池化",
        r"分级缓存", r"分离部署", r"pooled[\s_-]?cach",
    ),
    "qwen_perf": (
        r"qwen", r"perf", r"性能", r"kernel", r"triton", r"fa3", r"flash[\s_-]?att",
        r"attention", r"算子", r"latency", r"throughput", r"benchmark", r"optimi",
    ),
}

WEIGHTS = dict(title=3, body=2, commits=1, files=1)
MAX_COMMIT_HITS = 2
MAX_BODY_HITS = 1   # 描述只做辅助：标题命中永远优先


def _compile() -> dict:
    return {k: [re.compile(p, re.I) for p in pats] for k, pats in WORDS.items()}


COMPILED = _compile()


def text_hits(text: str, limit: int = 99) -> Counter:
    """返回文本里各方向命中的关键词次数（每个词最多算一次）。"""
    if not text:
        return Counter()
    hits = Counter()
    for area, patterns in COMPILED.items():
        for pattern in patterns:
            if pattern.search(text):
                hits[area] += 1
                if sum(hits.values()) >= limit:
                    return hits
    return hits


def pr_area(areas, pull: dict, text: dict | None) -> tuple[str | None, dict]:
    """返回 (方向, 各方向得分)。areas 为 pipeline.areas.Areas 实例。"""
    scores = defaultdict(int)
    detail = {}

    for area, n in text_hits(pull.get("title") or "").items():
        scores[area] += n * WEIGHTS["title"]
    detail["title"] = dict(text_hits(pull.get("title") or ""))

    if text:
        body = (text.get("body") or "")[:4000]
        body_hits = text_hits(body)
        for area, n in body_hits.items():
            scores[area] += min(n, MAX_BODY_HITS) * WEIGHTS["body"]
        detail["body"] = dict(body_hits)

        subjects = " \n".join((text.get("subjects") or [])[:MAX_COMMIT_HITS])
        commit_hits = text_hits(subjects)
        for area, n in commit_hits.items():
            scores[area] += min(n, MAX_COMMIT_HITS) * WEIGHTS["commits"]
        detail["commits"] = dict(commit_hits)

    # 文件投票：忽略测试、文档与排除路径
    file_votes = Counter()
    for node in ((pull.get("files") or {}).get("nodes") or []):
        area, _module, excluded, test, doc = areas.classify(node["path"])
        if excluded or test or doc:
            continue
        file_votes[area] += 1
    for area, n in file_votes.items():
        scores[area] += n * WEIGHTS["files"]
    detail["files"] = dict(file_votes)

    scores.pop("other", None)
    if not scores:
        return ("other" if file_votes else None), detail
    best = max(scores.items(), key=lambda kv: (kv[1], -_priority(areas, kv[0])))
    return best[0], detail


def _priority(areas, area: str) -> int:
    try:
        return areas.order.index(area)
    except ValueError:
        return 99

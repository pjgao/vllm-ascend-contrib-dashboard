"""加载配置、解析窗口并安全写入 JSON。"""

import json
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Asia/Shanghai")
GROUPS = dict(quantization="量化", pooling="池化", spec_decode="投机解码", qwen_perf="Qwen性能优化")
COMPONENTS = dict(
    merged_pr=0.22,
    pr_loc=0.10,
    commits=0.13,
    module_breadth=0.05,
    tests_docs=0.10,
    reviewed_pr=0.20,
    review_comments=0.10,
    active_weeks=0.10,
)


def load(repo: str | None = None) -> dict:
    """从项目配置目录读取三份 YAML。"""
    cfg = {}
    for name in ("roster", "areas", "weights"):
        source = (ROOT / "config" / f"{name}.yaml").read_text()
        cfg.update(yaml.safe_load(source) or {})
    meta = cfg.setdefault("meta", {})
    meta.setdefault("repo", "vllm-project/vllm-ascend")
    path = repo or os.getenv("VLLM_ASCEND_REPO") or meta.get("local_path", "")
    if not path or not (Path(path).expanduser() / ".git").exists():
        raise ValueError("仓库路径无效，请修改 config/roster.yaml:meta.local_path 或指定 --repo")
    cfg["path"] = Path(path).expanduser().resolve()
    cfg["groups"] = GROUPS | cfg.get("groups", {})
    area_defaults = {
        k: {"label": label, "priority": (i + 1) * 10, "path_patterns": []}
        for i, (k, label) in enumerate((GROUPS | {"other": "其他/公共"}).items())
    }
    cfg["areas"] = {k: defaults | cfg.get("areas", {}).get(k, {}) for k, defaults in area_defaults.items()}
    cfg.setdefault("members", [])
    for m in cfg["members"]:
        m.setdefault("aliases", [])
        m.setdefault("group", None)
        # 兼容单组写法；统一成列表，支持一人多组
        if not isinstance(m.get("groups"), list):
            m["groups"] = [m["group"]] if m.get("group") else []
        m["groups"] = [g for g in m["groups"] if g]
        m.setdefault("until", None)
        m.setdefault("empno", "")
    return cfg


def window(n: int, today: date) -> list[date]:
    """返回含本周的连续周一起点。"""
    if n < 1:
        raise ValueError("--weeks 必须为正整数")
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(weeks=i) for i in reversed(range(n))]


def atomic(path: Path, data: dict) -> None:
    """在目标目录内写临时文件后原子替换。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            out.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

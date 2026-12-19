"""按路径分类并标记排除项。"""

import re
from functools import lru_cache


class Areas:
    def __init__(self, cfg: dict):
        rules = cfg.get("areas", {})
        self.order = sorted(rules, key=lambda k: rules[k].get("priority", 99))
        self.patterns = {k: self.regex(rules[k].get("path_patterns", [])) for k in self.order}
        self.filters = [
            self.regex(cfg.get(k, [])) for k in ("exclude_paths", "test_path_patterns", "doc_path_patterns")
        ]

    @staticmethod
    def regex(patterns: list) -> re.Pattern:
        return re.compile("|".join(patterns) or "(?!)", re.I)

    @lru_cache(maxsize=32768)
    def classify(self, path: str) -> tuple:
        """返回区域、模块、排除、测试和文档标记。"""
        area = next((k for k, pattern in self.patterns.items() if pattern.search(path)), "other")
        return area, "/".join(path.split("/")[:2]), *(bool(p.search(path)) for p in self.filters)

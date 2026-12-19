"""按登录名、匿名邮箱和别名归并，保留未归属作者。"""

import re
from collections import Counter


def compact(s: str) -> str:
    return re.sub(r"[\s._-]", "", s.casefold())


def suggest(local: str, members: list) -> str | None:
    """按姓和名首字母提出唯一候选。"""
    candidates = []
    for m in members:
        login = re.sub(r"\d+$", "", compact(m["github"]))
        for size in range(3, min(6, len(login) - 1) + 1):
            surname, initials = login[-size:], login[:-size]
            if len(initials) <= 2 and re.fullmatch(surname + "[a-z]*".join(initials) + "[a-z]*[0-9]*", local):
                candidates.append(m["github"])
                break
    return candidates[0] if len(candidates) == 1 else None


def resolve(name: str, email: str, members: list) -> tuple:
    """按阶段匹配；同阶段歧义保留给人工处理。"""
    local, _, domain = email.casefold().partition("@")
    norm = lambda s: re.sub("[-_]", "", s.casefold())
    names = [compact(name), compact(local)]
    for method, confidence, hits in (
        ("login", 1.0, [m for m in members if norm(m["github"]) == norm(name)]),
        (
            "noreply",
            1.0,
            [
                m
                for m in members
                if domain == "users.noreply.github.com"
                and re.sub(r"^\d+\+", "", local) == m["github"].casefold()
            ],
        ),
        (
            "alias",
            0.9,
            [m for m in members if any(compact(a) and compact(a) in s for a in m["aliases"] for s in names)],
        ),
    ):
        if hits:
            return (hits[0]["github"], method, confidence) if len(hits) == 1 else (None, None, 0)
    return None, None, 0


def assign(commits: list, members: list) -> tuple[dict, list]:
    """标注提交并生成可核查的逐作者记录。"""
    counts = Counter((c["author_name"], c["author_email"]) for c in commits)
    mapping, records, unknown = {}, {m["github"]: [] for m in members}, []
    for (name, email), count in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        login, method, confidence = resolve(name, email, members)
        mapping[name, email] = login
        row = dict(name=name, email=email, commits=count)
        if login:
            records[login].append(dict(**row, matched_by=method, confidence=confidence))
        else:
            unknown.append(dict(**row, suggest=suggest(compact(email.split("@")[0]), members)))
    for c in commits:
        c["login"] = mapping[c["author_name"], c["author_email"]]
    return records, unknown[:30]

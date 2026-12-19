"""GitHub 全量与计数采集，失败时保留 Git 结果。"""

import json
import os
import shutil
import subprocess
import time
from datetime import datetime

import requests

from .config import ROOT, TZ, atomic

CACHE = ROOT / ".cache"
TTL = 86400


def read_cache(name: str) -> dict:
    try:
        data = json.loads((CACHE / name).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def local_day(stamp: str | None) -> str | None:
    return datetime.fromisoformat(stamp).astimezone(TZ).date().isoformat() if stamp else None


def credentials() -> tuple[bool, str | None]:
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if shutil.which("gh"):
        try:
            if subprocess.run(["gh", "auth", "status"], capture_output=True, timeout=4).returncode == 0:
                return True, token
        except subprocess.TimeoutExpired:
            pass
    return bool(token), token


def api_get(path: str, token: str | None) -> dict | list:
    if shutil.which("gh"):
        result = subprocess.run(["gh", "api", path], capture_output=True, timeout=15, check=True)
        return json.loads(result.stdout)
    response = requests.get(
        "https://api.github.com/" + path.lstrip("/"), headers={"Authorization": f"Bearer {token}"}, timeout=8
    )
    response.raise_for_status()
    return response.json()


def pages(path: str, token: str | None):
    """逐页读取，允许调用方在更新水位之前终止。"""
    sep = "&" if "?" in path else "?"
    page = 1
    while True:
        batch = api_get(f"{path}{sep}per_page=100&page={page}", token)
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def pull_detail(base: str, item: dict, token: str | None) -> dict:
    path = base + "/" + str(item["number"])
    detail = api_get(path, token)
    events = []
    for r in pages(path + "/reviews", token):
        if r.get("submitted_at") and r.get("user"):
            events.append(
                dict(
                    login=r["user"]["login"],
                    date=local_day(r["submitted_at"]),
                    comments=int(bool((r.get("body") or "").strip())),
                    review=True,
                )
            )
    for r in pages(path + "/comments", token):
        if r.get("user"):
            events.append(
                dict(login=r["user"]["login"], date=local_day(r["created_at"]), comments=1, review=False)
            )
    return dict(
        number=item["number"],
        title=detail["title"],
        login=detail["user"]["login"],
        created_at=local_day(detail["created_at"]),
        merged_at=local_day(detail["merged_at"]),
        add=detail["additions"],
        **{"del": detail["deletions"]},
        updated_at=item["updated_at"],
        reviews=events,
    )


def authenticated(repo: str, start: str, token: str | None) -> list:
    name = "github_pulls.json"
    cache = read_cache(name)
    if cache.get("repo") != repo or cache.get("start", "9999") > start:
        cache = dict(repo=repo, start=start, items={}, time=0)
    if time.time() - cache["time"] < TTL:
        return list(cache["items"].values())
    base = f"repos/{repo}/pulls"
    watermark = cache.get("watermark", "")
    latest = watermark
    for item in pages(base + "?state=closed&sort=updated&direction=desc", token):
        stamp = item["updated_at"]
        if local_day(stamp) < start or stamp < watermark:
            break
        latest = max(stamp, latest)
        key = str(item["number"])
        if cache["items"].get(key, {}).get("updated_at") != stamp:
            cache["items"][key] = pull_detail(base, item, token)
            if len(cache["items"]) % 50 == 0:
                atomic(CACHE / name, cache)
    cache.update(watermark=latest, time=time.time())
    atomic(CACHE / name, cache)
    return list(cache["items"].values())


def search_counts(repo: str, start: str, members: list) -> tuple:
    name = "github_search.json"
    cache = read_cache(name)
    rows, warning = {}, []
    previous = 0
    for m in members:
        login = m["github"]
        rows[login] = {}
        for key, qualifier in (("opened", "author"), ("reviewed", "reviewed-by")):
            query = f"repo:{repo} is:pr {qualifier}:{login} created:>={start}"
            item = cache.get(query, {})
            if time.time() - item.get("time", 0) >= TTL:
                for attempt in range(3):
                    time.sleep(max(0, previous + 6.5 - time.monotonic()))
                    previous = time.monotonic()
                    try:
                        response = requests.get(
                            "https://api.github.com/search/issues",
                            params={"q": query, "per_page": 1},
                            timeout=4,
                        )
                        if response.status_code in (403, 429, 502, 503) and attempt < 2:
                            time.sleep(2**attempt)
                            continue
                        response.raise_for_status()
                        value = response.json()
                        count = None if value.get("incomplete_results") else value["total_count"]
                        item = dict(count=count, time=time.time())
                        cache[query] = item
                        atomic(CACHE / name, cache)
                        break
                    except (requests.RequestException, ValueError, KeyError):
                        warning.append("GitHub 搜索失败或限流，未获取的计数显示为 —")
                        # 断网后仍保留后续成员的有效缓存。
                        break
                if warning:
                    break
            rows[login][key] = item.get("count")
        if warning:
            break
    if warning:
        for m in members:
            login = m["github"]
            for key, qualifier in (("opened", "author"), ("reviewed", "reviewed-by")):
                item = cache.get(f"repo:{repo} is:pr {qualifier}:{login} created:>={start}", {})
                if time.time() - item.get("time", 0) < TTL:
                    rows.setdefault(login, {})[key] = item["count"]
    return rows, warning


def collect(cfg: dict, start: str, skip: bool) -> dict:
    if skip:
        return dict(authed=False, warnings=["已跳过 GitHub 采集，评审指标不可得"])
    authed = False
    try:
        authed, token = credentials()
        repo = cfg["meta"]["repo"]
        if authed:
            return dict(authed=True, pulls=authenticated(repo, start, token), warnings=[])
        rows, warnings = search_counts(repo, start, cfg["members"])
        return dict(
            authed=False,
            search=rows,
            warnings=["GitHub 未认证，仅提供可取得的搜索计数，周评审与评审意见不可得"] + warnings,
        )
    except Exception as e:
        return dict(
            authed=authed, warnings=[f"GitHub 采集未完成（{type(e).__name__}），使用本地 Git，评审指标不可得"]
        )

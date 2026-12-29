# -*- coding: utf-8 -*-
"""检查 GitHub 上是否有新版本（仅用标准库，网络失败时不会抛异常）。

注意：GitHub 的 releases API 对未登录用户只能访问公开仓库。如果仓库是私有的，
接口会返回 404，此时 reason="unavailable"，界面会提示手动前往发布页查看。
"""
import json
import os
import re
import urllib.error
import urllib.request

REPO = "liao924/pdf-seal-tool"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"


def parse_version(text):
    """把 'v1.2.3' / '1.2.3' 解析成可比较的整数元组。"""
    nums = re.findall(r"\d+", str(text or ""))
    return tuple(int(n) for n in nums[:3])


def is_newer(latest, current):
    """latest 是否比 current 新。版本号按数字逐段比较。"""
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def fetch_latest(timeout=5, api_url=None):
    """请求 GitHub 最新 Release。

    成功返回 {"ok": True, "tag": ..., "url": ..., "notes": ...}；
    失败返回 {"ok": False, "reason": "unavailable" | "network"}。
    """
    url = api_url or os.getenv("PDF_SEAL_UPDATE_URL") or API_URL
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "PDF-Seal-Tool",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        reason = "unavailable" if e.code in (403, 404) else "network"
        return {"ok": False, "reason": reason}
    except Exception:
        return {"ok": False, "reason": "network"}
    tag = data.get("tag_name") or ""
    if not tag:
        return {"ok": False, "reason": "unavailable"}
    return {
        "ok": True,
        "tag": tag,
        "url": data.get("html_url") or RELEASES_URL,
        "notes": data.get("body") or "",
    }

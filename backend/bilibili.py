import re
from typing import Any

import httpx

BILI_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
}

BVID_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
SHORT_URL_RE = re.compile(r"https?://b23\.tv/[0-9A-Za-z]+")


async def extract_bvid(url_or_text: str) -> str:
    text = (url_or_text or "").strip()
    if not text:
        raise ValueError("请输入 B 站视频链接或 BV 号")

    match = BVID_RE.search(text)
    if match:
        return match.group(1)

    short_match = SHORT_URL_RE.search(text)
    if short_match:
        short_url = short_match.group(0)
        async with httpx.AsyncClient(
            timeout=15.0, follow_redirects=True, headers=BILI_HEADERS, trust_env=False
        ) as client:
            resp = await client.get(short_url)
            final_url = str(resp.url)
            match = BVID_RE.search(final_url)
            if match:
                return match.group(1)

    raise ValueError("未能从输入中识别出有效的 B 站 BV 号或链接")


async def fetch_video_info(url_or_text: str, cookie: str | None = None) -> dict[str, Any]:
    bvid = await extract_bvid(url_or_text)
    headers = dict(BILI_HEADERS)
    if cookie and cookie.strip():
        headers["Cookie"] = cookie.strip()

    async with httpx.AsyncClient(timeout=15.0, headers=headers, trust_env=False) as client:
        view_resp = await client.get(
            "https://api.bilibili.com/x/web-interface/view",
            params={"bvid": bvid},
        )
        view_resp.raise_for_status()
        view_json = view_resp.json()
        if view_json.get("code") != 0:
            raise RuntimeError(f"获取视频信息失败: {view_json.get('message') or view_json.get('code')}")

        data = view_json.get("data") or {}
        aid = data.get("aid")
        title = data.get("title", "")
        pic = data.get("pic", "")
        if pic.startswith("http://"):
            pic = "https://" + pic[len("http://") :]
        desc = data.get("desc", "") or ""
        owner_name = (data.get("owner") or {}).get("name", "")
        pages = [
            {"page": p.get("page"), "part": p.get("part", "")}
            for p in (data.get("pages") or [])
            if p.get("part")
        ]

        pinned_comment = ""
        comment_note = ""
        if aid:
            try:
                reply_resp = await client.get(
                    "https://api.bilibili.com/x/v2/reply",
                    params={"type": 1, "oid": aid, "pn": 1, "ps": 20, "sort": 2},
                )
                reply_json = reply_resp.json()
                if reply_json.get("code") == 0:
                    rdata = reply_json.get("data") or {}
                    top_upper = (rdata.get("upper") or {}).get("top")
                    if not top_upper:
                        top_upper = (rdata.get("top") or {}).get("upper")
                    if top_upper:
                        pinned_comment = ((top_upper.get("content") or {}).get("message") or "").strip()
                    else:
                        comment_note = "该视频暂无 UP 主置顶评论"
                else:
                    comment_note = (
                        f"评论区接口受限（code={reply_json.get('code')}），"
                        "可尝试填入 B 站 Cookie 或手动复制置顶评论粘贴解析"
                    )
            except Exception as exc:
                comment_note = f"获取置顶评论失败（{exc}），可手动复制评论粘贴解析"

    return {
        "bvid": bvid,
        "aid": aid,
        "title": title,
        "pic": pic,
        "desc": desc,
        "owner": owner_name,
        "pages": pages,
        "pinned_comment": pinned_comment,
        "comment_note": comment_note,
    }


async def fetch_image_bytes(url: str) -> tuple[bytes, str]:
    target = url.strip()
    if target.startswith("//"):
        target = "https:" + target
    elif target.startswith("http://"):
        target = "https://" + target[len("http://") :]

    async with httpx.AsyncClient(
        timeout=20.0, follow_redirects=True, headers=BILI_HEADERS, trust_env=False
    ) as client:
        resp = await client.get(target)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
        return resp.content, content_type

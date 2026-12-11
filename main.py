import asyncio
import json
import threading
import webbrowser
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.bilibili import fetch_image_bytes, fetch_video_info
from backend.netease import ncm_client
from backend.parser import parse_from_video, parse_song_list

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Bili2NCM", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class BiliParseRequest(BaseModel):
    url: str
    cookie: str | None = None


class ParseTextRequest(BaseModel):
    text: str


class SongMatchItem(BaseModel):
    title: str = ""
    artist: str = ""
    query: str = ""


class MatchSongsRequest(BaseModel):
    songs: list[SongMatchItem]


class CookieLoginRequest(BaseModel):
    cookie: str


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/bili/parse")
async def api_bili_parse(req: BiliParseRequest) -> dict[str, Any]:
    try:
        video = await fetch_video_info(req.url, req.cookie)
        parsed = parse_from_video(video)
        return {
            "video": {
                "bvid": video["bvid"],
                "aid": video["aid"],
                "title": video["title"],
                "pic": video["pic"],
                "owner": video["owner"],
                "comment_note": video["comment_note"],
                "page_count": len(video["pages"]),
            },
            **parsed,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"解析 B 站视频失败: {exc}") from exc


@app.post("/api/parse-text")
async def api_parse_text(req: ParseTextRequest) -> dict[str, Any]:
    songs = parse_song_list(req.text)
    return {"songs": songs}


@app.get("/api/proxy-image")
async def api_proxy_image(url: str = Query(..., min_length=1)) -> Response:
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("//")):
        raise HTTPException(status_code=400, detail="无效的图片链接")
    try:
        content, content_type = await fetch_image_bytes(url)
        return Response(content=content, media_type=content_type)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"加载图片失败: {exc}") from exc


@app.get("/api/ncm/status")
async def api_ncm_status() -> dict[str, Any]:
    return await ncm_client.get_login_status()


@app.post("/api/ncm/qr/create")
async def api_ncm_qr_create() -> dict[str, str]:
    try:
        return await ncm_client.create_qr_login()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"生成二维码失败: {exc}") from exc


@app.get("/api/ncm/qr/check")
async def api_ncm_qr_check(unikey: str = Query(..., min_length=1)) -> dict[str, Any]:
    try:
        return await ncm_client.check_qr_login(unikey)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"检查扫码状态失败: {exc}") from exc


@app.post("/api/ncm/logout")
async def api_ncm_logout() -> dict[str, bool]:
    ncm_client.logout()
    return {"ok": True}


@app.post("/api/ncm/login/cookie")
async def api_ncm_login_cookie(req: CookieLoginRequest) -> dict[str, Any]:
    try:
        user = await ncm_client.login_with_cookie(req.cookie)
        return {"ok": True, "user": user}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cookie 登录失败: {exc}") from exc


@app.post("/api/ncm/match")
async def api_ncm_match(req: MatchSongsRequest) -> dict[str, Any]:
    semaphore = asyncio.Semaphore(5)

    async def match_one(item: SongMatchItem) -> list[dict[str, Any]]:
        query = item.query.strip() or f"{item.title} {item.artist}".strip()
        if not query:
            return []
        async with semaphore:
            try:
                candidates = await ncm_client.search_song(query, limit=5)
                if not candidates and item.title.strip() and item.title.strip() != query:
                    candidates = await ncm_client.search_song(item.title.strip(), limit=5)
                return candidates
            except Exception:
                return []

    results = await asyncio.gather(*(match_one(song) for song in req.songs))
    return {"matches": results}


@app.post("/api/ncm/playlist/create")
async def api_ncm_playlist_create(
    name: str = Form(...),
    track_ids: str = Form(...),
    cover_url: str | None = Form(None),
    cover_file: UploadFile | None = File(None),
) -> dict[str, Any]:
    status = await ncm_client.get_login_status()
    if not status.get("logged_in"):
        raise HTTPException(status_code=401, detail="请先扫码登录网易云音乐")

    try:
        parsed_ids = json.loads(track_ids)
        if not isinstance(parsed_ids, list):
            raise ValueError("track_ids 必须是数组")
        ids = [int(x) for x in parsed_ids if x]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"歌曲 ID 参数无效: {exc}") from exc

    if not ids:
        raise HTTPException(status_code=400, detail="请至少选择一首已匹配的歌曲")

    cover_bytes: bytes | None = None
    if cover_file is not None and cover_file.filename:
        cover_bytes = await cover_file.read()
    elif cover_url and cover_url.strip():
        try:
            cover_bytes, _ = await fetch_image_bytes(cover_url.strip())
        except Exception:
            cover_bytes = None

    try:
        return await ncm_client.create_playlist(name=name, track_ids=ids, cover_bytes=cover_bytes)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


if __name__ == "__main__":
    host = "127.0.0.1"
    port = 8765
    threading.Timer(1.2, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    uvicorn.run(app, host=host, port=port, log_level="info")

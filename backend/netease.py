import base64
import io
import json
import random
import re
import string
import unicodedata
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import qrcode
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from PIL import Image

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
COOKIE_FILE = DATA_DIR / "ncm_cookies.json"

PRESET_KEY = b"0CoJUm6Qyw8W8jud"
IV = b"0102030405060708"
MODULUS = int(
    "00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7b725"
    "152b3ab17a876aea8a5aa76d2e417629ec4ee341f56135fccf695280104e0312"
    "ecbda92557c93870114af6c9d05c4f7f0c3685b7a46bee255932575cce10b424"
    "d813cfe4875d3e82047b97ddef52741d546b8e289dc6935b3ece0462db0a22b8e7",
    16,
)
PUBKEY = 0x10001
BASE62 = string.ascii_letters + string.digits

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def normalize_text(text: str) -> str:
    """Normalize fancy Unicode letters (e.g. mathematical bold italic) and strip non-BMP emoji."""
    normalized = unicodedata.normalize("NFKC", text or "")
    filtered = "".join(c for c in normalized if ord(c) <= 0xFFFF and c not in ("\ufe0f", "\u200d"))
    return re.sub(r"\s+", " ", filtered).strip()


def sanitize_playlist_name(name: str) -> str:
    return normalize_text(name)[:40] or "B站导入歌单"


def _aes_cbc_base64(plaintext: bytes, key: bytes) -> str:
    cipher = AES.new(key, AES.MODE_CBC, IV)
    encrypted = cipher.encrypt(pad(plaintext, AES.block_size))
    return base64.b64encode(encrypted).decode("utf-8")


def weapi_encrypt(payload: dict[str, Any]) -> dict[str, str]:
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    secret_key = "".join(random.choice(BASE62) for _ in range(16))
    first_pass = _aes_cbc_base64(text, PRESET_KEY).encode("utf-8")
    params = _aes_cbc_base64(first_pass, secret_key.encode("utf-8"))
    reversed_key_int = int.from_bytes(secret_key[::-1].encode("utf-8"), "big")
    enc_sec_key = f"{pow(reversed_key_int, PUBKEY, MODULUS):0256x}"
    return {"params": params, "encSecKey": enc_sec_key}


class NetEaseClient:
    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.cookies: dict[str, str] = {}
        self._load_cookies()

    def _load_cookies(self) -> None:
        if COOKIE_FILE.exists():
            try:
                data = json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.cookies = {str(k): str(v) for k, v in data.items()}
            except Exception:
                self.cookies = {}

    def _save_cookies(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        COOKIE_FILE.write_text(
            json.dumps(self.cookies, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _merge_set_cookies(self, response: httpx.Response) -> bool:
        changed = False
        for header_val in response.headers.get_list("set-cookie"):
            parsed = SimpleCookie()
            parsed.load(header_val)
            for name, morsel in parsed.items():
                if morsel.value != self.cookies.get(name):
                    self.cookies[name] = morsel.value
                    changed = True
        for name, value in response.cookies.items():
            if value != self.cookies.get(name):
                self.cookies[name] = value
                changed = True
        if changed:
            self._save_cookies()
        return changed

    async def weapi_post(
        self,
        path: str,
        data: dict[str, Any] | None = None,
        extra_cookies: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload = dict(data or {})
        csrf = self.cookies.get("__csrf", "")
        if csrf and "csrf_token" not in payload:
            payload["csrf_token"] = csrf

        encrypted = weapi_encrypt(payload)
        url = f"https://music.163.com{path}"
        if csrf:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}csrf_token={quote(csrf)}"

        headers = {
            "User-Agent": USER_AGENT,
            "Referer": "https://music.163.com/",
            "Origin": "https://music.163.com",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        req_cookies = {**(extra_cookies or {}), **self.cookies}

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, trust_env=False) as client:
            resp = await client.post(url, data=encrypted, headers=headers, cookies=req_cookies)
            self._merge_set_cookies(resp)
            resp.raise_for_status()
            return resp.json()

    async def get_login_status(self) -> dict[str, Any]:
        if not self.cookies.get("MUSIC_U"):
            return {"logged_in": False, "user_id": None, "nickname": None, "avatar": None}
        try:
            res = await self.weapi_post("/weapi/w/nuser/account/get", {})
            profile = res.get("profile")
            account = res.get("account")
            if res.get("code") == 200 and profile:
                return {
                    "logged_in": True,
                    "user_id": profile.get("userId") or (account or {}).get("id"),
                    "nickname": profile.get("nickname") or "网易云用户",
                    "avatar": profile.get("avatarUrl") or "",
                }
        except Exception:
            pass
        return {"logged_in": False, "user_id": None, "nickname": None, "avatar": None}

    async def create_qr_login(self) -> dict[str, str]:
        res = await self.weapi_post("/weapi/login/qrcode/unikey", {"type": 1})
        if res.get("code") == -462:
            raise RuntimeError(
                "当前网络触发了网易云风控（-462），可关闭代理后重试，或切换到「Cookie 登录」"
            )
        unikey = res.get("unikey")
        if not unikey:
            raise RuntimeError(f"获取登录二维码失败: {res}")

        qr_url = f"https://music.163.com/login?codekey={unikey}"
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(qr_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#111827", back_color="#ffffff")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        qr_base64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return {"unikey": unikey, "qr_base64": f"data:image/png;base64,{qr_base64}"}

    async def check_qr_login(self, unikey: str) -> dict[str, Any]:
        res = await self.weapi_post("/weapi/login/qrcode/client/login", {"type": 1, "key": unikey})
        code = res.get("code")
        if code == 800:
            return {"status": "expired", "code": code, "message": "二维码已过期，请刷新"}
        if code == 801:
            return {"status": "waiting", "code": code, "message": "请使用网易云音乐 App 扫码"}
        if code == 802:
            return {
                "status": "scanned",
                "code": code,
                "message": "已扫码，请在手机上确认登录",
                "nickname": res.get("nickname", ""),
                "avatar": res.get("avatarUrl", ""),
            }
        if code == 803:
            self._save_cookies()
            user = await self.get_login_status()
            return {"status": "confirmed", "code": code, "message": "登录成功", "user": user}
        return {"status": "unknown", "code": code, "message": res.get("message") or "未知状态"}

    def logout(self) -> None:
        self.cookies = {}
        if COOKIE_FILE.exists():
            COOKIE_FILE.unlink()

    async def login_with_cookie(self, cookie_str: str) -> dict[str, Any]:
        raw = (cookie_str or "").strip()
        if not raw:
            raise ValueError("请输入 Cookie 或 MUSIC_U")

        parsed: dict[str, str] = {}
        if "=" in raw:
            for part in raw.split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    k = k.strip()
                    v = v.strip()
                    if k:
                        parsed[k] = v
        else:
            parsed["MUSIC_U"] = raw

        if not parsed.get("MUSIC_U"):
            raise ValueError("未检测到 MUSIC_U 字段，请检查输入的 Cookie 是否完整")

        self.cookies.update(parsed)
        self._save_cookies()
        status = await self.get_login_status()
        if not status.get("logged_in"):
            self.logout()
            raise ValueError("Cookie 无效或已过期，请检查 MUSIC_U 是否完整")
        return status

    async def search_song(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        clean_query = normalize_text(query)
        if not clean_query:
            return []
        res = await self.weapi_post(
            "/weapi/cloudsearch/get/web",
            {"s": clean_query, "type": 1, "limit": limit, "offset": 0, "total": True},
        )
        songs = (res.get("result") or {}).get("songs") or []
        if not songs:
            async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
                fb = await client.post(
                    "https://music.163.com/api/search/get/web",
                    data={"s": clean_query, "type": 1, "limit": limit, "offset": 0},
                    headers={"User-Agent": USER_AGENT, "Referer": "https://music.163.com/"},
                )
                if fb.status_code == 200:
                    songs = (fb.json().get("result") or {}).get("songs") or []
        results: list[dict[str, Any]] = []
        for s in songs[:limit]:
            artist_list = s.get("ar") or s.get("artists") or []
            artists = ", ".join(a.get("name", "") for a in artist_list if a.get("name"))
            album = (s.get("al") or s.get("album") or {}).get("name", "")
            results.append(
                {
                    "id": s.get("id"),
                    "name": s.get("name", ""),
                    "artists": artists,
                    "album": album,
                    "duration_ms": s.get("dt") or s.get("duration") or 0,
                    "fee": s.get("fee", 0),
                }
            )
        return results

    async def _upload_playlist_cover(self, playlist_id: int, cover_bytes: bytes) -> bool:
        img = Image.open(io.BytesIO(cover_bytes))
        if img.mode != "RGB":
            img = img.convert("RGB")
        # Crop/resize cleanly to max 1080px while preserving aspect or square fit
        img.thumbnail((1080, 1080), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=92)
        jpg_bytes = out.getvalue()

        token_res = await self.weapi_post(
            "/weapi/nos/token/alloc",
            {
                "bucket": "yyimgs",
                "ext": "jpg",
                "filename": "cover.jpg",
                "local": False,
                "nos_product": 0,
                "return_body": '{"code":200,"size":"$(ObjectSize)"}',
                "type": "other",
            },
        )
        result = token_res.get("result") or {}
        object_key = result.get("objectKey")
        token = result.get("token")
        doc_id = result.get("docId")
        if not (object_key and token and doc_id):
            return False

        upload_url = (
            f"https://nosup-hz1.127.net/yyimgs/{object_key}"
            "?offset=0&complete=true&version=1.0"
        )
        headers = {
            "x-nos-token": token,
            "Content-Type": "image/jpeg",
            "User-Agent": USER_AGENT,
        }
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as client:
            up_resp = await client.post(upload_url, content=jpg_bytes, headers=headers)
            if up_resp.status_code >= 400:
                return False

        update_res = await self.weapi_post(
            "/weapi/playlist/cover/update",
            {"id": playlist_id, "coverImgId": doc_id},
        )
        return update_res.get("code") == 200

    async def create_playlist(
        self,
        name: str,
        track_ids: list[int],
        cover_bytes: bytes | None = None,
    ) -> dict[str, Any]:
        clean_name = sanitize_playlist_name(name)
        create_res = await self.weapi_post(
            "/weapi/playlist/create",
            {"name": clean_name, "privacy": 0, "type": "NORMAL"},
            extra_cookies={"os": "pc"},
        )
        if create_res.get("code") != 200:
            msg = create_res.get("message") or create_res.get("msg") or str(create_res)
            raise RuntimeError(f"创建歌单失败: {msg}")

        playlist_id = create_res.get("id") or (create_res.get("playlist") or {}).get("id")
        if not playlist_id:
            raise RuntimeError(f"未获取到新歌单 ID: {create_res}")

        added_count = 0
        add_errors: list[str] = []
        # NetEase prepends added tracks; reversing preserves display order.
        ordered_ids = list(reversed([int(tid) for tid in track_ids if tid]))
        chunk_size = 100
        # Upload tail chunks first so head tracks end up at the top.
        chunks = [ordered_ids[i : i + chunk_size] for i in range(0, len(ordered_ids), chunk_size)]
        for chunk in chunks:
            str_ids = [str(x) for x in chunk]
            add_res = await self.weapi_post(
                "/weapi/playlist/manipulate/tracks",
                {
                    "op": "add",
                    "pid": str(playlist_id),
                    "trackIds": json.dumps(str_ids),
                    "imme": "true",
                },
            )
            if add_res.get("code") == 512:
                add_res = await self.weapi_post(
                    "/weapi/playlist/manipulate/tracks",
                    {
                        "op": "add",
                        "pid": str(playlist_id),
                        "trackIds": json.dumps(str_ids + str_ids),
                        "imme": "true",
                    },
                )

            ok = add_res.get("code") == 200 or (add_res.get("body") or {}).get("code") == 200
            if ok:
                added_count += len(chunk)
            else:
                print(f"[NCM add tracks failed] pid={playlist_id} resp={add_res}")
                code = add_res.get("code")
                msg = add_res.get("message") or add_res.get("msg") or "未知错误"
                add_errors.append(f"code={code}, message={msg}")

        add_error = "；".join(add_errors)

        cover_uploaded = False
        cover_message = ""
        if cover_bytes:
            try:
                cover_uploaded = await self._upload_playlist_cover(int(playlist_id), cover_bytes)
                if not cover_uploaded:
                    cover_message = "歌单已创建，但封面上传未成功，可在网易云内手动修改"
            except Exception as exc:
                cover_uploaded = False
                cover_message = f"歌单已创建，但封面上传失败: {exc}"

        return {
            "playlist_id": int(playlist_id),
            "url": f"https://music.163.com/#/playlist?id={playlist_id}",
            "added_count": added_count,
            "add_error": add_error,
            "cover_uploaded": cover_uploaded,
            "cover_message": cover_message,
        }


ncm_client = NetEaseClient()

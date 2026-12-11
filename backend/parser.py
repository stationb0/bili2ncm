import re
import unicodedata
from typing import Any

URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
LEADING_TS_RE = re.compile(
    r"^\s*(?:[\[\(【]?\d{1,2}:\d{2}(?::\d{2})?[\]\)】]?)\s*[-–—~·.:：|]*\s*"
)
TRAILING_TS_RE = re.compile(r"\s*[\[\(【]?\d{1,2}:\d{2}(?::\d{2})?[\]\)】]?\s*$")
LEADING_NUM_RE = re.compile(
    r"^\s*(?:[Pp]\d+\s*[-–—.:：、)\s]+|\(?\d{1,3}\)?\s*[.、:：\)\]-]\s*|[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳]\s*)"
)
GUILLEMET_RE = re.compile(r"《([^》]+)》")
SEPARATOR_RE = re.compile(r"\s+(?:-|—|–|/|by|BY)\s+|\s*[-—–]\s*")

NOISE_KEYWORDS = (
    "三连",
    "一键三连",
    "关注",
    "投币",
    "点赞",
    "收藏",
    "转发",
    "歌单",
    "bgm",
    "如下",
    "封面",
    "侵权",
    "仅供",
    "侵删",
    "求个",
    "感谢",
    "合集",
    "目录",
    "时间轴",
    "列表",
    "网易云",
    "qq音乐",
    "酷狗",
)


def _normalize_text(text: str) -> str:
    """Convert fancy Unicode fonts (e.g. mathematical bold italic) to standard ASCII and drop emoji."""
    normalized = unicodedata.normalize("NFKC", text or "")
    return "".join(c for c in normalized if ord(c) <= 0xFFFF and c not in ("\ufe0f", "\u200d"))


def _is_noise_line(raw_line: str, cleaned_line: str) -> bool:
    if not cleaned_line or len(cleaned_line) <= 1:
        return True
    if URL_RE.fullmatch(raw_line.strip()):
        return True
    lower = cleaned_line.lower()
    has_separator = bool(SEPARATOR_RE.search(cleaned_line) or GUILLEMET_RE.search(cleaned_line))
    if not has_separator:
        for kw in NOISE_KEYWORDS:
            if kw in lower:
                return True
        if cleaned_line.endswith((":", "：")):
            return True
    return False


def _strip_prefixes(line: str) -> str:
    prev = None
    cur = line.strip()
    while cur != prev:
        prev = cur
        cur = LEADING_TS_RE.sub("", cur).strip()
        cur = LEADING_NUM_RE.sub("", cur).strip()
    cur = TRAILING_TS_RE.sub("", cur).strip()
    return cur


def _split_title_artist(text: str) -> tuple[str, str]:
    # Handle 《Song》 - Artist or Artist 《Song》
    g_match = GUILLEMET_RE.search(text)
    if g_match:
        song_in_brackets = g_match.group(1).strip()
        rest = (text[: g_match.start()] + " " + text[g_match.end() :]).strip()
        rest = re.sub(r"^[-—–/|byBY:：\s]+|[-—–/|byBY:：\s]+$", "", rest).strip()
        if song_in_brackets:
            return song_in_brackets, rest

    parts = SEPARATOR_RE.split(text, maxsplit=1)
    if len(parts) == 2:
        left, right = parts[0].strip(), parts[1].strip()
        # Strip wrapping quotes/brackets on title
        left = left.strip("《》「」『』\"' ")
        right = right.strip("《》「」『』\"' ")
        if left and right:
            return left, right

    return text.strip("《》「」『』\"' "), ""


def parse_song_list(text: str) -> list[dict[str, str]]:
    if not text or not text.strip():
        return []

    songs: list[dict[str, str]] = []
    seen: set[str] = set()

    for raw in text.splitlines():
        raw_stripped = _normalize_text(raw).strip()
        if not raw_stripped:
            continue
        cleaned = _strip_prefixes(raw_stripped)
        cleaned = URL_RE.sub("", cleaned).strip()
        if _is_noise_line(raw_stripped, cleaned):
            continue

        title, artist = _split_title_artist(cleaned)
        if not title:
            continue

        query = f"{title} {artist}".strip() if artist else title
        dedup_key = f"{title.lower()}::{artist.lower()}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        songs.append(
            {
                "title": title,
                "artist": artist,
                "query": query,
                "raw": raw_stripped,
            }
        )

    return songs


def parse_from_video(video_info: dict[str, Any]) -> dict[str, Any]:
    pinned_text = video_info.get("pinned_comment") or ""
    desc_text = video_info.get("desc") or ""
    pages = video_info.get("pages") or []
    pages_text = "\n".join(p.get("part", "") for p in pages if p.get("part")) if len(pages) > 1 else ""

    pinned_songs = parse_song_list(pinned_text)
    desc_songs = parse_song_list(desc_text)
    pages_songs = parse_song_list(pages_text) if pages_text else []

    if len(pinned_songs) >= 2:
        default_source = "pinned_comment"
        default_songs = pinned_songs
    elif desc_songs:
        default_source = "desc"
        default_songs = desc_songs
    elif pages_songs:
        default_source = "pages"
        default_songs = pages_songs
    elif pinned_songs:
        default_source = "pinned_comment"
        default_songs = pinned_songs
    else:
        default_source = "pinned_comment" if pinned_text else "desc"
        default_songs = []

    return {
        "default_source": default_source,
        "songs": default_songs,
        "sources": {
            "pinned_comment": {"text": pinned_text, "songs": pinned_songs},
            "desc": {"text": desc_text, "songs": desc_songs},
            "pages": {"text": pages_text, "songs": pages_songs},
        },
    }

import concurrent.futures
import os
import re
import time
import urllib.request
from datetime import datetime, timezone

# ==========================================
# ১০-১৫টি M3U সোর্স লিংক এখানে বসান
# ==========================================
M3U_SOURCES = [
    "https://raw.githubusercontent.com/Mrbotrx/BD-OTT-PLAYLIST/refs/heads/main/output/BD-KB-IT.m3u",  # 1
    "https://raw.githubusercontent.com/Mrbotrx/BD-OTT-PLAYLIST/refs/heads/main/india/India_vip.m3u",  # 2
    "https://raw.githubusercontent.com/Mrbotrx/VIP-m3u-playlist/refs/heads/main/Vip%20playlists/vip_kbpro.m3u8",  # 3
    "https://raw.githubusercontent.com/Mrbotrx/Ayna_Ott-V2/refs/heads/main/Playlist/bdottkbprotv.m3u",  # 4
    "https://raw.githubusercontent.com/saeidrahmanbd/BDIX-IPTV/refs/heads/main/IPTV-Playlist.m3u",  # 5
    "https://raw.githubusercontent.com/saeidrahmanbd/BDIX-IPTV/refs/heads/main/International-Playlist.m3u",  # 6
    "https://iptv-org.github.io/iptv/countries/bd.m3u",  # 7
    "https://iptv-org.github.io/iptv/countries/in.m3u",  # 8
    "https://raw.githubusercontent.com/iptvmaxmupro/Iptvmaxm3upro/refs/heads/main/BDIX%20SUPER%20FAST%20SERVER%20%F0%9F%94%A5%F0%9F%94%A5.m3u",  # 9
    "",  # 10
    "",  # 11
    "",  # 12
    "",  # 13
    "",  # 14
    "",  # 15
]

# ==========================================
# আউটপুট ফাইল, গ্রুপ ও কাস্টম লোগো সেটিংস
# ==========================================
OUT_ALL_PATH = "playlists/working_all.m3u"
OUT_CUSTOM_LOGO_PATH = "playlists/working_custom_logo.m3u"
OUT_SINGLE_GROUP_PATH = "playlists/working_single_group.m3u"

BACKUP_GROUP_NAME = "Backup"
SINGLE_GROUP_NAME = "All Channels"
CUSTOM_LOGO_URL = "https://tinyurl.com/mr2dec8v"

# সূক্ষ্ম ও কড়া চেকিংয়ের জন্য সেটিংস
REQUEST_TIMEOUT = 8
MAX_WORKERS = 20
MIN_STREAM_BYTES = 512

DEAD_PAGE_MARKERS = (
    "<html",
    "<!doctype html",
    "404 not found",
    "403 forbidden",
    "502 bad gateway",
    "503 service unavailable",
    "stream offline",
    "channel offline",
    "access denied",
    "token expired",
    "invalid token",
)


def normalize_channel_key(name: str) -> str:
    t = (name or "").lower()
    t = re.sub(r"\b(hd|fhd|uhd|4k|sd|hevc|h265|live|bd|tv|channel)\b", " ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def token_expired(url: str) -> bool:
    m = re.search(r"[?&]e=(\d+)", url or "")
    return bool(m) and int(m.group(1)) < time.time()


def has_session_param(url: str) -> bool:
    return "nimblesessionid" in (url or "").lower()


def looks_like_fake_response(raw_bytes: bytes) -> bool:
    if not raw_bytes:
        return True
    sample = raw_bytes[:4096].decode("utf-8", errors="ignore").lower()
    return any(marker in sample for marker in DEAD_PAGE_MARKERS)


def has_valid_hls_content(text_sample: str) -> bool:
    if not text_sample.strip():
        return False
    has_tag = (
        "#EXTM3U" in text_sample
        or "#EXTINF" in text_sample
        or "#EXT-X-STREAM-INF" in text_sample
        or "#EXT-X-TARGETDURATION" in text_sample
    )
    has_media_uri = bool(
        re.search(r"(?im)^[^\r\n#][^\r\n]*(\.m3u8|\.ts|\.m4s|\.aac|\.mp4|http)", text_sample)
    )
    return has_tag and has_media_uri


def is_working(url: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    if token_expired(url) or has_session_param(url):
        return False

    headers = {
        "User-Agent": "VLC/3.0.20 LibVLC/3.0.20",
        "Accept": "*/*",
    }

    try:
        req = urllib.request.Request(
            url,
            headers={**headers, "Range": "bytes=0-4095"},
        )
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if status not in (200, 206):
                return False

            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype:
                return False

            data = resp.read(4096)
            if not data or looks_like_fake_response(data):
                return False

            text_sample = data.decode("utf-8", errors="ignore")
            lower_url = url.lower()

            if ".m3u8" in lower_url or "mpegurl" in ctype or "#EXTM3U" in text_sample:
                return has_valid_hls_content(text_sample)

            return len(data) >= MIN_STREAM_BYTES
    except Exception:
        return False


def parse_m3u_source(url: str) -> list[dict]:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "VLC/3.0.20 LibVLC/3.0.20", "Accept": "*/*"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"⚠️ Source error ({url}): {type(e).__name__}")
        return []

    items = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#EXTINF"):
            name_m = re.search(r'tvg-name="([^"]*)"', line)
            logo_m = re.search(r'tvg-logo="([^"]*)"', line)
            group_m = re.search(r'group-title="([^"]*)"', line)
            comma_name = line.split(",")[-1].strip() if "," in line else ""

            name = (name_m.group(1) if name_m else "") or comma_name
            logo = logo_m.group(1).strip() if logo_m else ""
            group = group_m.group(1).strip() if group_m else "General"

            if i + 1 < len(lines):
                stream_url = lines[i + 1].strip()
                if name and stream_url and not stream_url.startswith("#"):
                    items.append(
                        {
                            "name": name.strip(),
                            "logo": logo,
                            "group": group or "General",
                            "url": stream_url,
                        }
                    )
            i += 2
        else:
            i += 1
    return items


def write_m3u(
    path: str,
    channels: list[dict],
    force_custom_logo: bool,
    override_group: str | None = None,
):
    now = datetime.now(timezone.utc)
    lines = [
        "#EXTM3U",
        f"# Last Updated (UTC): {now.strftime('%Y-%m-%d %H:%M')}",
        "",
    ]
    for ch in channels:
        logo = CUSTOM_LOGO_URL if (force_custom_logo and CUSTOM_LOGO_URL) else ch["logo"]
        group = override_group if override_group else ch["group"]
        lines.append(
            f'#EXTINF:-1 tvg-name="{ch["name"]}" tvg-logo="{logo}" group-title="{group}",{ch["name"]}'
        )
        lines.append(ch["url"])

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).strip() + "\n")
    print(f"💾 Saved {len(channels)} channels -> {path}")


def main():
    active_sources = [u.strip() for u in M3U_SOURCES[:15] if u and u.strip()]
    print(f"📥 Active sources: {len(active_sources)}")

    raw_items = []
    for idx, src in enumerate(active_sources, 1):
        chs = parse_m3u_source(src)
        print(f"   Source #{idx}: {len(chs)} channels")
        raw_items.extend(chs)

    unique_urls = list({item["url"] for item in raw_items if item["url"]})
    print(f"🔍 Carefully verifying {len(unique_urls)} unique stream URLs...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        status_map = dict(zip(unique_urls, ex.map(is_working, unique_urls)))

    working_items = [item for item in raw_items if status_map.get(item["url"], False)]
    print(f"✅ Verified working channels: {len(working_items)}")

    seen_keys = set()
    seen_urls = set()
    organized = []

    for item in working_items:
        if item["url"] in seen_urls:
            continue
        seen_urls.add(item["url"])

        key = normalize_channel_key(item["name"]) or item["name"].lower().strip()
        ch_copy = dict(item)
        if key in seen_keys:
            ch_copy["group"] = BACKUP_GROUP_NAME
        else:
            seen_keys.add(key)

        organized.append(ch_copy)

    # ১. অরজিনাল লোগো ও সোর্স/Backup গ্রুপসহ ফাইল
    write_m3u(OUT_ALL_PATH, organized, force_custom_logo=False)

    # ২. কাস্টম লোগোসহ ফাইল
    write_m3u(OUT_CUSTOM_LOGO_PATH, organized, force_custom_logo=True)

    # ৩. অরজিনাল লোগো ও সব চ্যানেল একটি মাত্র ক্যাটাগরিতে ("All Channels") ফাইল
    write_m3u(
        OUT_SINGLE_GROUP_PATH,
        organized,
        force_custom_logo=False,
        override_group=SINGLE_GROUP_NAME,
    )


if __name__ == "__main__":
    main()

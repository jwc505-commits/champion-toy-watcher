import hashlib
import json
import os
import re
import time
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://championtoys142000.bvshop.tw"
EXTRA_URLS = [
    # 若有特價分類網址，可加在這裡，例如：
    # "https://championtoys142000.bvshop.tw/categories/...",
]
NTFY_TOPIC = "my-champion-toy"
KEYWORDS = [
    "特價", "出清", "優惠", "折扣", "活動", "限時",
    "福利品", "福袋", "官網限定", "秒殺", "搶購", "現貨", "下殺",
]
RESTOCK_KEYWORDS = ["補貨", "到貨", "重新上架", "恢復供應"]
STATE_FILE = "notified_items.json"
MAX_ALERTS_PER_RUN = 5
COOLDOWN_HOURS = 6


def _normalize_space(text):
    return " ".join((text or "").split())


def load_state():
    state = {"legacy": set(), "items": {}}
    if not os.path.exists(STATE_FILE):
        return state
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return state

    if isinstance(raw, list):
        state["legacy"] = set(str(x) for x in raw)
        return state

    if isinstance(raw, dict):
        state["legacy"] = set(str(x) for x in raw.get("legacy", []))
        items = raw.get("items", {})
        if isinstance(items, dict):
            state["items"] = items
    return state


def save_state(state):
    payload = {
        "legacy": sorted(state["legacy"]),
        "items": state["items"],
    }
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def send_ntfy(title, message, link=BASE_URL):
    try:
        resp = requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message.encode("utf-8"),
            headers={
                "Title": title.encode("utf-8"),
                "Click": link,
                "Tags": "bell",
            },
            timeout=15,
        )
        resp.raise_for_status()
        return True
    except Exception as e:
        print(f"推播發送失敗: {e}")
        return False


def extract_candidate_info(a_tag):
    parts = []
    txt = _normalize_space(a_tag.get_text(" ", strip=True))
    if txt:
        parts.append(txt)

    for attr in ("title", "aria-label"):
        val = _normalize_space(a_tag.get(attr))
        if val:
            parts.append(val)

    for img in a_tag.find_all("img"):
        for attr in ("alt", "title"):
            val = _normalize_space(img.get(attr))
            if val:
                parts.append(val)

    context_chunks = []
    node = a_tag
    for _ in range(2):
        parent = node.parent
        if parent is None:
            break
        ptxt = _normalize_space(parent.get_text(" ", strip=True))
        if ptxt and len(ptxt) <= 220:
            context_chunks.append(ptxt)
        node = parent

    merged_text = " / ".join(dict.fromkeys(parts))[:160]
    context_blob = " | ".join(dict.fromkeys(parts + context_chunks))

    # 擷取價格、折數與庫存狀態訊號，讓改價或補貨能改變指紋
    prices = re.findall(r"(?:NT\$|\$|＄)?\s*\d[\d,]{1,6}", context_blob)
    discounts = re.findall(r"\d{1,2}\s*折|\d{1,2}\s*%\s*OFF", context_blob, re.I)
    stock_flags = [k for k in RESTOCK_KEYWORDS + ["售完", "缺貨", "已售罄", "現貨"] if k in context_blob]

    signal_str = "|".join([
        merged_text,
        ",".join(prices[:4]),
        ",".join(discounts[:3]),
        ",".join(sorted(set(stock_flags))),
    ])
    fingerprint = hashlib.sha256(signal_str.encode("utf-8")).hexdigest()[:12]

    price_summary = " / ".join(dict.fromkeys(prices[:2]))
    stock_summary = "、".join(dict.fromkeys(stock_flags))
    extras = [x for x in (price_summary, stock_summary) if x]
    display_msg = f"{merged_text} [{ ' | '.join(extras) }]" if extras else merged_text

    return merged_text, context_blob, fingerprint, display_msg[:220]


def should_notify(state, full_link, merged_text, fingerprint, has_restock_signal, now_ts):
    legacy_key = f"{merged_text}|{full_link}"
    prev = state["items"].get(full_link)

    if prev is None:
        # 首次遇到舊版已記錄的完全相同字串，先靜默納入新指紋避免一次洗版
        if legacy_key in state["legacy"]:
            state["items"][full_link] = {"fp": fingerprint, "ts": now_ts}
            return False, "legacy_migrated"
        return True, "new"

    if prev.get("fp") == fingerprint:
        return False, "unchanged"

    elapsed_hours = (now_ts - prev.get("ts", 0)) / 3600
    if elapsed_hours < COOLDOWN_HOURS and not has_restock_signal:
        return False, "cooldown"

    return True, "updated"


def check_site():
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }
    targets = [BASE_URL] + [u for u in EXTRA_URLS if u]
    state = load_state()
    now_ts = int(time.time())
    candidates = []

    for target_url in targets:
        try:
            resp = requests.get(target_url, headers=headers, timeout=20)
            resp.raise_for_status()
        except Exception as e:
            print(f"連線或抓取網站失敗 ({target_url}): {e}")
            continue

        resp.encoding = resp.apparent_encoding or "utf-8"
        html = resp.text
        soup = BeautifulSoup(html, "html.parser")
        anchors = soup.find_all("a", href=True)
        print(f"[{target_url}] status={resp.status_code} len={len(html)} links={len(anchors)}")

        for a in anchors:
            href = a["href"].strip()
            if not href or href.startswith(("javascript:", "mailto:", "#")):
                continue
            merged_text, context_blob, fingerprint, display_msg = extract_candidate_info(a)
            if len(merged_text) < 2:
                continue
            if not any(kw in context_blob for kw in KEYWORDS):
                continue

            full_link = href if href.startswith("http") else requests.compat.urljoin(target_url, href)
            has_restock = any(k in context_blob for k in RESTOCK_KEYWORDS)
            ok, reason = should_notify(state, full_link, merged_text, fingerprint, has_restock, now_ts)
            if ok:
                candidates.append((full_link, fingerprint, display_msg, reason))

    if not candidates:
        save_state(state)
        print("檢查完成，目前沒有新的或有變動的特價活動項目。")
        return

    sent_count = 0
    for full_link, fingerprint, display_msg, reason in candidates[:MAX_ALERTS_PER_RUN]:
        prefix = "【補貨/變動】" if reason == "updated" else ""
        if send_ntfy("高雄冠軍玩具特價通知", f"{prefix}{display_msg}", full_link):
            state["items"][full_link] = {"fp": fingerprint, "ts": now_ts}
            sent_count += 1

    save_state(state)
    print(f"已發送 {sent_count} 則通知（待發送候選 {len(candidates)} 筆）")


if __name__ == "__main__":
    check_site()

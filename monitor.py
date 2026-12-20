import json
import os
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
STATE_FILE = "notified_items.json"
MAX_ALERTS_PER_RUN = 5


def load_notified():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def save_notified(notified_set):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(notified_set)), f, ensure_ascii=False, indent=2)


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


def extract_candidate_text(a_tag):
    parts = []
    txt = " ".join(a_tag.get_text(" ", strip=True).split())
    if txt:
        parts.append(txt)

    for attr in ("title", "aria-label"):
        val = (a_tag.get(attr) or "").strip()
        if val:
            parts.append(val)

    for img in a_tag.find_all("img"):
        for attr in ("alt", "title"):
            val = (img.get(attr) or "").strip()
            if val:
                parts.append(val)

    # 往上補抓一層父容器的簡短文字，避免卡片標題在 <a> 外面
    parent = a_tag.parent
    if parent is not None:
        ptxt = " ".join(parent.get_text(" ", strip=True).split())
        if ptxt and len(ptxt) <= 120:
            parts.append(ptxt)

    merged = " / ".join(dict.fromkeys(parts))
    return merged[:160]


def check_site():
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }
    targets = [BASE_URL] + [u for u in EXTRA_URLS if u]
    notified = load_notified()
    new_alerts = []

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
            text = extract_candidate_text(a)
            if len(text) < 2:
                continue
            if any(kw in text for kw in KEYWORDS):
                full_link = href if href.startswith("http") else requests.compat.urljoin(target_url, href)
                item_id = f"{text}|{full_link}"
                if item_id not in notified:
                    new_alerts.append((item_id, text, full_link))

    if new_alerts:
        sent_count = 0
        for item_id, text, link in new_alerts[:MAX_ALERTS_PER_RUN]:
            if send_ntfy("高雄冠軍玩具特價通知", text, link):
                notified.add(item_id)
                sent_count += 1
        save_notified(notified)
        print(f"已發送 {sent_count} 則新通知（共偵測到 {len(new_alerts)} 筆未記錄項目）")
    else:
        print("檢查完成，目前沒有新的特價活動項目。")


if __name__ == "__main__":
    check_site()

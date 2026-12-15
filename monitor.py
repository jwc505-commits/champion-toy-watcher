import json
import os
import requests
from bs4 import BeautifulSoup

URL = "https://championtoys142000.bvshop.tw"
NTFY_TOPIC = "my-champion-toy"
KEYWORDS = ["特價", "出清", "優惠", "折扣", "活動", "限時", "福利品", "福袋"]
STATE_FILE = "notified_items.json"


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


def send_ntfy(title, message, link=URL):
    try:
        requests.post(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=message.encode("utf-8"),
            headers={
                "Title": title.encode("utf-8"),
                "Click": link,
                "Tags": "bell",
            },
            timeout=15,
        )
    except Exception as e:
        print(f"推播發送失敗: {e}")


def check_site():
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    try:
        resp = requests.get(URL, headers=headers, timeout=20)
        resp.raise_for_status()
    except Exception as e:
        print(f"連線或抓取網站失敗 ({URL}): {e}")
        return

    resp.encoding = resp.apparent_encoding or "utf-8"
    soup = BeautifulSoup(resp.text, "html.parser")
    notified = load_notified()
    new_alerts = []

    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text().split())
        href = a["href"].strip()
        if not text or len(text) < 4:
            continue
        if any(kw in text for kw in KEYWORDS):
            full_link = href if href.startswith("http") else requests.compat.urljoin(URL, href)
            item_id = f"{text}|{full_link}"
            if item_id not in notified:
                notified.add(item_id)
                new_alerts.append((text, full_link))

    if new_alerts:
        for text, link in new_alerts[:5]:
            send_ntfy("高雄冠軍玩具特價通知", text, link)
        save_notified(notified)
        print(f"已發送 {len(new_alerts[:5])} 則新通知")
    else:
        print("檢查完成，目前沒有新的特價活動項目。")


if __name__ == "__main__":
    check_site()

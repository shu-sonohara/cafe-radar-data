"""RSS候補の選別: 処理済み除外・古い記事の除外・同一話題の束ね。

毎朝のルーチン報告で繰り返し挙がった問題への対策:
- GoogleニュースRSSは2013〜2025年の古い記事を大量に返す（420件中約300件）
- 同じ店が5〜10媒体に再配信され、同じ話題を何度も裏取りしていた
- 処理済みの記録がなく、3日分の候補を毎朝また最初から走査していた

`python -m src.candidates todo` が data/candidates_todo.json を書き、
LLMはそれだけを見ればよい。構造化が終わったら
`python -m src.candidates mark-reviewed` で処理済みに記録する。
"""
import argparse
import json
import re
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from src.merge import name_contains
from src.normalize import key_name, normalize_name

RAW_PATH = "data/raw_candidates.json"
TODO_PATH = "data/candidates_todo.json"
REVIEWED_PATH = "data/reviewed_urls.json"
PENDING_PATH = "data/pending.json"
INCOMING_DIR = "data/incoming"
PENDING_MAX_DAYS = 60      # これを過ぎても日付が確定しない保留は諦める
_PAREN_MARKS = re.compile(r"[（()）【】\[\]]")
PENDING_MAX_ATTEMPTS = 4   # 保留はこの回数まで。超えたら打ち切る（進展のない候補を持ち回らない）
KNOWN_MIN_LEN = 5          # 既収録ヒントに使う店名の最小文字数（短い店名の誤ヒット防止）
KNOWN_MAX = 3
MAX_AGE_DAYS = 60          # これより古い記事は「新規オープン」の候補にしない
REVIEWED_KEEP_DAYS = 45    # 処理済み記録の保持期間（raw側の保持3日より十分長ければよい）
DUP_TITLE_SIM = 0.8

_OUTLET_SUFFIX = re.compile(r"\s+[-–—|｜]\s+[^-–—|｜]{1,40}$")


def strip_outlet(title: str) -> str:
    """GoogleニュースRSSのタイトル末尾「 - 媒体名」を落とす。"""
    return _OUTLET_SUFFIX.sub("", title).strip()


def parse_published(published: str):
    """RFC822形式（Thu, 20 Aug 2026 06:05:00 GMT）→ 'YYYY-MM-DD'。解析不能はNone。"""
    if not published:
        return None
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            return datetime.strptime(published.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def drop_stale(candidates: list, today: str, max_age_days: int = MAX_AGE_DAYS) -> list:
    """記事日付が max_age_days より古い候補を落とす（取得時に使う）。日付不明は残す。"""
    cutoff = (date.fromisoformat(today) - timedelta(days=max_age_days)).isoformat()
    out = []
    for c in candidates:
        pub = parse_published(c.get("published", ""))
        if pub is not None and pub < cutoff:
            continue
        out.append(c)
    return out


def known_hints(title: str, known_items: list) -> list:
    """候補タイトルに、既収録アイテムの店名（括弧を除いて KNOWN_MIN_LEN 文字以上）が
    含まれていれば、その name・address・period を返す。候補URLはほぼ Googleニュースの
    中間URLで既収録の sources と照合できないため、店名で見分ける。"""
    key = normalize_name(strip_outlet(title))
    hits, seen = [], set()
    for item in known_items:
        k = key_name(item["name"])
        if len(k) < KNOWN_MIN_LEN or k in seen or k not in key:
            continue
        seen.add(k)
        hits.append({"name": item["name"], "address": item["address"], "period": item["period"]})
        if len(hits) >= KNOWN_MAX:
            break
    return hits


def select_todo(candidates: list, reviewed_urls: set, today: str,
                max_age_days: int = MAX_AGE_DAYS, known_items: list = None) -> list:
    cutoff = (date.fromisoformat(today) - timedelta(days=max_age_days)).isoformat()
    fresh = []
    for c in candidates:
        if c["url"] in reviewed_urls:
            continue
        pub = parse_published(c.get("published", ""))
        if pub is not None and pub < cutoff:
            continue
        fresh.append({**c, "published_date": pub})

    # 新しい順に並べ、同じ話題（タイトル類似）は最初の1件に束ねる
    fresh.sort(key=lambda c: c["published_date"] or "0000-00-00", reverse=True)
    kept: list = []
    for c in fresh:
        key = normalize_name(strip_outlet(c["title"]))
        for k in kept:
            if SequenceMatcher(None, key, k["_key"]).ratio() >= DUP_TITLE_SIM:
                k["also_urls"].append(c["url"])
                break
        else:
            kept.append({**c, "_key": key, "also_urls": []})
    for k in kept:
        del k["_key"]
        k["known"] = known_hints(k["title"], known_items or [])
    return kept


def _load(path: str, default):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _write(path: str, data) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _due_pending(today: str) -> tuple[list, list]:
    """保留のうち再確認期日が来たもの（due）と、残す保留（keep）に分ける。
    初出から PENDING_MAX_DAYS を過ぎたものは諦めて捨てる。
    閉じた保留（closed_at あり）は todo に出さないが、同じ店が再び保留されたときに
    初出日と回数を引き継げるよう、掃除の期日までは keep に残す。"""
    give_up = (date.fromisoformat(today) - timedelta(days=PENDING_MAX_DAYS)).isoformat()
    due, keep = [], []
    for e in _load(PENDING_PATH, []):
        if e["first_seen"] < give_up:
            continue
        is_due = e["hold_until"] <= today and not e.get("closed_at")
        (due if is_due else keep).append(e)
    return due, keep


def _load_known_items() -> list:
    items: list = []
    for p in sorted(Path(INCOMING_DIR).glob("*.json")):
        items.extend(json.loads(p.read_text(encoding="utf-8")))
    return items


def cmd_todo(today: str) -> int:
    raw = _load(RAW_PATH, [])
    reviewed = _load(REVIEWED_PATH, {})
    todo = select_todo(raw, set(reviewed), today, known_items=_load_known_items())
    due, keep = _due_pending(today)
    # 保留の再確認分は処理済みかどうかに関係なく先頭に出す
    resurfaced = [{
        "source": "pending:再確認", "title": e["title"], "url": e["url"], "also_urls": [],
        "published": "", "published_date": e["first_seen"], "seen_at": e["first_seen"],
        "summary": f"【保留の再確認・{e.get('attempts', 1)}回目】{e['note']}（初出 {e['first_seen']}）",
        "known": [],
    } for e in due]
    _write(PENDING_PATH, due + keep)
    _write(TODO_PATH, resurfaced + todo)
    print(f"候補 {len(raw)} 件 → 処理済み除外・{MAX_AGE_DAYS}日超除外・同話題束ね → 要確認 {len(todo)} 件"
          + (f" ＋ 保留の再確認 {len(due)} 件" if due else ""))
    return len(todo) + len(due)


def _same_pending(e: dict, url: str, title: str) -> bool:
    """同じ候補の保留か。URL一致のほか、別の記事URLで保留し直された同じ店も拾う。"""
    if e["url"] == url:
        return True
    return any(_title_match(a, b) for a in _title_variants(e["title"])
               for b in _title_variants(title))


def _title_variants(title: str) -> set:
    """保留タイトルの比較用の形: 括弧の記号だけ外したものと、括弧書きごと外したもの。
    「the coffee.（ザ・コーヒー）新宿御苑前」「ザ・コーヒー 新宿御苑前」「the coffee.（新宿御苑前）」
    が別々に保留された実例への対策。"""
    flat = normalize_name(_PAREN_MARKS.sub("", title))
    return {v for v in (flat, key_name(title)) if len(v) >= KNOWN_MIN_LEN}


def _title_match(a: str, b: str) -> bool:
    short, long_ = sorted((a, b), key=len)
    return short in long_ or SequenceMatcher(None, a, b).ratio() >= DUP_TITLE_SIM


def cmd_hold(today: str, url: str, title: str, note: str, days: int = 7) -> bool:
    """日付未確定などで今日は採用できない有望候補を保留し、days 日後に再確認させる。

    同じ候補（URL一致・タイトル類似）が保留済み・閉じ済みなら、それを引き継ぐ:
    first_seen は古いほうを保ち、attempts（保留回数）を1増やす。同じ店の重複エントリは1つに束ねる。
    attempts が PENDING_MAX_ATTEMPTS に達していたら再保留せず打ち切る（False を返す）。"""
    pending = _load(PENDING_PATH, [])
    hold_until = (date.fromisoformat(today) + timedelta(days=days)).isoformat()
    same = [e for e in pending if _same_pending(e, url, title)]
    if not same:
        pending.append({"url": url, "title": title, "note": note, "first_seen": today,
                        "hold_until": hold_until, "attempts": 1})
        _write(PENDING_PATH, pending)
        print(f"保留: {title} → {hold_until} に再確認")
        return True
    entry = same[0]
    entry["first_seen"] = min(e["first_seen"] for e in same)
    attempts = max(e.get("attempts", 1) for e in same)
    pending = [e for e in pending if e is entry or e not in same]
    if attempts >= PENDING_MAX_ATTEMPTS:
        entry.update(attempts=attempts, closed_at=today)
        _write(PENDING_PATH, pending)
        print(f"打ち切り: {title}（初出 {entry['first_seen']}・{attempts}回）"
              " — 再保留しません。進展があれば通常の候補として再登場します")
        return False
    entry.update(title=title, note=note, hold_until=hold_until, attempts=attempts + 1)
    entry.pop("closed_at", None)
    _write(PENDING_PATH, pending)
    print(f"保留: {title} → {hold_until} に再確認（{attempts + 1}回目・初出 {entry['first_seen']}）")
    return True


def cmd_mark_reviewed(today: str) -> int:
    reviewed = _load(REVIEWED_PATH, {})
    keep_after = (date.fromisoformat(today) - timedelta(days=REVIEWED_KEEP_DAYS)).isoformat()
    reviewed = {u: d for u, d in reviewed.items() if d >= keep_after}
    for c in _load(TODO_PATH, []):
        reviewed[c["url"]] = today
        for u in c.get("also_urls", []):
            reviewed[u] = today
    _write(REVIEWED_PATH, reviewed)
    # 今日再確認した保留は、再保留（hold で hold_until が未来に更新済み）でなければ閉じる。
    # 削除はしない: 後から同じ店が保留されたときに初出日と回数を引き継ぐため
    # （60日の掃除は todo 生成時の _due_pending が行う）
    pending = _load(PENDING_PATH, [])
    for e in pending:
        if e["hold_until"] <= today and not e.get("closed_at"):
            e["closed_at"] = today
    _write(PENDING_PATH, pending)
    _write(TODO_PATH, [])
    print(f"処理済みURL {len(reviewed)} 件を記録")
    return len(reviewed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["todo", "mark-reviewed", "hold"])
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--url", help="hold: 候補のURL")
    ap.add_argument("--title", help="hold: 店名/イベント名")
    ap.add_argument("--note", default="", help="hold: 未確定の理由と分かっていること")
    ap.add_argument("--days", type=int, default=7, help="hold: 何日後に再確認するか")
    args = ap.parse_args()
    if args.command == "todo":
        cmd_todo(args.today)
    elif args.command == "hold":
        if not (args.url and args.title):
            ap.error("hold には --url と --title が必要です")
        cmd_hold(args.today, args.url, args.title, args.note, args.days)
    else:
        cmd_mark_reviewed(args.today)


if __name__ == "__main__":
    main()

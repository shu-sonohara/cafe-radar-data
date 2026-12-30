"""data/incoming/*.json への安全な追記。

毎朝のルーチンがその場しのぎのPythonで追記していたため、
- 2026-08-21: 上書きで8件消失
- 2026-08-26/29: 再シリアライズで2700行の無意味な差分
が起きた。追記はこのコマンドに一本化する:

    python -m src.incoming append data/incoming/rss_structured.json new_items.json

検証（仕様§4.1）→ 対象エリアの確認 → 既存との重複をスキップ → 追記。
既存アイテムは一切変更せず、ファイルが縮むことはない。

重複判定（2026-12 改修）は配信側（src.normalize.dedupe_by_key / src.merge）と同じ考え方:
- duplicate: 店名＋住所の正規化一致、または「括弧を除いた店名＋番地まで」の一致。
  同じ番地で、店名の一方が他方を含む／popup・event で開始日・終了日が完全一致、も duplicate
- near_duplicate: 同じ番地で店名の類似度が高いが上に当たらないもの。別の店の可能性が
  あるので追加はするが、店名の組を表示して人が確認できるようにする
"""
import argparse
import json
from pathlib import Path

from src.merge import SIM_THRESHOLD, name_contains, name_similarity
from src.models import in_area, validate_item
from src.normalize import (has_block_number, key_address, key_name,
                           normalize_address, normalize_name)


def _key(item: dict) -> str:
    return f"{normalize_name(item['name'])}|{normalize_address(item['address'])}"


def _loose_key(item: dict) -> str:
    return f"{key_name(item['name'])}|{key_address(item['address'])}"


def _same_period_event(a: dict, b: dict) -> bool:
    if a["type"] not in ("popup", "event") or b["type"] not in ("popup", "event"):
        return False
    pa, pb = a["period"], b["period"]
    return pa["start"] is not None and pa["end"] is not None and pa == pb


def append_items(path: str, new_items: list, notes: list = None) -> dict:
    """notes を渡すと、invalid の理由と near_duplicate の店名の組が文字列で入る。"""
    notes = notes if notes is not None else []
    target = Path(path)
    existing = json.loads(target.read_text(encoding="utf-8")) if target.exists() else []
    known = {_key(i) for i in existing} | {_loose_key(i) for i in existing}
    by_addr: dict = {}
    for i in existing:
        by_addr.setdefault(key_address(i["address"]), []).append(i)
    stats = {"added": 0, "duplicate": 0, "invalid": 0, "near_duplicate": 0}
    for item in new_items:
        item = dict(item)
        item.setdefault("id", "")
        item.setdefault("lat", None)
        item.setdefault("lng", None)
        errors = validate_item(item)
        if errors:
            stats["invalid"] += 1
            notes.append(f"invalid: {item.get('name', '?')} — {'; '.join(errors)}")
            continue
        if not in_area(item["address"]):
            stats["invalid"] += 1
            notes.append(f"invalid: {item['name']} — エリア外または都県名なし: {item['address']}")
            continue
        if _key(item) in known or _loose_key(item) in known:
            stats["duplicate"] += 1
            continue
        addr = key_address(item["address"])
        neighbors = by_addr.get(addr, []) if has_block_number(item["address"]) else []
        if any(name_contains(e["name"], item["name"]) or _same_period_event(e, item)
               for e in neighbors):
            stats["duplicate"] += 1
            continue
        similar = [e["name"] for e in neighbors
                   if name_similarity(e["name"], item["name"]) > SIM_THRESHOLD]
        if similar:
            stats["near_duplicate"] += 1
            notes.append(f"near_duplicate: 「{item['name']}」は既収録の「{similar[0]}」と"
                         f"同じ番地で店名が似ています（追加済み。同じ店なら報告に書く）")
        known.update((_key(item), _loose_key(item)))
        by_addr.setdefault(addr, []).append(item)
        existing.append(item)
        stats["added"] += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["append"])
    ap.add_argument("target", help="data/incoming/rss_structured.json など")
    ap.add_argument("source", help="追記するアイテム配列のJSONファイル")
    args = ap.parse_args()
    new_items = json.loads(Path(args.source).read_text(encoding="utf-8"))
    notes: list = []
    stats = append_items(args.target, new_items, notes)
    print(json.dumps({"target": args.target, **stats}, ensure_ascii=False))
    for n in notes:
        print(n)
    if stats["invalid"]:
        print("※ invalid はスキーマ違反（仕様§4.1）か対象エリア外。理由を直して、その件だけ再実行してください")


if __name__ == "__main__":
    main()

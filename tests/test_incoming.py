import json
from pathlib import Path

from src.incoming import append_items

ITEM = {
    "type": "new_cafe", "genre": ["カフェ"], "name": "八三六", "area": "谷中",
    "address": "東京都台東区谷中3-13-2", "lat": None, "lng": None,
    "period": {"start": "2026-06-11", "end": None},
    "confidence": "official", "sources": ["https://o.example.com"],
    "summary": "古民家カフェ", "collected_at": "2026-08-29",
}


def test_append_creates_file_and_adds_valid_items(tmp_path):
    target = tmp_path / "rss_structured.json"
    result = append_items(str(target), [ITEM])
    assert result == {"added": 1, "duplicate": 0, "invalid": 0, "near_duplicate": 0}
    assert json.loads(target.read_text(encoding="utf-8"))[0]["name"] == "八三六"


def test_append_skips_duplicates_by_name_and_address(tmp_path):
    target = tmp_path / "rss_structured.json"
    append_items(str(target), [ITEM])
    dup = {**ITEM, "name": "八三六（Hachi San Roku）"}          # 表記ゆれ
    same_key = {**ITEM, "address": "東京都台東区谷中３丁目１３−２"}  # 住所の全角
    result = append_items(str(target), [same_key, dup])
    # 2026-12 改修: 括弧書きだけ違う店名も配信側と同じく重複とみなす（以前は added だった）
    assert result["duplicate"] == 2 and result["added"] == 0
    assert len(json.loads(target.read_text(encoding="utf-8"))) == 1


def test_append_rejects_invalid_and_keeps_existing(tmp_path):
    target = tmp_path / "rss_structured.json"
    append_items(str(target), [ITEM])
    bad = {**ITEM, "name": "出典なし", "address": "東京都北区1-1", "sources": []}
    result = append_items(str(target), [bad])
    assert result == {"added": 0, "duplicate": 0, "invalid": 1, "near_duplicate": 0}
    assert len(json.loads(target.read_text(encoding="utf-8"))) == 1


def test_append_preserves_existing_formatting(tmp_path):
    target = tmp_path / "rss_structured.json"
    append_items(str(target), [ITEM])
    before = target.read_text(encoding="utf-8")
    other = {**ITEM, "name": "別の店", "address": "東京都渋谷区1-1"}
    append_items(str(target), [other])
    after = target.read_text(encoding="utf-8")
    assert after.startswith(before[:-3])  # 既存部分は末尾の "]" 直前まで一致（再整形しない）


def test_append_never_shrinks_file_on_empty_input(tmp_path):
    target = tmp_path / "rss_structured.json"
    append_items(str(target), [ITEM])
    append_items(str(target), [])
    assert len(json.loads(target.read_text(encoding="utf-8"))) == 1


# --- 2026-12 改修 A-2: 対象エリアの入口チェック ---

def test_append_rejects_out_of_area_and_missing_prefecture(tmp_path):
    target = tmp_path / "x.json"
    notes = []
    bad = [{**ITEM, "name": "鎌倉の店", "address": "神奈川県鎌倉市小町1-1-1"},
           {**ITEM, "name": "県名なし", "address": "横浜市西区みなとみらい2-3-1"}]
    result = append_items(str(target), bad, notes)
    assert result["invalid"] == 2 and result["added"] == 0
    assert all("エリア外または都県名なし" in n for n in notes)


def test_append_accepts_tokyo_yokohama_kawasaki(tmp_path):
    target = tmp_path / "x.json"
    ok = [{**ITEM, "name": "横浜の店", "address": "神奈川県横浜市西区みなとみらい2丁目3-1"},
          {**ITEM, "name": "川崎の店", "address": "神奈川県川崎市中原区小杉町3-472"},
          ITEM]
    assert append_items(str(target), ok)["added"] == 3


# --- 2026-12 改修 B-2: 配信側と同じ基準の重複判定 ---

def test_append_duplicate_when_only_building_and_parenthetical_differ(tmp_path):
    target = tmp_path / "x.json"
    a = {**ITEM, "name": "スイーツビュッフェ ストロベリーパーク",
         "address": "東京都港区台場1丁目9-1 ヒルトン東京お台場3階"}
    b = {**ITEM, "name": "スイーツビュッフェ ストロベリーパーク（ヒルトン東京お台場）",
         "address": "東京都港区台場1-9-1"}
    append_items(str(target), [a])
    assert append_items(str(target), [b])["duplicate"] == 1


def test_append_duplicate_rule_works_for_kanagawa_addresses(tmp_path):
    target = tmp_path / "x.json"
    a = {**ITEM, "name": "ベイサイドカフェ", "address": "神奈川県横浜市西区みなとみらい2-3-1 クイーンズタワーA 1F"}
    b = {**ITEM, "name": "ベイサイドカフェ（横浜）", "address": "神奈川県横浜市西区みなとみらい2丁目3-1"}
    append_items(str(target), [a])
    assert append_items(str(target), [b])["duplicate"] == 1


def test_append_duplicate_when_name_contained_at_same_block(tmp_path):
    target = tmp_path / "x.json"
    a = {**ITEM, "name": "JM Coffee Ginza Lounge", "address": "東京都中央区銀座6-10-1 GINZA SIX 4F"}
    b = {**ITEM, "name": "JM COFFEE", "address": "東京都中央区銀座6-10-1"}
    append_items(str(target), [a])
    assert append_items(str(target), [b])["duplicate"] == 1


def test_append_duplicate_same_period_event_at_same_block(tmp_path):
    target = tmp_path / "x.json"
    ev = {**ITEM, "type": "popup", "period": {"start": "2026-12-01", "end": "2026-12-25"},
          "address": "東京都千代田区丸の内1-9-1"}
    append_items(str(target), [{**ev, "name": "リラックマ×SASUKE カフェ"}])
    assert append_items(str(target), [{**ev, "name": "SASUKEコラボ リラックマ茶房"}])["duplicate"] == 1
    # 期間が違えば別物
    other = {**ev, "name": "別のポップアップ", "period": {"start": "2026-12-26", "end": "2027-01-10"}}
    assert append_items(str(target), [other])["added"] == 1


def test_append_similar_but_different_shops_are_added_with_warning(tmp_path):
    target = tmp_path / "x.json"
    addr = "東京都千代田区丸の内1-9-1 グランスタ東京"
    a = {**ITEM, "name": "The Little BAKERY Tokyo グランスタ東京店", "address": addr}
    b = {**ITEM, "name": "THE CITY BAKERY + Bar & Grill グランスタ東京店", "address": addr}
    append_items(str(target), [a])
    notes = []
    result = append_items(str(target), [b], notes)
    assert result["added"] == 1 and result["near_duplicate"] == 1 and result["duplicate"] == 0
    assert any("near_duplicate" in n and "The Little BAKERY" in n for n in notes)


def test_append_chome_level_addresses_do_not_use_loose_name_rules(tmp_path):
    target = tmp_path / "x.json"
    a = {**ITEM, "name": "SHIMOKITA COFFEE STAND", "address": "東京都世田谷区北沢2丁目"}
    b = {**ITEM, "name": "SHIMOKITA COFFEE", "address": "東京都世田谷区北沢2丁目"}
    append_items(str(target), [a])
    assert append_items(str(target), [b])["added"] == 1   # 丁目止まりは包含では弾かない


def test_append_existing_items_untouched_by_new_rules(tmp_path):
    target = tmp_path / "x.json"
    first = {**ITEM, "name": "古民家カフェ八三六"}
    append_items(str(target), [first])
    before = json.loads(target.read_text(encoding="utf-8"))
    result = append_items(str(target), [{**first, "name": "古民家カフェ八三六 谷中本店"}])   # 包含 → duplicate
    assert result["duplicate"] == 1
    assert json.loads(target.read_text(encoding="utf-8")) == before

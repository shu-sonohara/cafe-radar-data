from src.merge import haversine_m, name_similarity, dedupe_by_location


def _item(name, lat, lng, confidence="media", source="https://x.example.com"):
    return {
        "id": name, "type": "new_cafe", "genre": ["カフェ"], "name": name,
        "area": "X", "address": f"東京都X区 {name}", "lat": lat, "lng": lng,
        "period": {"start": "2026-08-01", "end": None},
        "confidence": confidence, "sources": [source],
        "summary": "t", "collected_at": "2026-08-19",
    }


def test_haversine_zero_and_rough_distance():
    assert haversine_m(35.0, 139.0, 35.0, 139.0) == 0
    assert 100 < haversine_m(35.0, 139.0, 35.001, 139.0) < 125


def test_name_similarity():
    assert name_similarity("BUTTER & STACK 自由が丘", "BUTTER&STACK 自由が丘店") > 0.6
    assert name_similarity("BUTTER & STACK", "抹茶フェス渋谷") < 0.4


def test_nearby_similar_items_merge():
    a = _item("Cafe Kissa", 35.60000, 139.60000, "media", "https://m.example.com")
    b = _item("CafeKissa 東京", 35.60020, 139.60000, "official", "https://o.example.com")
    out = dedupe_by_location([a, b])
    assert len(out) == 1
    assert out[0]["confidence"] == "official"
    assert len(out[0]["sources"]) == 2


def test_nearby_but_different_names_stay_separate():
    a = _item("Cafe Kissa", 35.60000, 139.60000)
    b = _item("抹茶フェス渋谷", 35.60010, 139.60000)
    assert len(dedupe_by_location([a, b])) == 2


def test_items_without_coords_pass_through():
    a = _item("A", None, None)
    b = _item("B", None, None)
    assert len(dedupe_by_location([a, b])) == 2


def test_far_apart_same_name_stay_separate():
    a = _item("Cafe Kissa", 35.60000, 139.60000)
    b = _item("Cafe Kissa", 35.70000, 139.70000)
    assert len(dedupe_by_location([a, b])) == 2


def _popup(name, lat, lng, start, end, source):
    i = _item(name, lat, lng, "media", source)
    i["type"] = "popup"
    i["period"] = {"start": start, "end": end}
    return i


def test_same_spot_same_period_popups_merge_even_with_different_names():
    # リラックマ×SASUKE が3つの名前で登録された実データ（2026-08-29）
    a = _popup("アニメ「リラックマ」×「SASUKE」コラボカフェ（ブランチパーク）", 35.6720, 139.7370, "2026-08-27", "2026-09-13", "https://a.example.com")
    b = _popup("Rilakkuma cafe てくてく世界旅行（SASUKEワールドカップ2026コラボ）", 35.6720, 139.7370, "2026-08-27", "2026-09-13", "https://b.example.com")
    out = dedupe_by_location([a, b])
    assert len(out) == 1
    assert len(out[0]["sources"]) == 2


def test_same_spot_different_period_popups_stay_separate():
    # 同じ会場（BOX cafe&space 等）で期間が違うコラボは別イベント
    a = _popup("抹茶スタンド ポップアップ", 35.6720, 139.7370, "2026-08-01", "2026-08-31", "https://a.example.com")
    b = _popup("BLEACH GRAFFITI コラボ", 35.6720, 139.7370, "2026-09-01", "2026-09-30", "https://b.example.com")
    assert len(dedupe_by_location([a, b])) == 2


def test_same_spot_same_period_new_cafes_do_not_merge_by_period():
    # 常設店は period が同じ（end null）でも別の店なら別
    a = _item("Cafe A", 35.6720, 139.7370)
    b = _item("抹茶スタンドB", 35.6720, 139.7370)
    assert len(dedupe_by_location([a, b])) == 2


# --- 2026-12 改修 A-1: 配信に残っていた重複5組 ---

def _typed(name, lat, lng, type_="new_cafe"):
    it = _item(name, lat, lng)
    it["type"] = type_
    return it


def test_contained_names_at_same_spot_merge():
    pairs = [
        ("JM Coffee Ginza Lounge", "JM COFFEE", "new_cafe"),
        ("07-MODULE Starship Cafe", "07-MODULE", "new_cafe"),
        ("Paul's Tea Shop A Pop up Café by Paul Smith", "Paul's Tea Shop", "popup"),
        ("東京ばな奈カフェスタンド", "TOKYO BANANA Cafe Stand（東京ばな奈カフェスタンド）", "new_cafe"),
    ]
    for a, b, type_ in pairs:
        out = dedupe_by_location([_typed(a, 35.67, 139.76, type_), _typed(b, 35.67, 139.76, type_)])
        assert len(out) == 1, (a, b)
        assert out[0]["name"] == a          # 先に読み込まれた側が残る


def test_same_name_except_parenthetical_merges_within_150m():
    a = _typed("僕のヒーローアカデミアカフェ WE ARE HERO HOLICS（東京会場）", 35.6600, 139.7000, "popup")
    b = _typed("僕のヒーローアカデミアカフェ WE ARE HERO HOLICS", 35.66096, 139.7000, "popup")  # 約107m
    assert 100 < haversine_m(a["lat"], a["lng"], b["lat"], b["lng"]) < 115
    assert len(dedupe_by_location([a, b])) == 1


def test_different_shops_in_same_building_stay_separate():
    a = _typed("ピエール マルコリーニ 自由が丘店", 35.6075, 139.6690)
    b = _typed("パティスリーパブロフ 自由が丘店", 35.6075, 139.6690)
    assert len(dedupe_by_location([a, b])) == 2


def test_same_chain_far_apart_stays_separate():
    a = _typed("PRIME FIVE TULLY'S COFFEE 新宿サザンテラス店", 35.6870, 139.7000)
    b = _typed("PRIME FIVE TULLY'S COFFEE 広尾店", 35.6500, 139.7220)
    assert len(dedupe_by_location([a, b])) == 2


def test_contained_name_with_different_type_does_not_merge_by_containment():
    a = _typed("Paul's Tea Shop", 35.67, 139.76, "new_cafe")
    b = _typed("Paul's Tea Shop A Pop up Café by Paul Smith", 35.67, 139.76, "popup")
    assert len(dedupe_by_location([a, b])) == 2


def test_short_contained_name_does_not_merge():
    a = _typed("CU", 35.67, 139.76)
    b = _typed("CUP & CAKE STAND", 35.67, 139.76)
    assert len(dedupe_by_location([a, b])) == 2


def test_same_name_beyond_150m_stays_separate():
    a = _typed("知るカフェ（本郷）", 35.6600, 139.7000)
    b = _typed("知るカフェ", 35.6620, 139.7000)  # 約220m。5文字未満でもあり統合しない
    assert len(dedupe_by_location([a, b])) == 2


def test_same_place_same_period_popup_and_event_are_merged():
    # 同じコラボカフェが popup と event で別々に登録された実例（薬屋のひとりごと・池袋）
    a = {"type": "popup", "name": "『劇場版 薬屋のひとりごと 亡妃の秘宝』カフェ", "lat": 35.73, "lng": 139.71,
         "period": {"start": "2026-12-11", "end": "2027-01-17"},
         "sources": ["https://a.example.com"], "confidence": "media"}
    b = dict(a, type="event", name="薬屋のひとりごとテーマカフェ（BOX cafe&space グランドスケープ池袋店）",
             sources=["https://b.example.com"])
    assert len(dedupe_by_location([a, b])) == 1
    # 常設店と同じ地点のポップアップは別物のまま
    c = dict(a, type="new_cafe", name="まったく別の常設カフェ", period={"start": "2026-12-11", "end": None})
    assert len(dedupe_by_location([a, c])) == 2

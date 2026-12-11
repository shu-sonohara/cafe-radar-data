from src.candidates import select_todo, parse_published, strip_outlet


def _c(url, title, published="Thu, 20 Aug 2026 06:05:00 GMT", seen_at="2026-08-28"):
    return {"source": "gnews:x", "title": title, "url": url,
            "published": published, "summary": "", "seen_at": seen_at}


def test_parse_published_rfc822_and_garbage():
    assert parse_published("Thu, 20 Aug 2026 06:05:00 GMT") == "2026-08-20"
    assert parse_published("") is None
    assert parse_published("not a date") is None


def test_strip_outlet_suffix():
    assert strip_outlet("八三六が谷中にオープン - ファッションプレス") == "八三六が谷中にオープン"
    assert strip_outlet("タイトルのみ") == "タイトルのみ"


def test_select_todo_drops_reviewed_urls():
    cands = [_c("https://a", "A店オープン"), _c("https://b", "B店オープン")]
    todo = select_todo(cands, reviewed_urls={"https://a"}, today="2026-08-29")
    assert [c["url"] for c in todo] == ["https://b"]


def test_select_todo_drops_stale_articles_but_keeps_unparsable():
    cands = [_c("https://old", "コンフォートスタンド新橋にオープン", published="Fri, 11 Oct 2019 07:00:00 GMT"),
             _c("https://new", "新店オープン"),
             _c("https://unk", "日付不明の記事", published="")]
    todo = select_todo(cands, reviewed_urls=set(), today="2026-08-29", max_age_days=60)
    assert {c["url"] for c in todo} == {"https://new", "https://unk"}


def test_select_todo_collapses_near_duplicate_titles():
    cands = [_c("https://a", "東京国立博物館にカフェ＆レストランがオープン - ファッションプレス"),
             _c("https://b", "東京国立博物館にカフェ＆レストランがオープン！ - レッツエンジョイ東京"),
             _c("https://c", "全く別の店が渋谷にオープン - PR TIMES")]
    todo = select_todo(cands, reviewed_urls=set(), today="2026-08-29")
    assert len(todo) == 2
    grouped = [c for c in todo if c["url"] == "https://a"][0]
    assert grouped["also_urls"] == ["https://b"]  # 同じ話題の別媒体URLを束ねる


def test_select_todo_sorted_newest_first():
    cands = [_c("https://a", "A", published="Mon, 10 Aug 2026 00:00:00 GMT"),
             _c("https://b", "B", published="Thu, 27 Aug 2026 00:00:00 GMT")]
    todo = select_todo(cands, reviewed_urls=set(), today="2026-08-29")
    assert [c["url"] for c in todo] == ["https://b", "https://a"]


def test_drop_stale_removes_old_keeps_recent_and_unparsable():
    from src.candidates import drop_stale
    cands = [_c("https://old", "古い", published="Fri, 11 Oct 2019 07:00:00 GMT"),
             _c("https://new", "新しい"),
             _c("https://unk", "不明", published="")]
    out = drop_stale(cands, today="2026-08-29", max_age_days=60)
    assert [c["url"] for c in out] == ["https://new", "https://unk"]


# --- 2026-12 改修 B-4: 既収録ヒント ---

def _known(name, address="東京都渋谷区神南1-1-1"):
    return {"name": name, "address": address, "period": {"start": "2026-11-01", "end": None}}


def test_select_todo_attaches_known_hint_when_title_contains_listed_shop():
    cands = [_c("https://a", "「ペンギンベーカリー」高田馬場に12月オープン - 流通ニュース"),
             _c("https://b", "渋谷に新しい抹茶スタンドが登場")]
    todo = select_todo(cands, set(), "2026-08-28",
                       known_items=[_known("ペンギンベーカリー（高田馬場店）"), _known("別の店ABCDE")])
    by_url = {c["url"]: c for c in todo}
    assert [k["name"] for k in by_url["https://a"]["known"]] == ["ペンギンベーカリー（高田馬場店）"]
    assert set(by_url["https://a"]["known"][0]) == {"name", "address", "period"}
    assert by_url["https://b"]["known"] == []


def test_select_todo_no_hint_for_short_shop_names():
    cands = [_c("https://a", "浅草の新カフェ CU が話題")]
    todo = select_todo(cands, set(), "2026-08-28", known_items=[_known("CU"), _known("新カフェ")])
    assert todo[0]["known"] == []


def test_select_todo_known_defaults_to_empty_list():
    assert select_todo([_c("https://a", "何かのカフェがオープン")], set(), "2026-08-28")[0]["known"] == []


# --- 2026-12 改修 B-3: 保留の引き継ぎ・打ち切り ---

import json

import src.candidates as cand


def _paths(tmp_path, monkeypatch, pending=None):
    for name in ("RAW_PATH", "TODO_PATH", "REVIEWED_PATH", "PENDING_PATH"):
        monkeypatch.setattr(cand, name, str(tmp_path / (name.lower() + ".json")))
    monkeypatch.setattr(cand, "INCOMING_DIR", str(tmp_path / "incoming"))
    if pending is not None:
        (tmp_path / "pending_path.json").write_text(json.dumps(pending, ensure_ascii=False), encoding="utf-8")
    return lambda: json.loads((tmp_path / "pending_path.json").read_text(encoding="utf-8"))


def test_hold_with_different_url_same_title_keeps_first_seen_and_counts(tmp_path, monkeypatch):
    read = _paths(tmp_path, monkeypatch)
    cand.cmd_hold("2026-11-23", "https://a", "知るカフェ 電気通信大学店（仮称）", "未確定")
    cand.cmd_hold("2026-11-30", "https://b", "知るカフェ 電気通信大学店", "まだ未確定")
    p = read()
    assert len(p) == 1
    assert p[0]["first_seen"] == "2026-11-23" and p[0]["attempts"] == 2
    assert p[0]["hold_until"] == "2026-12-07" and p[0]["note"] == "まだ未確定"


def test_hold_after_mark_reviewed_keeps_first_seen(tmp_path, monkeypatch):
    read = _paths(tmp_path, monkeypatch)
    cand.cmd_hold("2026-11-23", "https://a", "アラモアナカフェ（墨田区）", "未確定", days=7)
    cand.cmd_todo("2026-11-30")            # 期日到来 → todo に再浮上
    cand.cmd_mark_reviewed("2026-11-30")   # 再保留の前に処理済みにしてしまった場合
    assert read()[0]["closed_at"] == "2026-11-30"
    cand.cmd_hold("2026-11-30", "https://a", "アラモアナカフェ（墨田区）", "再確認も不明")
    p = read()
    assert len(p) == 1 and p[0]["first_seen"] == "2026-11-23" and p[0]["attempts"] == 2
    assert "closed_at" not in p[0]


def test_closed_pending_does_not_resurface_in_todo(tmp_path, monkeypatch):
    _paths(tmp_path, monkeypatch, pending=[{
        "url": "https://a", "title": "閉じた候補のカフェ", "note": "", "first_seen": "2026-11-20",
        "hold_until": "2026-11-27", "closed_at": "2026-11-27"}])
    assert cand.cmd_todo("2026-12-01") == 0


def test_hold_stops_at_max_attempts(tmp_path, monkeypatch, capsys):
    read = _paths(tmp_path, monkeypatch)
    day = ["2026-11-01", "2026-11-08", "2026-11-15", "2026-11-22"]
    for i, d in enumerate(day):
        assert cand.cmd_hold(d, f"https://a{i}", "おでカフェ（富士町）", "不明") is True
    assert read()[0]["attempts"] == cand.PENDING_MAX_ATTEMPTS == 4
    assert cand.cmd_hold("2026-11-29", "https://a9", "おでカフェ（富士町）", "不明") is False
    assert "打ち切り: おでカフェ（富士町）（初出 2026-11-01・4回）" in capsys.readouterr().out
    p = read()
    assert len(p) == 1 and p[0]["closed_at"] == "2026-11-29" and p[0]["hold_until"] == "2026-11-29"
    assert cand.cmd_todo("2026-12-06") == 0     # 打ち切り後は再浮上しない


def test_hold_merges_existing_duplicate_entries(tmp_path, monkeypatch):
    read = _paths(tmp_path, monkeypatch, pending=[
        {"url": "https://a", "title": "ペンギンベーカリー高田馬場店", "note": "x",
         "first_seen": "2026-12-04", "hold_until": "2026-12-18"},
        {"url": "https://b", "title": "ペンギンベーカリー高田馬場店", "note": "y",
         "first_seen": "2026-12-06", "hold_until": "2026-12-13"},
        {"url": "https://c", "title": "いい寝で飲めるカフェ（表参道）", "note": "z",
         "first_seen": "2026-12-06", "hold_until": "2026-12-13"}])
    cand.cmd_hold("2026-12-18", "https://b", "ペンギンベーカリー高田馬場店", "まだ")
    p = read()
    assert [e["title"] for e in p] == ["ペンギンベーカリー高田馬場店", "いい寝で飲めるカフェ（表参道）"]
    assert p[0]["first_seen"] == "2026-12-04" and p[0]["attempts"] == 2


def test_current_pending_format_without_new_keys_is_readable(tmp_path, monkeypatch):
    read = _paths(tmp_path, monkeypatch, pending=[
        {"url": "https://a", "title": "the coffee. 新宿御苑前", "note": "開店日未定",
         "first_seen": "2026-12-10", "hold_until": "2026-12-17"}])
    assert cand.cmd_todo("2026-12-17") == 1
    todo = json.loads((tmp_path / "todo_path.json").read_text(encoding="utf-8"))
    assert todo[0]["source"] == "pending:再確認" and "1回目" in todo[0]["summary"]
    cand.cmd_mark_reviewed("2026-12-17")
    assert read()[0]["closed_at"] == "2026-12-17"


def test_pending_older_than_max_days_is_cleaned_up_even_if_closed(tmp_path, monkeypatch):
    read = _paths(tmp_path, monkeypatch, pending=[
        {"url": "https://a", "title": "古い候補のカフェ", "note": "", "first_seen": "2026-09-01",
         "hold_until": "2026-09-08", "closed_at": "2026-09-08"}])
    cand.cmd_todo("2026-12-01")
    assert read() == []

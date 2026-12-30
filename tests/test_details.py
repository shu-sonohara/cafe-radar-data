import json
from pathlib import Path

from src import details
from src.details import (append_entries, attach, needs_check, priority,
                         select_todo, validate_entry)

TODAY = "2026-10-31"


def item(id_, type_="new_cafe", start="2026-10-01", end=None, collected="2026-10-20"):
    return {"id": id_, "type": type_, "name": f"店{id_}", "area": "渋谷",
            "address": "東京都渋谷区1-1", "period": {"start": start, "end": end},
            "sources": ["https://o.example.com/a", "https://o.example.com/b",
                        "https://o.example.com/c", "https://o.example.com/d"],
            "summary": "s" * 200, "collected_at": collected}


def test_needs_check_rules():
    assert needs_check(None, TODAY)
    fresh = {"hours": "10:00–19:00", "checked_at": "2026-10-01"}
    assert not needs_check(fresh, TODAY)                                   # 30日前・確認済み
    assert needs_check({"hours": "10:00–19:00", "checked_at": "2026-08-01"}, TODAY)  # 91日
    assert needs_check({"hours": None, "checked_at": "2026-10-01"}, TODAY)           # 不明は30日で再挑戦
    assert not needs_check({"hours": None, "checked_at": "2026-10-15"}, TODAY)


def test_priority_and_order():
    new_recent = item("a", start="2026-10-20")
    new_old = item("b", start="2026-05-01")
    popup_active = item("c", "popup", start="2026-10-01", end="2026-11-10")
    popup_soon = item("d", "popup", start="2026-10-01", end="2026-11-02")
    popup_noend = item("e", "popup", start="2026-10-01", end=None)
    popup_ended = item("f", "popup", start="2026-09-01", end="2026-10-30")
    new_recent2 = item("g", start="2026-10-25")
    assert priority(new_recent, TODAY) == 0
    assert priority(new_old, TODAY) == 2
    assert priority(popup_active, TODAY) == 1
    assert priority(popup_noend, TODAY) == 1
    assert priority(popup_ended, TODAY) == 2
    todo = select_todo([new_recent, new_old, popup_active, popup_soon, popup_noend,
                        popup_ended, new_recent2], {}, TODAY, limit=10)
    assert [t["id"] for t in todo] == ["g", "a", "d", "c", "e", "b", "f"]


def test_select_todo_respects_limit_and_skips_checked():
    items = [item(str(i), start="2026-10-01") for i in range(5)]
    det = {"0": {"hours": "x", "checked_at": "2026-10-30"}}
    todo = select_todo(items, det, TODAY, limit=2)
    assert len(todo) == 2 and "0" not in {t["id"] for t in todo}
    assert todo[0]["sources"] == ["https://o.example.com/a", "https://o.example.com/b",
                                  "https://o.example.com/c"]   # 出典は3つまで
    assert len(todo[0]["summary"]) == 120
    assert todo[0]["previous"] is None


def test_validate_entry():
    assert validate_entry({"id": "a", "hours": "10:00–19:00", "closed": None,
                           "source": "https://x.example.com"}) == []
    assert validate_entry({"id": "a", "hours": None, "closed": None, "source": None}) == []
    assert validate_entry({"id": "a", "hours": "10:00–19:00"})        # 出典なしは不可
    assert validate_entry({"id": "", "hours": None})
    assert validate_entry({"id": "a", "hours": "  "})
    assert validate_entry({"id": "a", "hours": "10:00", "source": "ftp://x"})


def test_append_entries_adds_updates_and_rejects():
    det = {}
    stats = append_entries(det, [
        {"id": "a", "hours": "10:00–19:00", "closed": "水曜", "source": "https://x.example.com"},
        {"id": "b", "hours": None, "closed": None, "source": None, "note": "公式記載なし"},
        {"id": "zzz", "hours": "9:00–17:00", "source": "https://x.example.com"},
        {"id": "c", "hours": "bad"},
    ], TODAY, known_ids={"a", "b", "c"})
    assert stats == {"added": 2, "updated": 0, "invalid": 1, "unknown_id": 1}
    assert det["a"]["checked_at"] == TODAY and det["a"]["closed"] == "水曜"
    assert det["b"]["hours"] is None and det["b"]["note"] == "公式記載なし"
    stats2 = append_entries(det, [{"id": "a", "hours": "11:00–20:00", "source": "https://y.example.com"}],
                            "2026-11-05", known_ids={"a", "b"})
    assert stats2["updated"] == 1 and det["a"]["hours"] == "11:00–20:00"
    assert det["a"]["checked_at"] == "2026-11-05"


def test_attach_adds_hours_or_null():
    det = {"a": {"hours": "10:00–19:00", "closed": None, "source": "https://x.example.com",
                 "note": "", "checked_at": TODAY}}
    out = attach([item("a"), item("b")], det)
    assert out[0]["hours"] == {"text": "10:00–19:00", "closed": None,
                               "checked_at": TODAY, "source": "https://x.example.com"}
    assert out[1]["hours"] is None


def test_cli_todo_and_append(tmp_path, monkeypatch):
    monkeypatch.setattr(details, "ITEMS_PATH", str(tmp_path / "items.json"))
    monkeypatch.setattr(details, "DETAILS_PATH", str(tmp_path / "details.json"))
    monkeypatch.setattr(details, "TODO_PATH", str(tmp_path / "todo.json"))
    (tmp_path / "items.json").write_text(json.dumps({"items": [item("a"), item("b")]}), encoding="utf-8")
    assert details.cmd_todo(TODAY, limit=1) == 1
    new = tmp_path / "new.json"
    new.write_text(json.dumps([{"id": "a", "hours": "10:00–19:00", "source": "https://x.example.com"}]),
                   encoding="utf-8")
    assert details.cmd_append(str(new), TODAY)["added"] == 1
    saved = json.loads((tmp_path / "details.json").read_text(encoding="utf-8"))
    assert saved["a"]["hours"] == "10:00–19:00"
    assert details.cmd_todo(TODAY, limit=5) == 1   # a は確認済みなので b だけ


# --- 2026-12 改修 B-5: 再挑戦間隔を種別と開店日で変える ---

def test_unknown_hours_popup_retries_after_7_days_new_cafe_after_30():
    unknown = {"hours": None, "checked_at": "2026-10-20"}          # 11日前
    popup = item("p", type_="popup", start="2026-10-01", end="2026-11-30")
    event = item("e", type_="event", start="2026-10-01", end="2026-11-30")
    cafe = item("c", start="2026-10-01")
    assert needs_check(unknown, TODAY, popup) and needs_check(unknown, TODAY, event)
    assert not needs_check(unknown, TODAY, cafe)
    assert not needs_check({"hours": None, "checked_at": "2026-10-25"}, TODAY, popup)   # 6日前
    assert needs_check({"hours": None, "checked_at": "2026-10-01"}, TODAY, cafe)        # 30日前


def test_unknown_before_opening_is_rechecked_from_the_day_after_start():
    checked_before_open = {"hours": None, "checked_at": "2026-10-25"}
    opens_yesterday = item("a", start="2026-10-30")
    opens_today = item("b", start="2026-10-31")
    opened_before_check = item("c", start="2026-10-20")
    assert needs_check(checked_before_open, TODAY, opens_yesterday)        # 開始日の翌日
    assert not needs_check(checked_before_open, TODAY, opens_today)        # 当日はまだ
    assert not needs_check(checked_before_open, TODAY, opened_before_check)  # 開店後に調べて不明 → 通常の30日
    # 開店後に一度調べ直したら、通常の間隔に戻る
    assert not needs_check({"hours": None, "checked_at": "2026-10-31"}, "2026-11-05", opens_yesterday)


def test_known_hours_recheck_interval_unchanged_for_popups():
    popup = item("p", type_="popup", start="2026-10-01", end="2027-03-31")
    assert not needs_check({"hours": "10:00–20:00", "checked_at": "2026-10-01"}, TODAY, popup)


def test_select_todo_previous_includes_note():
    d = {"p": {"hours": None, "closed": None, "source": None,
               "note": "公式はJS描画で取得不可", "checked_at": "2026-10-20"}}
    todo = select_todo([item("p", type_="popup", end="2026-11-30")], d, TODAY, limit=5)
    assert todo[0]["previous"]["note"] == "公式はJS描画で取得不可"


def test_repeated_unknown_backs_off_retry_interval():
    # 続けて2回見つからなかった店は、再挑戦の間隔が延びる（popup/event 7日→30日、new_cafe 30日→90日）
    d = {}
    append_entries(d, [{"id": "p", "hours": None}], "2026-10-01")
    assert d["p"]["misses"] == 1
    append_entries(d, [{"id": "p", "hours": None}], "2026-10-08")
    assert d["p"]["misses"] == 2
    popup = item("p", type_="popup", start="2026-09-20", end="2026-12-31")
    assert not needs_check(d["p"], "2026-10-15", popup)      # 7日後には出ない
    assert needs_check(d["p"], "2026-11-07", popup)          # 30日後に出る
    cafe = item("p", start="2026-09-20")
    assert not needs_check(d["p"], "2026-11-07", cafe)       # new_cafe は30日後には出ない
    assert needs_check(d["p"], "2027-01-06", cafe)           # 90日後に出る
    # 判明したら回数は消え、再び不明になれば1から数える
    append_entries(d, [{"id": "p", "hours": "10:00–20:00", "source": "https://o.example.com"}],
                   "2026-11-07")
    assert "misses" not in d["p"]
    append_entries(d, [{"id": "p", "hours": None}], "2027-02-10")
    assert d["p"]["misses"] == 1

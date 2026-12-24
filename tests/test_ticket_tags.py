"""タグ付与 (add_ticket_tags) のテスト。

What: 設定 OFF 時は隠れて実行も拒否されること、未付与のタグだけを同時更新の検出付きの PUT で
      送ること、不正なタグ・closed・ドロップダウンの値の競合では何も送らないこと、
      一部だけ反映されたときや結果が不明なときにその旨を伝えることを検証する。
      Zendesk には接続せず zd_get / zd_put を差し替える。
"""

import urllib.error
from unittest import mock

import pytest

import server

STAMP = "2026-01-01T00:00:00Z"


def _ticket(tags=("wifi",), status="open"):
    return {"ticket": {"id": 42, "status": status, "tags": list(tags), "updated_at": STAMP}}


@pytest.fixture(autouse=True)
def _fields(monkeypatch):
    monkeypatch.setattr(server, "ENABLE_SENSITIVE_WRITES", True)
    monkeypatch.setattr(server, "MASK_PII", True)
    monkeypatch.setattr(server, "_TICKET_FIELD_TITLES", {1: "製品名", 2: "返金済み", 3: "症状"})
    monkeypatch.setattr(server, "_TICKET_FIELD_DEFS", [
        {"id": 1, "title": "製品名", "type": "tagger",
         "custom_field_options": [{"value": "model_x"}, {"value": "model_y"}, {"value": None}]},
        {"id": 2, "title": "返金済み", "type": "checkbox", "tag": "refunded"},
        {"id": 3, "title": "症状", "type": "multiselect",
         "custom_field_options": [{"value": "slow"}, {"value": "offline"}]},
    ])


@pytest.fixture
def zd(monkeypatch):
    get = mock.Mock(return_value=_ticket())
    put = mock.Mock(side_effect=lambda path, payload: {"tags": get.return_value["ticket"]["tags"] + payload["tags"]})
    monkeypatch.setattr(server, "zd_get", get)
    monkeypatch.setattr(server, "zd_put", put)
    return get, put


def _add(*tags):
    return server.tool_add_ticket_tags({"ticket_id": 42, "tags": list(tags)})


def _handle(method, params=None):
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def _names():
    return [t["name"] for t in _handle("tools/list")["result"]["tools"]]


def test_disabled_hides_tool_and_refuses(monkeypatch, zd):
    assert "add_ticket_tags" in _names()
    monkeypatch.setattr(server, "ENABLE_SENSITIVE_WRITES", False)
    assert "add_ticket_tags" not in _names()
    assert "無効化" in _add("vip")
    zd[1].assert_not_called()


def test_adds_only_new_tags_with_safe_update(zd):
    out = _add("WiFi", " VIP ", "vip", "要望", "サーバー/a:b-c_1")
    zd[1].assert_called_once_with("/tickets/42/tags.json", {
        "tags": ["vip", "要望", "サーバー/a:b-c_1"], "updated_stamp": STAMP, "safe_update": "true"})
    assert "追加したタグ: vip, 要望, サーバー/a:b-c_1" in out
    assert "すでに付いていたタグ: wifi" in out
    assert "現在のタグ: wifi, vip" in out
    assert "⚠️" not in out


def test_called_through_handle_and_masked(zd):
    zd[0].return_value = _ticket(["test@example.com"])
    resp = _handle("tools/call", {"name": "add_ticket_tags", "arguments": {"ticket_id": 42, "tags": ["vip"]}})
    text = resp["result"]["content"][0]["text"]
    assert "追加したタグ: vip" in text
    assert "test@example.com" not in text and "[EMAIL]" in text


def test_no_update_when_all_present(zd):
    assert "変更はありません" in _add("wifi")
    zd[1].assert_not_called()


def test_closed_ticket_sends_nothing(zd):
    zd[0].return_value = _ticket(status="closed")
    assert "closed" in _add("vip")
    zd[1].assert_not_called()


@pytest.mark.parametrize("tags", [None, [], ["  "], ["a b"], ["ok", "a,b"], ["全角　空白"], ["a#b"], [1], {"a": 1}])
def test_invalid_tags_send_nothing(zd, tags):
    assert "タグは追加していません" in server.tool_add_ticket_tags({"ticket_id": 42, "tags": tags})
    zd[1].assert_not_called()


# ── カスタムフィールドとの連動 ─────────────────────────

@pytest.mark.parametrize("tag, field", [("model_x", "製品名"), ("refunded", "返金済み"), ("slow", "症状")])
def test_warns_when_tag_is_field_value(zd, tag, field):
    assert f"{tag} → {field}" in _add(tag)


@pytest.mark.parametrize("before, tags", [(["model_x"], ["model_y"]), ([], ["model_x", "model_y"])])
def test_dropdown_conflict_sends_nothing(zd, before, tags):
    zd[0].return_value = _ticket(before)
    out = _add(*tags)
    assert "製品名（model_x, model_y）" in out and "追加していません" in out
    zd[1].assert_not_called()


def test_multiselect_is_not_a_conflict(zd):
    zd[0].return_value = _ticket(["slow"])
    assert "追加したタグ: offline" in _add("offline")


def test_field_lookup_failure_is_reported(monkeypatch, zd):
    monkeypatch.setattr(server, "_TICKET_FIELD_TITLES", None)
    monkeypatch.setattr(server, "_TICKET_FIELD_DEFS", None)
    monkeypatch.setattr(server, "zd_get_all", mock.Mock(side_effect=RuntimeError("500")))
    out = _add("vip")
    assert "追加したタグ: vip" in out and "確認できていません" in out


# ── 結果の確認とエラー ────────────────────────────────

def test_partial_result_lists_added_missing_and_lost(zd):
    zd[1].side_effect = None
    zd[1].return_value = {"tags": ["vip"]}
    with pytest.raises(RuntimeError) as e:
        _add("vip", "beta")
    msg = str(e.value)
    assert "追加できなかったタグ: beta" in msg
    assert "元のタグが消えています: wifi" in msg
    assert "追加したタグ: vip" in msg


@pytest.mark.parametrize("code, text", [(403, "権限"), (404, "見つかりません"), (409, "もう一度"), (422, "制約")])
def test_http_errors_are_explained(zd, code, text):
    zd[1].side_effect = urllib.error.HTTPError("u", code, "x", {}, None)
    with pytest.raises(RuntimeError, match=text):
        _add("vip")


def test_other_http_error_is_passed_through(zd):
    zd[1].side_effect = urllib.error.HTTPError("u", 500, "x", {}, None)
    with pytest.raises(urllib.error.HTTPError):
        _add("vip")


def test_timeout_says_result_is_unknown(zd):
    zd[1].side_effect = TimeoutError("timed out")
    with pytest.raises(RuntimeError, match="追加済みの可能性"):
        _add("vip")

"""公開中のヘルプ記事の更新ガード (update_kb_article) のテスト。

What: 設定 (ENABLE_KB_PUBLISH) OFF では、更新前に対象の translation を読み、公開中なら title / body / draft の
      どの変更も画像のアップロード前に拒否すること、下書きなら更新できること、状態を
      確かめられないときは更新しないこと。設定 ON では公開中・下書きとも更新できること。
      Zendesk には接続せず zd_get / zd_put / zd_upload_article_attachment を差し替える。
"""

import urllib.error
from unittest import mock

import pytest

import server


PATH = "/help_center/articles/77/translations/ja.json"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


@pytest.fixture
def zd(monkeypatch):
    get = mock.Mock(return_value={"translation": {"draft": True}})
    put = mock.Mock(return_value={"translation": {"source_id": 77, "title": "t", "draft": True}})
    attach = mock.Mock(return_value={"id": 1, "content_url": "https://help.example.com/a.png"})
    monkeypatch.setattr(server, "zd_get", get)
    monkeypatch.setattr(server, "zd_put", put)
    monkeypatch.setattr(server, "zd_upload_article_attachment", attach)
    return get, put, attach


@pytest.fixture
def disabled(monkeypatch):
    monkeypatch.setattr(server, "ENABLE_KB_PUBLISH", False)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(server, "ENABLE_KB_PUBLISH", True)


CHANGES = [{"title": "新"}, {"body": "<p>新</p>"}, {"title": "新", "body": "<p>新</p>"},
           {"draft": True}, {"body": "<p>新</p>", "draft": True}]


# ── 設定 OFF ──────────────────────────────────────────

@pytest.mark.parametrize("change", CHANGES)
def test_disabled_refuses_published_article(disabled, zd, change):
    get, put, _ = zd
    get.return_value = {"translation": {"draft": False}}
    out = server.tool_update_kb_article({"article_id": 77, **change})
    assert "公開中の記事" in out and "更新していません" in out
    get.assert_called_once_with(PATH)
    put.assert_not_called()


@pytest.mark.parametrize("change", CHANGES)
def test_disabled_updates_draft_article(disabled, zd, change):
    get, put, _ = zd
    out = server.tool_update_kb_article({"article_id": 77, **change})
    assert "記事を更新しました" in out
    get.assert_called_once_with(PATH)
    put.assert_called_once_with(PATH, {"translation": change})


def test_disabled_checks_the_locale_being_updated(disabled, zd):
    get, put, _ = zd
    path = "/help_center/articles/77/translations/en-us.json"
    server.tool_update_kb_article({"article_id": 77, "title": "new", "locale": "en-us"})
    get.assert_called_once_with(path)
    assert put.call_args.args[0] == path


def test_disabled_refuses_published_before_reading_or_uploading_image(disabled, zd, tmp_path, monkeypatch):
    get, put, attach = zd
    get.return_value = {"translation": {"draft": False}}
    (tmp_path / "shot.png").write_bytes(PNG)
    load = mock.Mock(wraps=server._load_icons)
    monkeypatch.setattr(server, "_load_icons", load)
    args = {"article_id": 77, "body": f"<p>{{{{image:{tmp_path}/shot.png}}}}</p>"}
    assert "公開中の記事" in server.tool_update_kb_article(args)
    load.assert_not_called()
    attach.assert_not_called()
    put.assert_not_called()
    # 同じ本文でも、下書きなら添付して更新する
    get.return_value = {"translation": {"draft": True}}
    assert "添付した画像: 1 個" in server.tool_update_kb_article(args)
    attach.assert_called_once()


@pytest.mark.parametrize("response", [
    {}, {"translation": None}, {"translation": {}}, {"translation": {"draft": None}}, {"translation": {"draft": "true"}},
])
def test_disabled_refuses_when_state_is_missing(disabled, zd, response):
    get, put, _ = zd
    get.return_value = response
    out = server.tool_update_kb_article({"article_id": 77, "title": "新"})
    assert "確認できませんでした" in out and "更新していません" in out
    put.assert_not_called()


@pytest.mark.parametrize("error", [
    urllib.error.HTTPError("https://example.com", 404, "Not Found", None, None),
    urllib.error.URLError("timeout"),
])
def test_disabled_refuses_when_state_cannot_be_read(disabled, zd, error):
    get, put, _ = zd
    get.side_effect = error
    out = server.tool_update_kb_article({"article_id": 77, "title": "新"})
    assert "確認できませんでした" in out and "更新していません" in out
    put.assert_not_called()


def test_disabled_auth_required_is_passed_through(disabled, zd):
    get, put, _ = zd
    get.side_effect = server.AuthRequired("認可してください")
    with pytest.raises(server.AuthRequired):
        server.tool_update_kb_article({"article_id": 77, "title": "新"})
    put.assert_not_called()


@pytest.mark.parametrize("draft", [False, "false", "true", 0, None])
def test_disabled_refuses_publish_and_non_boolean_draft(disabled, zd, draft):
    get, put, _ = zd
    out = server.tool_update_kb_article({"article_id": 77, "title": "新", "draft": draft})
    assert "記事の公開は無効化" in out
    get.assert_not_called()
    put.assert_not_called()


# ── 設定 ON ───────────────────────────────────────────

@pytest.mark.parametrize("current", [True, False])
@pytest.mark.parametrize("change", CHANGES + [{"draft": False}])
def test_enabled_updates_draft_and_published(enabled, zd, current, change):
    get, put, _ = zd
    get.return_value = {"translation": {"draft": current}}
    out = server.tool_update_kb_article({"article_id": 77, **change})
    assert "記事を更新しました" in out
    put.assert_called_once_with(PATH, {"translation": change})


@pytest.mark.parametrize("setting", [True, False])
def test_nothing_to_update(zd, monkeypatch, setting):
    monkeypatch.setattr(server, "ENABLE_KB_PUBLISH", setting)
    assert "更新内容が指定されていません" in server.tool_update_kb_article({"article_id": 77})
    zd[0].assert_not_called()
    zd[1].assert_not_called()

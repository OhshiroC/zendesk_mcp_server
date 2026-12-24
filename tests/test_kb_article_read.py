"""記事の取得 (get_kb_article) のテスト。

What: 既定ではタグを除いた本文を、format="html" では元の HTML を一切変えずに返すこと、取得した HTML を
      そのまま update_kb_article に渡せること、公開状態・言語・URL を出し、状態が応答に無いときは
      公開中と決めつけず「不明」とすることを検証する。Zendesk には接続せず zd_get / zd_put を差し替える。
"""

from unittest import mock

import pytest

import server


HTML = ('  <h2 id="a">設定</h2>\n\n\n\n<p>A &amp; B <a href="https://help.example.com/x?a=1&amp;b=2">手順</a></p>'
        '<img src="https://help.example.com/i.png" alt="画面" width="300">\n')
MARK = "--- 本文（HTML） ---\n"


@pytest.fixture
def zd(monkeypatch):
    article = {"id": 77, "title": "Wi-Fi の設定", "section_id": 5, "updated_at": "2026-12-01T00:00:00Z",
               "body": HTML, "draft": False, "locale": "ja", "html_url": "https://help.example.com/hc/ja/articles/77"}
    get = mock.Mock(return_value={"article": article})
    monkeypatch.setattr(server, "zd_get", get)
    return article, get


def _call(**args):
    res = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": "get_kb_article", "arguments": {"article_id": 77, **args}}})
    return res["result"]["content"][0]["text"]


@pytest.fixture(autouse=True)
def _masked(monkeypatch):
    monkeypatch.setattr(server, "MASK_PII", True)


@pytest.mark.parametrize("args", [{}, {"format": "text"}])
def test_text_is_default_and_strips_tags(zd, args):
    out = _call(**args)
    assert out.startswith("# Wi-Fi の設定\n\nID: 77 | セクション: 5 | 更新: 2026-12-01\n")
    assert out.endswith("\n\n設定\n\nA &amp; B 手順")
    assert "<" not in out


def test_html_is_returned_unchanged(zd):
    assert _call(format="html").split(MARK, 1)[1] == HTML


def test_html_can_be_passed_back_to_update(zd, monkeypatch):
    body = _call(format="html").split(MARK, 1)[1]
    put = mock.Mock(return_value={"translation": {"title": "t", "draft": True}})
    monkeypatch.setattr(server, "zd_put", put)
    # 更新側の公開ガードに左右されないよう、下書きの記事として扱う
    zd[1].return_value = {"translation": {"draft": True}}
    server.tool_update_kb_article({"article_id": 77, "body": body.replace("手順", "新しい手順")})
    assert put.call_args.args[1]["translation"]["body"] == HTML.replace("手順", "新しい手順")


@pytest.mark.parametrize("fmt", ["text", "html"])
@pytest.mark.parametrize("draft,label", [(True, "下書き"), (False, "公開中"), (None, "不明")])
def test_status_locale_and_url(zd, fmt, draft, label):
    zd[0]["draft"] = draft
    assert (f"ステータス: {label} | 言語: ja | URL: https://help.example.com/hc/ja/articles/77\n"
            in _call(format=fmt))


def test_missing_values(zd):
    for key in ("draft", "locale", "html_url"):
        del zd[0][key]
    zd[0]["body"] = None
    assert "ステータス: 不明 | 言語: 不明 | URL: なし" in _call()
    assert "ステータス: 不明 | 言語: en-us | URL: なし" in _call(locale="en-us", format="html")


@pytest.mark.parametrize("locale,path", [
    ("", "/help_center/articles/77.json"), ("en-us", "/help_center/locales/en-us/articles/77.json"),
])
def test_locale_path_is_unchanged(zd, locale, path):
    _call(locale=locale, format="html")
    zd[1].assert_called_once_with(path)


def test_unknown_format_is_refused_without_request(zd):
    assert "text か html" in _call(format="markdown")
    zd[1].assert_not_called()


def test_descriptions_tell_to_read_html_before_editing():
    tools = {t["name"]: t for t in server.TOOLS}
    assert 'format="html"' in tools["get_kb_article"]["description"]
    assert 'format="html"' in tools["update_kb_article"]["inputSchema"]["properties"]["body"]["description"]

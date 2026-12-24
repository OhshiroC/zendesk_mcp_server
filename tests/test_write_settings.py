"""書き込みを許可する 2 つの設定が互いに影響しないことのテスト。

What: ENABLE_SENSITIVE_WRITES は社内メモとタグだけを、ENABLE_KB_PUBLISH は記事の公開と公開中の
      記事の変更だけを許可すること。下書きの作成・更新は両方 OFF でもできること。どちらも環境変数の
      初期値は OFF で、片方の環境変数がもう片方を変えないこと。manifest が両方を渡していること。
      Zendesk には接続せず zd_get / zd_post / zd_put を差し替える。
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

import server


ROOT = Path(server.__file__).resolve().parent
STAMP = "2026-01-01T00:00:00Z"
OLD_LABEL = "社内メモ投稿・記事公開を許可"


@pytest.fixture(params=[(False, False), (False, True), (True, False), (True, True)],
                ids=["both-off", "kb-only", "ticket-only", "both-on"])
def settings(request, monkeypatch):
    ticket, kb = request.param
    monkeypatch.setattr(server, "ENABLE_SENSITIVE_WRITES", ticket)
    monkeypatch.setattr(server, "ENABLE_KB_PUBLISH", kb)
    monkeypatch.setattr(server, "ZENDESK_NOTE_AUTHOR_ID", "")
    monkeypatch.setattr(server, "_TICKET_FIELD_TITLES", {})
    monkeypatch.setattr(server, "_TICKET_FIELD_DEFS", [])
    return ticket, kb


@pytest.fixture
def zd(monkeypatch):
    state = {"draft": False}

    def get(path, params=None):
        if path.startswith("/help_center/"):
            return {"translation": {"draft": state["draft"]}}
        return {"ticket": {"id": 42, "status": "open", "tags": [], "updated_at": STAMP}}

    def put(path, payload):
        if path.startswith("/help_center/"):
            return {"translation": {"title": "t", "draft": state["draft"]}}
        if path.endswith("/tags.json"):
            return {"tags": payload["tags"]}
        return {"audit": {"events": [{"type": "Comment", "id": 1, "public": False, "author_id": 1}]}}

    put_mock = mock.Mock(side_effect=put)
    post_mock = mock.Mock(return_value={"article": {"id": 77, "title": "t"}})
    monkeypatch.setattr(server, "zd_get", get)
    monkeypatch.setattr(server, "zd_put", put_mock)
    monkeypatch.setattr(server, "zd_post", post_mock)
    return state, put_mock, post_mock


def _call(name, **args):
    res = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    return res["result"]["content"][0]["text"]


@pytest.mark.parametrize("name,args", [
    ("add_internal_note", {"ticket_id": 42, "body": "メモ"}),
    ("add_ticket_tags", {"ticket_id": 42, "tags": ["vip"]}),
])
def test_ticket_writes_follow_only_the_ticket_setting(settings, zd, name, args):
    ticket, _ = settings
    names = [t["name"] for t in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]
    assert (name in names) is ticket
    out = _call(name, **args)
    assert zd[1].called is ticket
    assert ("「社内メモ・タグ付けを許可」" in out) is not ticket


@pytest.mark.parametrize("change", [{"title": "新"}, {"body": "<p>新</p>"}, {"draft": True}, {"draft": False}])
def test_published_article_follows_only_the_kb_setting(settings, zd, change):
    _, kb = settings
    out = _call("update_kb_article", article_id=77, **change)
    assert zd[1].called is kb
    assert ("「ヘルプ記事の公開・公開中の変更を許可」" in out) is not kb


def test_drafts_can_be_created_and_updated_with_any_setting(settings, zd):
    state, put, post = zd
    state["draft"] = True
    assert "下書きとして作成しました" in _call("create_kb_article", section_id=5, title="t", body="<p>b</p>")
    assert post.call_args.args[1]["article"]["draft"] is True
    assert "記事を更新しました" in _call("update_kb_article", article_id=77, title="新")
    put.assert_called_once()


@pytest.mark.parametrize("env,expected", [
    ({}, [False, False]),
    ({"ZENDESK_ENABLE_SENSITIVE_WRITES": "true"}, [True, False]),
    ({"ZENDESK_ENABLE_KB_PUBLISH": "true"}, [False, True]),
    ({"ZENDESK_ENABLE_KB_PUBLISH": "${user_config.enable_kb_publish}"}, [False, False]),
])
def test_env_defaults_to_off_and_is_independent(env, expected):
    base = {k: v for k, v in os.environ.items() if not k.startswith("ZENDESK_")}
    code = "import json, server; print(json.dumps([server.ENABLE_SENSITIVE_WRITES, server.ENABLE_KB_PUBLISH]))"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**base, **env},
                         capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(out.stdout) == expected


def test_manifest_passes_both_settings_and_defaults_to_off():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    env = manifest["server"]["mcp_config"]["env"]
    for var, key, title in [
        ("ZENDESK_ENABLE_SENSITIVE_WRITES", "enable_sensitive_writes", "社内メモ・タグ付けを許可"),
        ("ZENDESK_ENABLE_KB_PUBLISH", "enable_kb_publish", "ヘルプ記事の公開・公開中の変更を許可"),
    ]:
        assert env[var] == f"${{user_config.{key}}}"
        config = manifest["user_config"][key]
        assert (config["type"], config["title"], config["required"], config["default"]) == ("boolean", title, False, False)


@pytest.mark.parametrize("name", ["server.py", "README.md", "manifest.json"])
def test_old_setting_label_is_gone(name):
    assert OLD_LABEL not in (ROOT / name).read_text(encoding="utf-8")

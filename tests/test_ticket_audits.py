"""get_ticket_audits (チケットの変更履歴) のテスト。

What: audit のイベントを時系列で整形し、フィールド名・ドロップダウン値・グループ・担当者を表示名にすること、
      タグの差分を +/- で出すこと、変更者をエージェント名/顧客/システムで表すこと、経路 (トリガー等) を出すこと、
      fields で絞り込めること、コメント・通知は指定したときだけ出すこと、時刻を日本時間で出すこと、
      100 件を超える audit もページを辿ることを検証する。Zendesk には接続しない。
"""

import pytest

import server

REQ, AGENT, CLAUDE = 10, 20, 30
USERS = {REQ: {"role": "end-user", "name": "山田太郎"},
         AGENT: {"role": "agent", "name": "サポート花子"},
         CLAUDE: {"role": "agent", "name": "Claude Bot"}}
FIELDS = [{"id": 500, "title": "製品名", "type": "tagger",
           "custom_field_options": [{"name": "Model X", "value": "model_x"},
                                    {"name": "Model Y", "value": "model_y"}]}]
GROUPS = [{"id": 7, "name": "サポートA"}]


def _audit(i, author, events, ts="2026-12-01T01:00:00Z", via=None):
    return {"id": i, "author_id": author, "created_at": ts,
            "via": via or {"channel": "web", "source": {}}, "events": events}


AUDITS = [
    _audit(1, REQ, [
        {"type": "Comment", "public": True, "body": "Wi-Fi に繋がりません"},
        {"type": "Create", "field_name": "status", "value": "new"},
        {"type": "Create", "field_name": "tags", "value": ["web"]},
    ], via={"channel": "email", "source": {}}),
    _audit(2, -1, [
        {"type": "Change", "field_name": "group_id", "value": "7", "previous_value": None},
        {"type": "Change", "field_name": "tags", "value": ["web", "wifi"], "previous_value": ["web"]},
        {"type": "Notification", "subject": "受け付けました", "via": {}},
    ], ts="2026-12-01T01:00:05Z",
       via={"channel": "rule", "source": {"rel": "trigger", "from": {"id": 1, "title": "振り分けルール"}}}),
    _audit(3, AGENT, [
        {"type": "Change", "field_name": "status", "value": "pending", "previous_value": "new"},
        {"type": "Change", "field_name": "assignee_id", "value": str(AGENT), "previous_value": None},
        {"type": "Change", "field_name": "500", "value": "model_x", "previous_value": "model_y"},
        {"type": "AgentMacroReference", "macro_id": 9, "macro_title": "初回回答テンプレート"},
        {"type": "Comment", "public": False, "body": "調査中"},
    ], ts="2026-12-02T15:30:00Z"),
]


def _fake_zd(audits):
    def get(path, params=None):
        if path == "/tickets/1.json":
            return {"ticket": {"id": 1, "subject": "Wi-Fi に繋がらない", "requester_id": REQ}}
        if path == "/tickets/1/audits.json":
            page = (params or {}).get("page", 1)
            chunk = audits[(page - 1) * 100: page * 100]
            return {"audits": chunk, "count": len(audits),
                    "next_page": "x" if page * 100 < len(audits) else None}
        if path == "/users/show_many.json":
            ids = [int(x) for x in params["ids"].split(",")]
            return {"users": [dict(id=i, **USERS[i]) for i in ids if i in USERS]}
        if path == "/ticket_fields.json":
            return {"ticket_fields": FIELDS}
        if path == "/groups.json":
            return {"groups": GROUPS}
        raise AssertionError(path)
    return get


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(server, "ZENDESK_NOTE_AUTHOR_ID", str(CLAUDE))
    monkeypatch.setattr(server, "MASK_PII", False)
    server._TICKET_FIELD_TITLES = None
    server._GROUP_NAMES = None
    yield
    server._TICKET_FIELD_TITLES = None
    server._GROUP_NAMES = None


def test_formats_changes_with_names_and_via(monkeypatch):
    monkeypatch.setattr(server, "zd_get", _fake_zd(AUDITS))
    out = server.tool_get_ticket_audits({"ticket_id": 1})

    assert "audit: 3 件 | 表示: 3 件" in out
    # 作成時の値
    assert "[2026-12-01 10:00:00] 顧客 / 経路: メール" in out
    assert "- ステータス: new（作成時）" in out
    # トリガーによる変更: システム + トリガー名、グループ名、タグ差分
    assert "[2026-12-01 10:00:05] システム / 経路: トリガー「振り分けルール」" in out
    assert "- グループ: （空） → サポートA" in out
    assert "- タグ: +wifi" in out
    # エージェントの変更: 名前、担当者、カスタムフィールドの表示名と選択肢名、マクロ
    assert "[2026-12-03 00:30:00] サポート花子 (#20) / 経路: Web" in out
    assert "- ステータス: new → pending" in out
    assert "- 担当者: （空） → サポート花子 (#20)" in out
    assert "- 製品名: Model Y → Model X" in out
    assert "- マクロ適用: 初回回答テンプレート" in out
    # 顧客の氏名は出さない
    assert "山田太郎" not in out
    # コメント・通知は既定で出さない
    assert "調査中" not in out
    assert "受け付けました" not in out


def test_include_comments_and_notifications(monkeypatch):
    monkeypatch.setattr(server, "zd_get", _fake_zd(AUDITS))
    out = server.tool_get_ticket_audits({"ticket_id": 1, "include_comments": True,
                                         "include_notifications": True})
    assert "- コメント（公開返信）:\n  Wi-Fi に繋がりません" in out
    assert "- コメント（社内メモ）:\n  調査中" in out
    assert "- 通知: 受け付けました" in out


@pytest.mark.parametrize("fields", [["status"], ["ステータス"]])
def test_fields_filter_standard(monkeypatch, fields):
    monkeypatch.setattr(server, "zd_get", _fake_zd(AUDITS))
    out = server.tool_get_ticket_audits({"ticket_id": 1, "fields": fields})
    assert "対象フィールド: ステータス" in out
    assert "- ステータス: new（作成時）" in out
    assert "- ステータス: new → pending" in out
    assert "グループ" not in out.split("対象フィールド")[1]
    assert "マクロ" not in out
    assert "表示: 2 件" in out  # トリガーの audit はステータスを変えていないので出ない


def test_fields_filter_custom_field_by_title(monkeypatch):
    monkeypatch.setattr(server, "zd_get", _fake_zd(AUDITS))
    out = server.tool_get_ticket_audits({"ticket_id": 1, "fields": ["製品名"]})
    assert "- 製品名: Model Y → Model X" in out
    assert "表示: 1 件" in out


def test_tag_removal_and_no_match(monkeypatch):
    audits = [_audit(1, AGENT, [{"type": "Change", "field_name": "tags",
                                 "value": ["a"], "previous_value": ["a", "b"]}])]
    monkeypatch.setattr(server, "zd_get", _fake_zd(audits))
    assert "- タグ: -b" in server.tool_get_ticket_audits({"ticket_id": 1})
    out = server.tool_get_ticket_audits({"ticket_id": 1, "fields": ["status"]})
    assert "条件に合う変更はありませんでした" in out


def test_paginates_over_100_audits(monkeypatch):
    audits = [_audit(i, AGENT, [{"type": "Change", "field_name": "priority",
                                 "value": "high", "previous_value": "normal"}]) for i in range(150)]
    monkeypatch.setattr(server, "zd_get", _fake_zd(audits))
    out = server.tool_get_ticket_audits({"ticket_id": 1})
    assert "audit: 150 件 | 表示: 150 件" in out


def test_registered_as_tool():
    assert "get_ticket_audits" in server.TOOL_HANDLERS
    assert any(t["name"] == "get_ticket_audits" for t in server._visible_tools())

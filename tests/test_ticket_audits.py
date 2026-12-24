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
CUSTOM_STATUSES = [{"id": 101, "agent_label": "対応中", "status_category": "open"},
                   {"id": 102, "agent_label": "返答待ち", "status_category": "pending"}]
BRANDS = [{"id": 201, "name": "ブランドA"}]
FORMS = [{"id": 301, "name": "お問い合わせフォーム"}]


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
        if path == "/custom_statuses.json":
            return {"custom_statuses": CUSTOM_STATUSES}
        if path == "/brands.json":
            return {"brands": BRANDS}
        if path == "/ticket_forms.json":
            return {"ticket_forms": FORMS}
        raise AssertionError(path)
    return get


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(server, "ZENDESK_NOTE_AUTHOR_ID", str(CLAUDE))
    monkeypatch.setattr(server, "MASK_PII", False)
    server._TICKET_FIELD_TITLES = None
    server._GROUP_NAMES = None
    server._AUDIT_NAME_CACHE.clear()
    yield
    server._TICKET_FIELD_TITLES = None
    server._GROUP_NAMES = None
    server._AUDIT_NAME_CACHE.clear()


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


def test_resolves_custom_status_brand_and_form_names(monkeypatch):
    audits = [_audit(1, REQ, [
        {"type": "Create", "field_name": "brand_id", "value": 201},
        {"type": "Create", "field_name": "ticket_form_id", "value": 301},
        {"type": "Create", "field_name": "custom_status_id", "value": 101},
    ]), _audit(2, AGENT, [
        {"type": "Change", "field_name": "custom_status_id", "value": 102, "previous_value": 101},
        {"type": "Change", "field_name": "brand_id", "value": 999, "previous_value": 201},
    ], via={"channel": "system", "source": {}})]
    monkeypatch.setattr(server, "zd_get", _fake_zd(audits))
    out = server.tool_get_ticket_audits({"ticket_id": 1})
    assert "- ブランド: ブランドA（作成時）" in out
    assert "- チケットフォーム: お問い合わせフォーム（作成時）" in out
    assert "- カスタムステータス: 対応中（作成時）" in out
    assert "- カスタムステータス: 対応中 → 返答待ち" in out
    assert "- ブランド: ブランドA → 999" in out  # 定義に無い ID はそのまま
    assert "経路: システム" in out


def test_free_text_standard_fields_are_masked(monkeypatch):
    audits = [_audit(1, -1, [
        {"type": "Change", "field_name": "satisfaction_comment", "value": "担当の方に感謝します",
         "previous_value": None},
        {"type": "Change", "field_name": "subject", "value": "新しい件名", "previous_value": "古い件名"},
        {"type": "Change", "field_name": "satisfaction_score", "value": "good", "previous_value": "offered"},
    ])]
    monkeypatch.setattr(server, "zd_get", _fake_zd(audits))
    monkeypatch.setattr(server, "mask_free_text", lambda text: f"<masked:{len(text)}>")
    out = server.tool_get_ticket_audits({"ticket_id": 1})
    assert "担当の方に感謝します" not in out
    assert "- satisfaction_comment: （空） → <masked:10>" in out
    assert "- 件名: <masked:4> → <masked:5>" in out
    assert "- 満足度: offered → good" in out  # 決まった値は伏せない


def test_minor_events_hidden_by_default(monkeypatch):
    audits = [_audit(1, AGENT, [
        {"type": "KnowledgeLinked"},
        {"type": "AutomaticAnswerSend"},
    ]), _audit(2, AGENT, [
        {"type": "SurveyOffered"},
        {"type": "SomethingNew"},
    ])]
    monkeypatch.setattr(server, "zd_get", _fake_zd(audits))
    out = server.tool_get_ticket_audits({"ticket_id": 1})
    assert "表示: 1 件" in out
    assert "KnowledgeLinked" not in out and "ヘルプ記事をリンク" not in out
    assert "- SomethingNew" in out  # 知らない種類は落とさない

    out = server.tool_get_ticket_audits({"ticket_id": 1, "include_minor_events": True})
    assert "- ヘルプ記事をリンク" in out
    assert "- 回答ボットが記事を提案" in out
    assert "- 満足度アンケートを送信" in out
    assert "KnowledgeLinked" not in out


def test_remaining_message_names_max_audits(monkeypatch):
    audits = [_audit(i, AGENT, [{"type": "Change", "field_name": "priority",
                                 "value": "high", "previous_value": "normal"}]) for i in range(5)]
    monkeypatch.setattr(server, "zd_get", _fake_zd(audits))
    out = server.tool_get_ticket_audits({"ticket_id": 1, "max_audits": 2})
    assert "max_audits を増やして" in out


# ── マスク ON ─────────────────────────────────────────

NAME, ADDRESS = "佐藤健一", "東京都港区架空1-2-3"
MASK_FIELDS = FIELDS + [
    {"id": 601, "title": "お名前", "type": "text"},
    {"id": 602, "title": "設置先住所", "type": "text"},
    {"id": 603, "title": "症状", "type": "textarea"},
    {"id": 604, "title": "対応機器", "type": "multiselect",
     "custom_field_options": [{"name": "照明", "value": "light"}, {"name": "エアコン", "value": "ac"}]},
]


@pytest.fixture
def masked_audit(monkeypatch):
    """マスク ON (NER なし) で、イベント 1 件の変更履歴を handle() 経由で返す。"""
    monkeypatch.setattr(server, "MASK_PII", True)
    monkeypatch.setattr(server, "ner_available", lambda: False)

    def run(event, **args):
        fake = _fake_zd([_audit(1, REQ, [event])])
        monkeypatch.setattr(server, "zd_get", lambda path, params=None:
                            {"ticket_fields": MASK_FIELDS} if path == "/ticket_fields.json" else fake(path, params))
        res = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "get_ticket_audits", "arguments": {"ticket_id": 1, **args}}})
        return res["result"]["content"][0]["text"]
    return run


@pytest.mark.parametrize("field_id,secret,placeholder", [
    ("601", NAME, "[NAME]"), ("602", ADDRESS, "[ADDRESS]"),
    ("603", f"{NAME}です", "[NAME]"), ("999", NAME, "[REDACTED]"),  # 999 は定義に無い (削除済み) 欄
])
@pytest.mark.parametrize("wrap", [str, lambda v: [v]], ids=["text", "list"])
@pytest.mark.parametrize("make", [
    lambda f, v: {"type": "Create", "field_name": f, "value": v},
    lambda f, v: {"type": "Change", "field_name": f, "value": v, "previous_value": None},
    lambda f, v: {"type": "Change", "field_name": f, "value": None, "previous_value": v},
], ids=["create", "added", "removed"])
def test_custom_field_values_are_masked(masked_audit, field_id, secret, placeholder, wrap, make):
    out = masked_audit(make(field_id, wrap(secret)))
    assert NAME not in out and ADDRESS not in out
    assert placeholder in out


def test_unknown_field_does_not_pass_identifier_like_value(masked_audit):
    # 定義が分からない欄では、英字だけの値も氏名かもしれないので出さない
    out = masked_audit({"type": "Change", "field_name": "999", "value": "Kenichi", "previous_value": None})
    assert "Kenichi" not in out


def test_text_with_spaces_is_not_split_before_masking(masked_audit):
    out = masked_audit({"type": "Change", "field_name": "603", "value": ["済"],
                        "previous_value": "佐藤 健一です"})
    assert "佐藤" not in out and "健一" not in out


def test_error_message_is_masked(masked_audit):
    out = masked_audit({"type": "Error", "message": f"{NAME} への送信に失敗しました"})
    assert NAME not in out and "- エラー: [REDACTED]" in out


def test_comment_and_notification_are_masked(masked_audit):
    for event in ({"type": "Comment", "public": True, "body": f"{NAME}です"},
                  {"type": "Notification", "subject": f"{NAME} 様"}):
        assert NAME not in masked_audit(event, include_comments=True, include_notifications=True)


def test_structured_values_stay_readable_when_masked(masked_audit):
    out = masked_audit({"type": "Change", "field_name": "604", "value": ["light", "ac"], "previous_value": ["light"]})
    assert "- 対応機器: +エアコン" in out
    out = masked_audit({"type": "Change", "field_name": "604", "value": None, "previous_value": "light ac"})
    assert "- 対応機器: 照明, エアコン → （空）" in out
    out = masked_audit({"type": "Change", "field_name": "500", "value": "model_x", "previous_value": "model_y"})
    assert "- 製品名: Model Y → Model X" in out
    out = masked_audit({"type": "Change", "field_name": "tags", "value": ["web", "wifi"], "previous_value": ["web"]})
    assert "- タグ: +wifi" in out

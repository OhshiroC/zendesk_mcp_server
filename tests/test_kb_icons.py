"""画像タグ ({{icon:...}} / {{image:...}}) のテスト。主にヘルプ記事 (create_kb_article / update_kb_article)。

What: 本文の画像タグが記事への添付 (inline) としてアップロードされ、<img> に置き換わること。
      icon は既定で 18px、image は既定で元の大きさ、width= / height= で片方を指定すると
      もう片方は縦横比から決まること。読めない画像や書き方の誤りがあれば何も作成・更新・
      アップロードしないこと。新規作成では画像タグを外した本文で下書きを作ってから、
      添付した画像で本文を差し替えること。社内メモでも {{image:...}} と大きさの指定が効くこと。
      Zendesk には接続せず zd_get / zd_post / zd_put / zd_upload_article_attachment を差し替える。
"""

from unittest import mock

import pytest

import server


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


@pytest.fixture
def icon_dir(tmp_path, monkeypatch):
    (tmp_path / "arrow.png").write_bytes(PNG)
    (tmp_path / "gear.png").write_bytes(PNG)
    (tmp_path / "fake.png").write_bytes(b"not a png")
    monkeypatch.setattr(server, "ZENDESK_ICON_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def attach(monkeypatch):
    def fake(article_id, name, data, content_type):
        return {"id": 1, "content_url": f"https://help.example.com/hc/article_attachments/{article_id}-{name}?a=1&b=2"}
    m = mock.Mock(side_effect=fake)
    monkeypatch.setattr(server, "zd_upload_article_attachment", m)
    return m


@pytest.fixture
def api(monkeypatch):
    post = mock.Mock(return_value={"article": {"id": 77, "title": "t", "section_id": 5, "html_url": "u", "created_at": "2026-12-03"}})
    put = mock.Mock(return_value={"translation": {"source_id": 77, "title": "t", "draft": True}})
    # 設定 OFF での更新は、対象が下書きのときだけ通る (test_kb_update_guard.py 参照)
    monkeypatch.setattr(server, "zd_get", mock.Mock(return_value={"translation": {"draft": True}}))
    monkeypatch.setattr(server, "zd_post", post)
    monkeypatch.setattr(server, "zd_put", put)
    return post, put


def _img(name, alt=""):
    return (f'<img src="https://help.example.com/hc/article_attachments/77-{name}?a=1&amp;b=2" '
            f'alt="{alt}" width="18" height="18">')


def test_create_attaches_icons_and_replaces_body(icon_dir, attach, api):
    post, put = api
    out = server.tool_create_kb_article({
        "section_id": 5, "title": "t",
        "body": "<p>{{icon:arrow.png|＞}} をタップ。{{icon:gear.png|歯車}}、もう一度 {{icon:arrow.png|＞}}</p>",
    })
    # 下書きは {{icon:...}} を外した本文で作る
    assert post.call_args.args[1]["article"]["body"] == "<p> をタップ。、もう一度 </p>"
    assert post.call_args.args[1]["article"]["draft"] is True
    # 同じアイコンは 1 回だけ、作った記事に添付する
    assert [(c.args[0], c.args[1], c.args[3]) for c in attach.call_args_list] == [
        (77, "arrow.png", "image/png"), (77, "gear.png", "image/png")]
    assert attach.call_args_list[0].args[2] == PNG
    path, payload = put.call_args.args
    assert path == "/help_center/articles/77/translations/ja.json"
    assert payload == {"translation": {"body":
        f"<p>{_img('arrow.png', '＞')} をタップ。{_img('gear.png', '歯車')}、もう一度 {_img('arrow.png', '＞')}</p>"}}
    assert "添付した画像: 2 個" in out


def test_create_without_icon_is_unchanged(icon_dir, attach, api):
    post, put = api
    server.tool_create_kb_article({"section_id": 5, "title": "t", "body": "<p>b</p>"})
    assert post.call_args.args[1]["article"]["body"] == "<p>b</p>"
    attach.assert_not_called()
    put.assert_not_called()


@pytest.mark.parametrize("body,msg", [
    ("<p>{{icon:arrow.png}}{{icon:none.png}}</p>", "見つかりません"),
    ("<p>{{icon:fake.png}}</p>", "PNG ではありません"),
    ("<p>{{icon:../arrow.png}}</p>", "不正"),
])
def test_create_refused_before_anything_when_icon_unreadable(icon_dir, attach, api, body, msg):
    post, put = api
    out = server.tool_create_kb_article({"section_id": 5, "title": "t", "body": body})
    assert msg in out and "作成していません" in out
    post.assert_not_called()
    attach.assert_not_called()


def test_create_without_folder_setting_refused(attach, api, monkeypatch):
    monkeypatch.setattr(server, "ZENDESK_ICON_DIR", "")
    out = server.tool_create_kb_article({"section_id": 5, "title": "t", "body": "<p>{{icon:arrow.png}}</p>"})
    assert "アイコン画像のフォルダ" in out
    api[0].assert_not_called()


def test_create_reports_when_attach_fails(icon_dir, api, monkeypatch):
    post, put = api
    monkeypatch.setattr(server, "zd_upload_article_attachment", mock.Mock(side_effect=RuntimeError("boom")))
    out = server.tool_create_kb_article({"section_id": 5, "title": "t", "body": "<p>{{icon:arrow.png}}x</p>"})
    assert "記事を下書きとして作成しました" in out and "画像を入れられませんでした" in out and "boom" in out
    put.assert_not_called()


def test_update_attaches_icons_to_that_article(icon_dir, attach, api):
    post, put = api
    out = server.tool_update_kb_article({"article_id": 77, "body": "<p>{{icon:gear.png|歯車}}</p>"})
    assert attach.call_args.args[:2] == (77, "gear.png")
    assert put.call_args.args[1] == {"translation": {"body": f"<p>{_img('gear.png', '歯車')}</p>"}}
    assert "添付した画像: 1 個" in out


def test_update_unreadable_icon_refused(icon_dir, attach, api):
    out = server.tool_update_kb_article({"article_id": 77, "body": "<p>{{icon:none.png}}</p>"})
    assert "更新していません" in out
    attach.assert_not_called()
    api[1].assert_not_called()


def test_update_publish_refused_before_upload(icon_dir, attach, api, monkeypatch):
    monkeypatch.setattr(server, "ENABLE_KB_PUBLISH", False)
    out = server.tool_update_kb_article({"article_id": 77, "body": "<p>{{icon:arrow.png}}</p>", "draft": False})
    assert "無効化" in out
    attach.assert_not_called()
    api[1].assert_not_called()


def test_update_attach_failure_leaves_article_untouched(icon_dir, api, monkeypatch):
    monkeypatch.setattr(server, "zd_upload_article_attachment", mock.Mock(side_effect=RuntimeError("boom")))
    out = server.tool_update_kb_article({"article_id": 77, "body": "<p>{{icon:arrow.png}}</p>"})
    assert "更新していません" in out
    api[1].assert_not_called()


def test_upload_article_attachment_sends_inline_multipart(monkeypatch):
    req = mock.Mock(return_value={"article_attachment": {"content_url": "c"}})
    monkeypatch.setattr(server, "zd_request", req)
    assert server.zd_upload_article_attachment(77, "arrow.png", PNG, "image/png") == {"content_url": "c"}
    url, method = req.call_args.args
    assert url.endswith("/help_center/articles/77/attachments.json") and method == "POST"
    ctype = req.call_args.kwargs["content_type"]
    assert ctype.startswith("multipart/form-data; boundary=")
    boundary = ctype.split("boundary=", 1)[1].encode()
    raw = req.call_args.kwargs["raw"]
    assert raw.startswith(b"--" + boundary + b"\r\n") and raw.endswith(b"--" + boundary + b"--\r\n")
    assert b'name="inline"\r\n\r\ntrue\r\n' in raw
    assert b'name="file"; filename="arrow.png"\r\nContent-Type: image/png\r\n\r\n' + PNG + b"\r\n" in raw


# ── {{image:...}} と大きさの指定 ─────────────────────────────

def _png(w, h):
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"


def _jpeg(w, h):
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0\x00\x11\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03" + b"\x00" * 9
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def _gif(w, h):
    return b"GIF89a" + w.to_bytes(2, "little") + h.to_bytes(2, "little") + b"\x00" * 8


def _webp_vp8x(w, h):
    return b"RIFF\x00\x00\x00\x00WEBPVP8X" + b"\x0a\x00\x00\x00" + b"\x00" * 4 + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")


@pytest.mark.parametrize("data,ctype", [
    (_png(1170, 2532), "image/png"), (_jpeg(1170, 2532), "image/jpeg"),
    (_gif(1170, 2532), "image/gif"), (_webp_vp8x(1170, 2532), "image/webp"),
])
def test_image_type_and_dims(data, ctype):
    assert server._image_type(data) == ctype
    assert server._image_dims(data, ctype) == (1170, 2532)


@pytest.fixture
def shots(tmp_path_factory):
    d = tmp_path_factory.mktemp("shots")
    (d / "shot.png").write_bytes(_png(1000, 500))
    (d / "photo.jpg").write_bytes(_jpeg(400, 300))
    (d / "notes.txt").write_text("secret")
    (d / "icon50.png").write_bytes(_png(50, 50))
    return d


def test_image_tag_sizes(icon_dir, attach, api, shots):
    post, put = api
    out = server.tool_create_kb_article({"section_id": 5, "title": "t", "body": (
        f"<p>{{{{image:{shots}/shot.png|設定画面|width=300}}}}</p>"
        f"<p>{{{{image:{shots}/photo.jpg|写真|height=150}}}}</p>"
        f"<p>{{{{image:{shots}/shot.png|そのまま}}}}</p>"
    )})
    body = put.call_args.args[1]["translation"]["body"]
    url = "https://help.example.com/hc/article_attachments/77-{}?a=1&amp;b=2"
    assert body == (
        f'<p><img src="{url.format("shot.png")}" alt="設定画面" width="300" height="150"></p>'
        f'<p><img src="{url.format("photo.jpg")}" alt="写真" width="200" height="150"></p>'
        f'<p><img src="{url.format("shot.png")}" alt="そのまま"></p>'
    )
    # 同じ画像は 1 回だけ添付し、JPEG は image/jpeg で送る
    assert [(c.args[1], c.args[3]) for c in attach.call_args_list] == [("shot.png", "image/png"), ("photo.jpg", "image/jpeg")]
    assert "添付した画像: 2 個" in out


def test_icon_size_can_be_given(icon_dir, attach, api, shots, monkeypatch):
    monkeypatch.setattr(server, "ZENDESK_ICON_DIR", str(shots))
    server.tool_update_kb_article({"article_id": 77, "body": "<p>{{icon:icon50.png|歯車|height=24}}{{icon:icon50.png|歯車}}</p>"})
    body = api[1].call_args.args[1]["translation"]["body"]
    assert 'alt="歯車" width="24" height="24">' in body and 'alt="歯車" width="18" height="18">' in body


@pytest.mark.parametrize("tag,msg", [
    ("{{image:shot.png}}", "絶対パス"),
    ("{{image:/no/such/file.png}}", "見つかりません"),
    ("{{image:SHOTS/notes.txt}}", "画像ではありません"),
    ("{{image:SHOTS/shot.png|a|size=3}}", "大きさの書き方"),
    ("{{image:SHOTS/shot.png|a|width=0}}", "大きさの書き方"),
    ("{{image:SHOTS/shot.png|a|width=99999}}", "大きさの書き方"),
])
def test_bad_image_tag_refused_before_anything(icon_dir, attach, api, shots, tag, msg):
    out = server.tool_create_kb_article({"section_id": 5, "title": "t", "body": f"<p>{tag.replace('SHOTS', str(shots))}</p>"})
    assert msg in out and "作成していません" in out
    api[0].assert_not_called()
    attach.assert_not_called()


def test_image_tag_works_without_icon_folder(attach, api, shots, monkeypatch):
    monkeypatch.setattr(server, "ZENDESK_ICON_DIR", "")
    out = server.tool_update_kb_article({"article_id": 77, "body": f"<p>{{{{image:{shots}/shot.png}}}}</p>"})
    assert "添付した画像: 1 個" in out


def test_internal_note_image_tag_with_size(shots, monkeypatch):
    monkeypatch.setattr(server, "ENABLE_SENSITIVE_WRITES", True)
    monkeypatch.setattr(server, "ZENDESK_NOTE_AUTHOR_ID", "")
    up = mock.Mock(return_value={"token": "tok", "attachment": {"content_url": "https://files.example.com/s.png"}})
    monkeypatch.setattr(server, "zd_upload", up)
    put = mock.Mock(return_value={"audit": {"events": [{"type": "Comment", "id": 1, "public": False, "author_id": 1}]}})
    monkeypatch.setattr(server, "zd_put", put)
    monkeypatch.setattr(server, "zd_get", mock.Mock(return_value={"ticket": {"tags": []}}))
    server.tool_add_internal_note({"ticket_id": 42, "format": "html", "body": f"<p>{{{{image:{shots}/photo.jpg|写真|width=100}}}}</p>"})
    assert up.call_args.args[0] == "photo.jpg" and up.call_args.args[2] == "image/jpeg"
    comment = put.call_args_list[0].args[1]["ticket"]["comment"]
    assert comment["html_body"] == '<p><img src="https://files.example.com/s.png" alt="写真" width="100" height="75"></p>'
    assert comment["uploads"] == ["tok"]

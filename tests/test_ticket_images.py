"""チケットの添付ファイルの一覧と、画像の取得 (get_ticket_image) のテスト。

What: get_ticket が添付ファイルを (名前をマスクして) 表示すること。get_ticket_image は設定 OFF では隠れて
      拒否されること、そのチケットの画像だけを MCP の image content で返すこと、認証情報を自分の Zendesk の
      ホスト以外に送らないこと、Zendesk 以外のホストへは接続しないこと、大きい画像を縮小しメタデータを
      除くこと、Pillow が無くても小さい画像は返すことを検証する。Zendesk には接続しない。
"""

import base64
import io
import json
import random
import sys
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

import server


OWN = "https://example.zendesk.com/attachments/token/abc/?name=shot.png"
CDN = "https://p1.zdusercontent.com/attachment/1/abc?token=signed"
# 1x1 の PNG
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def _att(i=900, **kw):
    return {"id": i, "file_name": "shot.png", "content_type": "image/png", "size": 1234, "width": 1170, "height": 2532,
            "inline": False, "deleted": False, "malware_scan_result": "malware_not_found", "content_url": OWN, **kw}


@pytest.fixture
def ticket(monkeypatch):
    """添付ファイルを差し替えられるチケット #1。comments への問い合わせの params も記録する。"""
    state = {"attachments": [_att()], "params": []}

    def get(path, params=None):
        if path == "/tickets/1.json":
            return {"ticket": {"id": 1, "subject": "s", "status": "open", "requester_id": 10,
                               "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-01T00:00:00Z"}}
        if path == "/tickets/1/comments.json":
            state["params"].append(params)
            return {"comments": [{"id": 5, "author_id": 10, "public": True, "body": "b",
                                  "created_at": "2026-12-01T00:00:00Z", "attachments": state["attachments"]}]}
        if path == "/users/show_many.json":
            return {"users": [{"id": 10, "role": "end-user"}]}
        raise AssertionError(path)

    monkeypatch.setattr(server, "zd_get", get)
    monkeypatch.setattr(server, "MASK_PII", True)
    monkeypatch.setattr(server, "ner_available", lambda: True)
    monkeypatch.setattr(server, "_ner_segment_kinds", lambda seg: frozenset())
    monkeypatch.setattr(server, "ZENDESK_NOTE_AUTHOR_ID", "")
    monkeypatch.setattr(server, "ENABLE_TICKET_IMAGES", True)
    monkeypatch.setattr(server, "_get_access_token", lambda force_refresh=False: "T2" if force_refresh else "T1")
    return state


class _Resp(io.BytesIO):
    pass


@pytest.fixture
def web(monkeypatch):
    """URL ごとの応答 (bytes / 転送先の str / HTTP ステータスの int / そのリスト) を返す。送ったリクエストを記録する。"""
    routes, sent = {}, []

    def fake_open(req):
        # 既定の User-Agent (Python-urllib) は配信元に拒否されるので、必ず名乗ること
        assert req.get_header("User-agent") == "zendesk-mcp-server"
        sent.append((req.full_url, req.get_header("Authorization")))
        r = routes[req.full_url]
        if isinstance(r, list):
            r = r.pop(0)
        if isinstance(r, bytes):
            return _Resp(r)
        headers = Message()
        if isinstance(r, str):
            headers["Location"] = r
        raise urllib.error.HTTPError(req.full_url, 302 if isinstance(r, str) else r, "x", headers, None)

    monkeypatch.setattr(server, "_open_no_redirect", fake_open)
    return routes, sent


def _content(name="get_ticket_image", **args):
    args = args or {"ticket_id": 1, "attachment_id": 900}
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": args}})["result"]["content"]


def _names():
    return [t["name"] for t in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]


# ── get_ticket の一覧 ─────────────────────────────────

def test_get_ticket_lists_attachments_including_inline(ticket, monkeypatch):
    monkeypatch.setattr(server, "ENABLE_TICKET_IMAGES", False)  # 一覧は設定 OFF でも出す
    monkeypatch.setattr(server, "_TICKET_FIELD_TITLES", {})
    ticket["attachments"] = [_att(12345678901234, size=2_500_000), _att(901, inline=True, width=None),
                             _att(902, file_name="log.zip", content_type="application/zip",
                                  malware_scan_result="malware_found")]
    out = _content("get_ticket", ticket_id=1)[0]["text"]
    assert "📎 [添付ID:12345678901234] shot.png（image/png, 1170x2532, 2.5MB）" in out
    assert "📎 [添付ID:901] shot.png（image/png, 1KB, 本文内の画像）" in out
    assert "📎 [添付ID:902] log.zip（application/zip, 1170x2532, 1KB, ⚠️ マルウェア検出）" in out
    assert ticket["params"][0]["include_inline_images"] == "true"
    assert "zendesk.com" not in out  # 取得用の URL は出さない


@pytest.mark.parametrize("ner", [True, False])
def test_file_name_is_masked(ticket, monkeypatch, ner):
    monkeypatch.setattr(server, "ner_available", lambda: ner)
    monkeypatch.setattr(server, "_TICKET_FIELD_TITLES", {})
    ticket["attachments"] = [_att(file_name="佐藤健一_領収書.png")]
    out = _content("get_ticket", ticket_id=1)[0]["text"]
    assert "佐藤" not in out and "[添付ID:900]" in out


# ── 設定 ──────────────────────────────────────────────

def test_disabled_hides_tool_and_refuses(ticket, web, monkeypatch):
    assert "get_ticket_image" in _names()
    monkeypatch.setattr(server, "ENABLE_TICKET_IMAGES", False)
    assert "get_ticket_image" not in _names()
    content = _content()
    assert len(content) == 1 and "「チケットの画像の表示を許可」" in content[0]["text"]
    assert not web[1] and not ticket["params"]


@pytest.mark.parametrize("writes", [True, False])
def test_image_setting_does_not_change_write_tools(monkeypatch, writes):
    monkeypatch.setattr(server, "ENABLE_SENSITIVE_WRITES", writes)
    for images in (True, False):
        monkeypatch.setattr(server, "ENABLE_TICKET_IMAGES", images)
        assert ("add_internal_note" in _names()) is writes


def test_manifest_setting_defaults_to_off():
    m = json.loads((Path(server.__file__).parent / "manifest.json").read_text(encoding="utf-8"))
    assert m["server"]["mcp_config"]["env"]["ZENDESK_ENABLE_TICKET_IMAGES"] == "${user_config.enable_ticket_images}"
    c = m["user_config"]["enable_ticket_images"]
    assert (c["title"], c["required"], c["default"]) == ("チケットの画像の表示を許可", False, False)
    assert "マスクされず" in c["description"]


# ── 取得 ──────────────────────────────────────────────

def test_returns_image_content(ticket, web):
    web[0][OWN] = PNG
    text, image = _content()
    assert "マスクされていません" in text["text"]
    assert image["type"] == "image" and image["mimeType"] == "image/png"
    assert base64.b64decode(image["data"]).startswith(b"\x89PNG")


def test_token_is_sent_only_to_own_host(ticket, web):
    web[0].update({OWN: CDN, CDN: PNG})
    assert len(_content()) == 2
    assert web[1] == [(OWN, "Bearer T1"), (CDN, None)]


def test_token_is_not_sent_to_another_zendesk_account(ticket, web):
    other = "https://other.zendesk.com/attachments/token/x"
    ticket["attachments"] = [_att(content_url=other)]
    web[0][other] = PNG
    _content()
    assert web[1] == [(other, None)]


@pytest.mark.parametrize("url", [
    "https://evil.example.net/a.png", "http://example.zendesk.com/a.png", "https://notzendesk.com/a.png",
    "https://zendesk.com.example.net/a.png", "https://127.0.0.1/a.png", "file:///etc/hosts",
    "https://example.zendesk.com:8443/a.png", "https://u:p@example.zendesk.com/a.png",
])
@pytest.mark.parametrize("via_redirect", [True, False])
def test_other_hosts_are_not_contacted(ticket, web, url, via_redirect):
    if via_redirect:
        web[0][OWN] = url
    else:
        ticket["attachments"] = [_att(content_url=url)]
    content = _content()
    assert len(content) == 1 and "Zendesk のホストではない" in content[0]["text"]
    assert [u for u, _ in web[1]] == ([OWN] if via_redirect else [])


def test_401_refreshes_token_once(ticket, web):
    web[0][OWN] = [401, PNG]
    assert len(_content()) == 2
    assert [a for _, a in web[1]] == ["Bearer T1", "Bearer T2"]
    web[0][OWN] = [401, 401]
    assert "HTTP 401" in _content()[0]["text"]


def test_redirect_loop_stops(ticket, web):
    web[0][OWN] = OWN
    assert "転送が多すぎる" in _content()[0]["text"]
    assert len(web[1]) == 6


def test_real_opener_does_not_follow_redirects():
    assert server._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com") is None


@pytest.mark.parametrize("attachment,msg", [
    (_att(malware_scan_result="malware_found", malware_access_override=True), "マルウェア"),
    (_att(deleted=True), "削除"),
    (_att(content_type="application/pdf"), "画像ではない"),
    (_att(size=30_000_000), "大きすぎます"),
])
def test_refused_without_download(ticket, web, attachment, msg):
    ticket["attachments"] = [attachment]
    content = _content()
    assert len(content) == 1 and msg in content[0]["text"]
    assert not web[1]


def test_attachment_of_another_ticket_is_refused(ticket, web):
    assert "ありません" in _content(ticket_id=1, attachment_id=999)[0]["text"]
    assert not web[1]


def test_type_is_judged_by_content(ticket, web):
    web[0][OWN] = b"<html>login</html>"
    content = _content()
    assert len(content) == 1 and "取得できませんでした" in content[0]["text"]


def test_download_is_capped(ticket, web, monkeypatch):
    monkeypatch.setattr(server, "_TICKET_IMAGE_MAX_DOWNLOAD", 2000)
    web[0][OWN] = PNG + b"\x00" * 3000
    assert "大きすぎます" in _content()[0]["text"]


# ── 縮小 ──────────────────────────────────────────────

def test_without_pillow(ticket, web, monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", None)
    web[0][OWN] = PNG
    assert base64.b64decode(_content()[1]["data"]) == PNG
    monkeypatch.setattr(server, "_TICKET_IMAGE_MAX_BYTES", 10)
    content = _content()
    assert len(content) == 1 and "Pillow" in content[0]["text"]


def test_huge_dimensions_are_refused_before_decoding():
    data = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR" + (50000).to_bytes(4, "big") * 2 + b"\x08\x06\x00\x00\x00"
    with pytest.raises(ValueError, match="大きすぎる"):
        server._shrink_image(data, "image/png")


def _encode(img, fmt, **opts):
    buf = io.BytesIO()
    img.save(buf, fmt, **opts)
    return buf.getvalue()


def test_large_images_are_shrunk_to_limits():
    Image = pytest.importorskip("PIL.Image")
    noise = Image.frombytes("RGB", (1500, 3000), random.Random(0).randbytes(1500 * 3000 * 3))
    for fmt, ctype in (("PNG", "image/png"), ("JPEG", "image/jpeg")):
        data, mime = server._shrink_image(_encode(noise, fmt), ctype)
        out = Image.open(io.BytesIO(data))
        assert len(data) <= server._TICKET_IMAGE_MAX_BYTES and max(out.size) <= server._TICKET_IMAGE_MAX_EDGE
        assert mime == "image/jpeg" and abs(out.height / out.width - 2) < 0.02


def test_screenshot_stays_png_and_metadata_is_removed():
    Image = pytest.importorskip("PIL.Image")
    shot = Image.new("RGBA", (1170, 2532), (255, 0, 0, 0))
    data, mime = server._shrink_image(_encode(shot, "PNG"), "image/png")
    out = Image.open(io.BytesIO(data))
    assert mime == "image/png" and out.size == (924, 2000)
    assert out.convert("RGB").getpixel((0, 0)) == (255, 255, 255)  # 透明は白

    exif = Image.Exif()
    exif[0x010E] = "SECRET-PLACE"
    exif[0x0112] = 6  # 90 度回転して表示する指定
    data, mime = server._shrink_image(_encode(Image.new("RGB", (40, 20)), "JPEG", exif=exif), "image/jpeg")
    out = Image.open(io.BytesIO(data))
    assert mime == "image/jpeg" and out.size == (20, 40)
    assert b"SECRET-PLACE" not in data and not out.getexif()


@pytest.mark.parametrize("fmt,ctype", [("GIF", "image/gif"), ("WEBP", "image/webp")])
def test_gif_and_webp(fmt, ctype):
    Image = pytest.importorskip("PIL.Image")
    data, mime = server._shrink_image(_encode(Image.new("RGB", (30, 20), "blue"), fmt), ctype)
    assert mime == "image/png" and Image.open(io.BytesIO(data)).size == (30, 20)


def test_broken_image_is_reported():
    pytest.importorskip("PIL.Image")
    with pytest.raises(ValueError, match="読み込めません"):
        server._shrink_image(PNG[:40], "image/png")

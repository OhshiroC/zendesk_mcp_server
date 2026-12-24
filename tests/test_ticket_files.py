"""チケットの添付ファイル (CSV・テキスト・PDF) の読み取り (get_ticket_file) のテスト。

What: 設定 OFF では隠れて拒否され、画像の設定とは独立していること。CSV は個人情報の列を見出しで判定して
      伏せ、日付や型番は残すこと。テキストと PDF はコメント本文と同じ規則でマスクすること。長いファイルを
      start で続きから読めること。文字コードを判定すること。読めないファイルは理由を返すこと。止まらない PDF は
      打ち切ること。氏名・住所はすべて架空。Zendesk には接続しない。
"""

import io
import json
import time
from pathlib import Path

import pytest

import server


NAME, ADDRESS = "佐藤健一", "東京都港区架空1-2-3"


@pytest.fixture
def files(monkeypatch):
    """add(中身, ファイル名, 種類) で添付ファイル 900 を差し替える。downloads に取得した URL を記録する。"""
    state = {"attachment": None, "downloads": []}

    def add(data, name="a.txt", ctype="text/plain", **kw):
        data = data.encode() if isinstance(data, str) else data
        state["data"] = data
        state["attachment"] = {"id": 900, "file_name": name, "content_type": ctype, "size": len(data),
                               "content_url": "https://example.zendesk.com/attachments/token/x", **kw}

    def download(url):
        state["downloads"].append(url)
        return state["data"]

    state["add"] = add
    monkeypatch.setattr(server, "zd_get", lambda path, params=None: {"comments": [{"attachments": [state["attachment"]]}]})
    monkeypatch.setattr(server, "_download_attachment", download)
    monkeypatch.setattr(server, "ENABLE_TICKET_FILES", True)
    monkeypatch.setattr(server, "ENABLE_TICKET_IMAGES", False)
    monkeypatch.setattr(server, "MASK_PII", True)
    # NER は「あるが何も検出しない」状態にし、規則だけでどこまで伏せるかを見る
    monkeypatch.setattr(server, "ner_available", lambda: True)
    monkeypatch.setattr(server, "_ner_segment_kinds", lambda seg: frozenset())
    return state


def _read(**args):
    res = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "get_ticket_file", "arguments": {"ticket_id": 1, "attachment_id": 900, **args}}})
    return res["result"]["content"][0]["text"]


def _names():
    return [t["name"] for t in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]]


# ── 設定 ──────────────────────────────────────────────

@pytest.mark.parametrize("files_on", [True, False])
@pytest.mark.parametrize("images_on", [True, False])
def test_setting_is_independent_from_images(files, monkeypatch, files_on, images_on):
    monkeypatch.setattr(server, "ENABLE_TICKET_FILES", files_on)
    monkeypatch.setattr(server, "ENABLE_TICKET_IMAGES", images_on)
    files["add"]("hello 1")
    assert ("get_ticket_file" in _names()) is files_on
    assert ("get_ticket_image" in _names()) is images_on
    assert ("「チケットの添付ファイルの読み取りを許可」" in _read()) is not files_on
    assert bool(files["downloads"]) is files_on


def test_manifest_setting_defaults_to_off():
    m = json.loads((Path(server.__file__).parent / "manifest.json").read_text(encoding="utf-8"))
    assert m["server"]["mcp_config"]["env"]["ZENDESK_ENABLE_TICKET_FILES"] == "${user_config.enable_ticket_files}"
    c = m["user_config"]["enable_ticket_files"]
    assert (c["title"], c["required"], c["default"]) == ("チケットの添付ファイルの読み取りを許可", False, False)


# ── CSV ───────────────────────────────────────────────

def test_csv_masks_personal_columns_and_keeps_data(files):
    files["add"]("日時,お名前,住所,電話番号,メールアドレス,型番,メモ\n"
                 f"2026-12-01 10:00,雲母坂 朔,架空の丘 7,9012345678,kira(at)example,AB-123,動作しません\n"
                 f"2026-12-02,,,,,CD-456,{NAME}です\n", "list.csv", "text/csv")
    out = _read()
    assert "日時,お名前,住所,電話番号,メールアドレス,型番,メモ" in out
    assert "2026-12-01 10:00,[NAME],[ADDRESS],[PHONE],[EMAIL],AB-123,動作しません" in out
    assert "2026-12-02,,,,,CD-456,[NAME]" in out
    assert "1〜2 / 全 2 行" in out


@pytest.mark.parametrize("header,expected", [
    ("氏名", "[NAME]"), ("user_name", "[NAME]"), ("firstName", "[NAME]"), ("Name", "[NAME]"), ("フリガナ", "[NAME]"),
    ("お客様", "[NAME]"), ("メールアドレス", "[EMAIL]"), ("連絡先", "[PHONE]"), ("City", "[ADDRESS]"), ("郵便番号", "[ADDRESS]"),
    ("製品名", None), ("ファイル名", None), ("device_name", None), ("filename", None), ("IPアドレス", None), ("capacity", None),
])
def test_csv_header_rules(header, expected):
    assert server._csv_column_placeholder(header) == expected


def test_csv_without_header_does_not_leak_first_row(files):
    files["add"](f"{NAME},{ADDRESS}\n{NAME},{ADDRESS}\n", "list.csv", "text/csv")
    out = _read()
    assert "佐藤" not in out and "港区" not in out


def test_csv_alphabet_only_cell_needs_ner(files, monkeypatch):
    # 英字だけの値は氏名かもしれないので、NER が無ければ伏せる。数字を含む型番や日付は残す
    monkeypatch.setattr(server, "ner_available", lambda: False)
    files["add"]("code,note\nAB-123,Kenichi\n", "a.csv", "text/csv")
    out = _read()
    assert "AB-123,[REDACTED]" in out and "Kenichi" not in out and "氏名検出（NER）が使えない" in out


@pytest.mark.parametrize("name,text", [
    ("a.tsv", "id\tお名前\n1\t雲母坂\n"), ("a.csv", "id;お名前\n1;雲母坂\n"), ("a.csv", 'id,お名前\n1,"雲母坂\n朔"\n'),
])
def test_csv_delimiters_and_multiline_cells(files, name, text):
    files["add"](text, name, "application/vnd.ms-excel")
    out = _read()
    assert "1,[NAME]" in out and "全 1 行" in out


def test_csv_extra_columns_and_empty(files):
    files["add"]("a,b\n1,2,3\n", "a.csv", "text/csv")
    assert "1,2,3" in _read()
    files["add"]("", "a.csv", "text/csv")
    assert "空" in _read()


def test_csv_with_huge_field_still_masks_columns(files):
    files["add"]("お名前,b\n雲母坂," + "あ" * 200_000 + "\n朔,2\n", "a.csv", "text/csv")
    out = _read()
    assert "[NAME],あああ" in out and "長いため省略" in out and "雲母坂" not in out
    assert "[NAME],2" in _read(start=2)


# ── テキスト ──────────────────────────────────────────

def test_text_is_masked_per_sentence(files):
    files["add"](f"起動しました\n{NAME}です。再起動しました\n連絡先 090-1234-5678\n")
    out = _read()
    assert "起動しました\n[NAME]再起動しました\n連絡先 [PHONE]" in out


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp932", "utf-16"])
def test_encodings(files, encoding):
    files["add"]("設定を変更しました".encode(encoding), "a.log", "application/octet-stream")
    assert "\n\n設定を変更しました" in _read()


def test_paging_covers_every_line_once(files):
    files["add"]("\n".join(f"line {i}" for i in range(1, 301)), "a.log")
    seen, start = [], 1
    for _ in range(50):
        out = _read(start=start, max_chars=500)
        seen += [ln for ln in out.split("\n") if ln.startswith("line ")]
        if "続きは start=" not in out:
            break
        start = int(out.split("続きは start=")[1].split(" ")[0])
    assert seen == [f"line {i}" for i in range(1, 301)]
    assert "全体の長さを超えています" in _read(start=999)


def test_long_line_is_masked_before_cutting(files):
    # 上限の位置に電話番号がかかっても、途中まで見えることはない
    files["add"]("あ" * 195 + "090-1234-5678" + "い" * 5000)
    out = _read(max_chars=200)
    assert "090" not in out and "長いため省略" in out


def test_mask_off_returns_raw(files, monkeypatch):
    monkeypatch.setattr(server, "MASK_PII", False)
    files["add"]("お名前\n雲母坂\n", "a.csv", "text/csv")
    assert "雲母坂" in _read()


# ── 拒否 ──────────────────────────────────────────────

@pytest.mark.parametrize("name,ctype,kw,msg", [
    ("a.zip", "application/zip", {}, "読めません"), ("a.png", "image/png", {}, "get_ticket_image"),
    ("a.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", {}, "読めません"),
    ("a.txt", "text/plain", {"malware_scan_result": "malware_found"}, "マルウェア"),
    ("a.txt", "text/plain", {"deleted": True}, "削除"),
])
def test_refused_without_download(files, name, ctype, kw, msg):
    files["add"]("x", name, ctype, **kw)
    assert msg in _read() and not files["downloads"]


def test_attachment_of_another_ticket_is_refused(files):
    files["add"]("x")
    assert "ありません" in _read(attachment_id=1) and not files["downloads"]


def test_binary_is_refused(files):
    files["add"](b"\x01\x00\x02\x00", "a.txt")
    assert "文字のファイルではない" in _read()


# ── PDF ───────────────────────────────────────────────

def _pdf(*pages):
    """ASCII の文章だけのページを持つ、最小の PDF。"""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET" if text else ""
        objs += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents {5 + 2 * i} 0 R "
                 "/Resources << /Font << /F1 3 0 R >> >> >>",
                 f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010} 00000 n \n".encode() for o in offsets)
    return out + f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()


def test_pdf_text_is_extracted_and_masked(files):
    pytest.importorskip("pypdf")
    files["add"](_pdf("Order AB-1 tel 090-1234-5678", ""), "a.pdf", "application/pdf")
    out = _read()
    assert "--- 1 ページ ---\nOrder AB-1 tel [PHONE]" in out
    assert "--- 2 ページ ---\n（文字がありません" in out
    assert "1〜2 / 全 2 ページ" in out


def test_pdf_paging(files):
    pytest.importorskip("pypdf")
    files["add"](_pdf(*[f"page {i} " + "x" * 150 for i in range(1, 6)]), "a.pdf", "application/pdf")
    out = _read(max_chars=200)
    assert "page 1" in out and "page 2" not in out and "続きは start=2 " in out
    out = _read(start=5)
    assert "--- 5 ページ ---\npage 5" in out and "続きは" not in out
    assert "全体の長さを超えています（全 5 ページ）" in _read(start=6)


def test_encrypted_and_broken_pdf(files):
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt("secret", algorithm="RC4-128")
    buf = io.BytesIO()
    writer.write(buf)
    files["add"](buf.getvalue(), "a.pdf", "application/pdf")
    assert "パスワードで保護" in _read()
    files["add"](b"%PDF-1.4 broken", "a.pdf", "application/pdf")
    assert "読み込めませんでした" in _read()
    files["add"](b"<html>login</html>", "a.pdf", "application/pdf")
    assert "取得できませんでした" in _read()


def test_endless_pdf_is_stopped(files, monkeypatch):
    monkeypatch.setattr(server, "_PDF_WORKER", "while True: pass")
    monkeypatch.setattr(server, "_PDF_TIMEOUT_SECONDS", 1)
    files["add"](_pdf("x"), "a.pdf", "application/pdf")
    started = time.monotonic()
    assert "中止しました" in _read()
    assert time.monotonic() - started < 10


def test_missing_pypdf_is_explained(files, monkeypatch):
    monkeypatch.setattr(server, "_PDF_WORKER", "import sys; sys.modules['pypdf'] = None\n" + server._PDF_WORKER)
    files["add"](_pdf("x"), "a.pdf", "application/pdf")
    assert "pip install pypdf" in _read()

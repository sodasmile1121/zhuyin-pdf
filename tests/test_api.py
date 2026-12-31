"""Tests for the FastAPI service (TestClient): success flow, error codes, rate limits, timeouts, downloads."""
import json
from datetime import datetime
import os
import re
import tempfile
import time
import unittest
from unittest import mock

import fitz
from fastapi.testclient import TestClient

import app.runner as runner
from app.config import Settings
from app.main import create_app

PDF = {"Content-Type": "application/pdf"}


def make_pdf(n_pages=2, text="小熊撐著一把又大又紅的雨傘，慢慢地走回家。"):
    doc = fitz.open()
    for _ in range(n_pages):
        page = doc.new_page()
        page.insert_text((72, 100), text, fontname="china-t", fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def make_scanned():
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100), False)
    pix.set_rect(pix.irect, (200, 200, 200))
    page.insert_image(page.rect, pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


def make_encrypted():
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "你好", fontname="china-t")
    data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
    doc.close()
    return data


def make_restricted():
    """Opens without a password, but the publisher forbade modifying and copying it."""
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "你好", fontname="china-t")
    data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_128, owner_pw="owner", user_pw="",
                       permissions=fitz.PDF_PERM_PRINT | fitz.PDF_PERM_ACCESSIBILITY)
    doc.close()
    return data


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = Settings(storage_dir=os.path.join(self.tmp.name, "results"), mp_start="fork",
                                 daily_limit_per_ip=0, daily_limit_global=0)
        self.client = TestClient(create_app(self.settings))

    def post(self, data, pages=None, client=None):
        url = "/api/convert" + (f"?pages={pages}" if pages else "")
        return (client or self.client).post(url, content=data, headers=PDF)

    def error_code(self, r):
        return r.json()["error"]["code"]


class TestSuccess(ApiTest):
    def test_convert_and_download(self):
        r = self.post(make_pdf(3))
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["total_pages"], 3)
        self.assertEqual(body["source_pages"], [1, 2, 3])
        self.assertGreaterEqual(body["output_pages"], 3)
        self.assertIn("notes", body)
        d = self.client.get(body["download_url"])
        self.assertEqual(d.status_code, 200)
        self.assertEqual(d.headers["content-type"], "application/pdf")
        self.assertTrue(d.content.startswith(b"%PDF"))
        self.assertIn("attachment", d.headers["content-disposition"])
        with fitz.open(stream=d.content, filetype="pdf") as doc:
            text = re.sub(r"[ㄅ-ㄩˊˇˋ˙\s]", "", "".join(p.get_text() for p in doc))
        self.assertIn("小熊撐著一把又大又紅的雨傘", text)

    def test_the_result_lasts_50_minutes_and_no_thumbnail_is_kept(self):
        body = self.post(make_pdf(1)).json()
        self.assertNotIn("thumbnail_url", body)
        self.assertEqual(sorted(os.listdir(self.settings.storage_dir)), [body["id"] + ".pdf"])
        left = datetime.fromisoformat(body["expires_at"]).timestamp() - time.time()
        self.assertTrue(2900 < left <= 3000, left)          # 50 minutes
        old = time.time() - 51 * 60
        os.utime(os.path.join(self.settings.storage_dir, body["id"] + ".pdf"), (old, old))
        gone = self.client.get(body["download_url"])
        self.assertEqual(gone.status_code, 404)
        self.assertIn("保存時間", gone.json()["error"]["message"])

    def test_purge_removes_expired_files(self):
        rid = self.post(make_pdf(1)).json()["id"]
        old = time.time() - 2 * 3600
        os.utime(os.path.join(self.settings.storage_dir, f"{rid}.pdf"), (old, old))
        from app.storage import LocalStorage
        self.assertEqual(LocalStorage(self.settings.storage_dir, 50).purge(), 1)

    def test_download_not_found(self):
        for rid in ("x" * 32, "../../etc/passwd"):
            self.assertEqual(self.client.get(f"/api/download/{rid}").status_code, 404)

    def test_every_response_carries_a_request_id_that_is_logged(self):
        ok = self.post(make_pdf(1)).json()
        bad = self.post(b"not a pdf").json()["error"]
        self.assertRegex(ok["request_id"], r"^[0-9a-f]{8}$")
        self.assertRegex(bad["request_id"], r"^[0-9a-f]{8}$")
        self.assertNotEqual(ok["request_id"], bad["request_id"])

    def test_page_selection(self):
        r = self.post(make_pdf(5), pages="4, 1-2")
        self.assertEqual(r.json()["source_pages"], [1, 2, 4])

    def test_pages_and_static(self):
        self.assertEqual(self.client.get("/healthz").json(), {"status": "ok"})
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertNotIn("__V__", home.text)                       # the version placeholder was replaced with a real number
        self.assertEqual(home.headers["cache-control"], "no-cache")
        for path in ("/static/style.css", "/static/app.js"):
            self.assertEqual(self.client.get(path).headers["cache-control"], "no-cache")   # don't let browsers use stale files
        self.assertIn("nosniff", self.client.get("/").headers["x-content-type-options"])

    def test_upload_is_not_kept(self):
        self.post(make_pdf(1))
        results = sorted(os.listdir(self.settings.storage_dir))
        self.assertEqual([r.rsplit(".", 1)[1] for r in results], ["pdf"])     # only the result, no original file and no thumbnail


class TestErrors(ApiTest):
    def test_not_pdf(self):
        r = self.post("這是一份純文字檔".encode())
        self.assertEqual((r.status_code, self.error_code(r)), (400, "not_pdf"))
        r = self.post(b"")
        self.assertEqual(self.error_code(r), "not_pdf")

    def test_corrupt_pdf(self):
        r = self.post(b"%PDF-1.7\n" + b"garbage" * 100)
        self.assertEqual((r.status_code, self.error_code(r)), (400, "corrupt_pdf"))

    def test_too_large(self):
        small = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", max_file_mb=1)
        client = TestClient(create_app(small))
        r = client.post("/api/convert", content=b"%PDF-" + b"x" * (1024 * 1024 + 10), headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (413, "file_too_large"))

    def test_encrypted(self):
        r = self.post(make_encrypted())
        self.assertEqual((r.status_code, self.error_code(r)), (400, "encrypted"))

    def test_restricted(self):
        r = self.post(make_restricted())
        self.assertEqual((r.status_code, self.error_code(r)), (400, "restricted"))
        self.assertIn("禁止修改或複製", r.json()["error"]["message"])
        r = self.client.post("/api/preview", content=make_restricted(), headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (400, "restricted"))

    def test_scanned(self):
        r = self.post(make_scanned())
        self.assertEqual((r.status_code, self.error_code(r)), (422, "scanned_pdf"))
        self.assertIn("掃描檔", r.json()["error"]["message"])

    def test_page_selection_errors(self):
        for spec in ("9", "5-3", "abc"):
            r = self.post(make_pdf(3), pages=spec)
            self.assertEqual((r.status_code, self.error_code(r)), (422, "page_selection_invalid"), spec)

    def test_too_many_pages_carries_total(self):
        r = self.post(make_pdf(35))
        self.assertEqual((r.status_code, self.error_code(r)), (422, "too_many_pages"))
        self.assertEqual(r.json()["error"]["details"], {"total_pages": 35, "max_pages": 30})
        self.assertEqual(self.post(make_pdf(35), pages="1-30").status_code, 200)

    def test_download_not_found(self):
        for rid in ("x" * 32, "../../etc/passwd", "short"):
            self.assertEqual(self.client.get(f"/api/download/{rid}").status_code, 404)

    def test_expired_result_is_gone(self):
        rid = self.post(make_pdf(1)).json()["id"]
        path = os.path.join(self.settings.storage_dir, f"{rid}.pdf")
        old = time.time() - 25 * 3600
        os.utime(path, (old, old))
        self.assertEqual(self.client.get(f"/api/download/{rid}").status_code, 404)
        self.assertFalse(os.path.exists(path))

    def test_timeout_kills_the_child(self):
        slow = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", convert_timeout_sec=1.0)
        client = TestClient(create_app(slow))
        with mock.patch.object(runner, "convert_pdf", lambda *a, **k: time.sleep(30)):
            t = time.time()
            r = self.post(make_pdf(1), client=client)
        self.assertEqual((r.status_code, self.error_code(r)), (504, "timeout"))
        self.assertLess(time.time() - t, 10)

    def test_crashing_child_does_not_take_the_service_down(self):
        def crash(*a, **k):
            os._exit(139)
        with mock.patch.object(runner, "convert_pdf", crash):
            r = self.post(make_pdf(1))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get("/healthz").status_code, 200)


class TestRateLimit(ApiTest):
    def test_per_ip_limit_counts_only_valid_conversions(self):
        s = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", daily_limit_per_ip=2)
        client = TestClient(create_app(s))
        self.assertEqual(self.post(b"not a pdf", client=client).status_code, 400)       # a failed validation doesn't spend quota
        self.assertEqual(self.post(make_pdf(1), pages="9", client=client).status_code, 422)   # an invalid page selection doesn't spend quota
        self.assertEqual(self.post(make_pdf(1), client=client).status_code, 200)
        self.assertEqual(self.post(make_pdf(1), client=client).status_code, 200)
        r = self.post(make_pdf(1), client=client)
        self.assertEqual((r.status_code, self.error_code(r)), (429, "rate_limited"))
        self.assertIn("resets_at", r.json()["error"]["details"])

    def test_scanned_pdf_does_not_spend_quota(self):
        doc = fitz.open()
        page = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
        pix.set_rect(pix.irect, (200, 200, 200))
        page.insert_image(page.rect, pixmap=pix)                  # an image only: no text layer, like a scan
        scanned = doc.tobytes()
        doc.close()
        s = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", daily_limit_per_ip=1, daily_limit_global=1)
        client = TestClient(create_app(s))
        for _ in range(3):                                          # more attempts than the limit
            r = self.post(scanned, client=client)
            self.assertEqual((r.status_code, self.error_code(r)), (422, "scanned_pdf"))
        self.assertEqual(self.post(make_pdf(1), client=client).status_code, 200)   # the quota is still intact
        r = self.post(make_pdf(1), client=client)
        self.assertEqual((r.status_code, self.error_code(r)), (429, "rate_limited"))

    def test_inline_text_too_tight_says_so_and_spends_no_quota(self):
        doc = fitz.open()
        page = doc.new_page()
        for i, c in enumerate("小熊撐著一把又大又紅的雨傘慢慢地走回家"):
            page.insert_text((72 + i * 5, 100), c, fontname="china-t", fontsize=14)   # 14 pt characters 5 pt apart
        tight = doc.tobytes()
        doc.close()
        s = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", daily_limit_per_ip=1, daily_limit_global=1)
        client = TestClient(create_app(s))
        for _ in range(2):
            r = client.post("/api/convert?mode=inline", content=tight, headers=PDF)
            self.assertEqual((r.status_code, self.error_code(r)), (422, "inline_too_tight"))
            self.assertIn("原頁大字", r.json()["error"]["message"])
        self.assertEqual(client.post("/api/convert?mode=keep", content=tight, headers=PDF).status_code, 200)

    def test_global_limit(self):
        s = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", daily_limit_global=1)
        client = TestClient(create_app(s))
        self.assertEqual(self.post(make_pdf(1), client=client).status_code, 200)
        r = self.post(make_pdf(1), client=client)
        self.assertEqual(r.json()["error"]["details"]["scope"], "global")


class TestFeedback(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = os.path.join(self.tmp.name, "fb", "feedback.jsonl")
        self.settings = Settings(storage_dir=os.path.join(self.tmp.name, "r"), feedback_file=self.file, mp_start="fork",
                                 feedback_daily_limit_per_ip=3)
        self.client = TestClient(create_app(self.settings))

    def send(self, **kw):
        body = {"kind": "problem", "message": "第三頁的注音有一個字錯了", **kw}
        return self.client.post("/api/feedback", json=body)

    def records(self):
        if not os.path.exists(self.file):
            return []
        import json
        return [json.loads(l) for l in open(self.file, encoding="utf-8")]

    def test_saved_without_ip_or_file_info(self):
        r = self.send(contact="a@example.com", error_code="file_too_large", ua="TestBrowser/1.0")
        self.assertEqual((r.status_code, r.json()), (200, {"ok": True}))
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["contact"], rec["error_code"], rec["ua"]), ("problem", "a@example.com", "file_too_large", "TestBrowser/1.0"))
        self.assertEqual(set(rec), {"time", "kind", "message", "contact", "link", "word", "reading", "error_code", "ua", "request_id"})   # no IP, filename or file contents

    def test_validation(self):
        self.assertEqual(self.send(message="好").status_code, 400)
        self.assertEqual(self.send(message="字" * 2001).status_code, 400)
        self.assertEqual(self.client.post("/api/feedback", content=b"not json").status_code, 400)
        self.assertEqual(self.client.post("/api/feedback", content=b"x" * 21000).status_code, 413)
        self.assertEqual(self.records(), [])

    def test_contact_page_kinds(self):
        post = lambda **kw: self.client.post("/api/feedback", json=kw)
        # a copyright notice needs a valid reply address
        self.assertEqual(post(kind="copyright", message="這份內容是我的著作，請處理。").status_code, 400)
        self.assertEqual(post(kind="copyright", message="這份內容是我的著作，請處理。", contact="not-an-email").status_code, 400)
        r = post(kind="copyright", message="這份內容是我的著作，請處理。" * 100, contact="owner@example.com", link="https://x.example/api/download/abc")
        self.assertEqual(r.status_code, 200)
        # a general message may be left without an address, but is longer-limited at 5000 characters and needs 10
        self.assertEqual(post(kind="contact", message="太短了").status_code, 400)
        self.assertEqual(post(kind="contact", message="字" * 5001).status_code, 400)
        self.assertEqual(post(kind="contact", message="想問可不可以支援更大的檔案。").status_code, 200)
        recs = self.records()
        self.assertEqual([r["kind"] for r in recs], ["copyright", "contact"])
        self.assertEqual(recs[0]["link"], "https://x.example/api/download/abc")
        self.assertEqual(recs[1]["link"], "")
        # the link field is ignored for the ordinary feedback kinds
        post(kind="problem", message="頁面打不開。", link="https://x.example")
        self.assertEqual(self.records()[-1]["link"], "")

    def test_zhuyin_report_needs_a_word_but_not_a_message(self):
        r = self.client.post("/api/feedback", json={"kind": "zhuyin", "message": "", "word": "夕陽", "reading": "ㄒㄧˋ"})
        self.assertEqual(r.status_code, 200)
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["word"], rec["reading"], rec["message"]), ("zhuyin", "夕陽", "ㄒㄧˋ", ""))
        r = self.client.post("/api/feedback", json={"kind": "zhuyin", "message": "很長的說明但沒有指出字詞", "word": ""})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.records()), 1)

    def test_word_and_reading_are_ignored_for_other_kinds(self):
        self.send(word="夕陽", reading="ㄒㄧˋ")
        (rec,) = self.records()
        self.assertEqual((rec["word"], rec["reading"]), ("", ""))

    def test_request_id_is_kept_only_if_well_formed(self):
        self.send(request_id="ab12cd34")
        self.send(request_id="<script>alert(1)</script>")
        self.assertEqual([r["request_id"] for r in self.records()], ["ab12cd34", ""])

    def test_unknown_kind_and_control_characters(self):
        self.send(kind="hack", message="hello\x00 world\x07 這是一則回饋")
        (rec,) = self.records()
        self.assertEqual(rec["kind"], "other")
        self.assertNotIn("\x00", rec["message"])
        self.assertNotIn("\x07", rec["message"])

    def test_honeypot_is_silently_dropped(self):
        self.assertEqual(self.send(website="http://spam.example").status_code, 200)
        self.assertEqual(self.records(), [])

    def test_rate_limit(self):
        for _ in range(3):
            self.assertEqual(self.send().status_code, 200)
        r = self.send()
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "rate_limited"))


if __name__ == "__main__":
    unittest.main()


class TestProgress(ApiTest):
    """progress=1: after the checks the answer streams page progress, then the answer itself; earlier refusals stay plain."""

    def lines(self, r):
        return [json.loads(l) for l in r.text.splitlines() if l.strip()]

    def test_streams_progress_then_result(self):
        for mode in ("keep", "reflow"):
            r = self.client.post(f"/api/convert?progress=1&mode={mode}", content=make_pdf(4), headers=PDF)
            self.assertEqual(r.status_code, 200)
            self.assertIn("ndjson", r.headers["content-type"])
            lines = self.lines(r)
            progress = [l["progress"] for l in lines if "progress" in l]
            self.assertTrue(any(p["stage"] == "read" for p in progress) and any(p["stage"] == "write" for p in progress), progress)
            self.assertEqual(progress[0]["stage"], "start")
            final = lines[-1]
            self.assertEqual(final["status"], 200)
            self.assertEqual(self.client.get(final["body"]["download_url"]).status_code, 200)

    def test_refusals_before_the_checks_pass_are_plain(self):
        r = self.client.post("/api/convert?progress=1", content=make_encrypted(), headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (400, "encrypted"))
        r = self.client.post("/api/convert?progress=1&pages=9", content=make_pdf(2), headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (422, "page_selection_invalid"))

    def test_error_after_the_checks_comes_in_the_stream(self):
        r = self.client.post("/api/convert?progress=1", content=make_scanned(), headers=PDF)
        self.assertEqual(r.status_code, 200)
        final = self.lines(r)[-1]
        self.assertEqual((final["status"], final["body"]["error"]["code"]), (422, "scanned_pdf"))

    def test_without_progress_the_answer_is_unchanged(self):
        r = self.post(make_pdf(2))
        self.assertEqual(r.status_code, 200)
        self.assertIn("application/json", r.headers["content-type"])
        self.assertIn("download_url", r.json())


class TestPreviewPageCache(ApiTest):
    """A page sent for preview is kept in memory for a few minutes: new numbers on it need no new upload."""

    def test_second_preview_needs_no_upload(self):
        r = self.client.post("/api/preview?font_pt=18", content=make_pdf(1), headers=PDF)
        self.assertEqual(r.status_code, 200)
        pid = r.headers["x-page-id"]
        self.assertRegex(pid, r"^[0-9a-f]{64}$")
        r2 = self.client.post(f"/api/preview?font_pt=30&page={pid}", headers=PDF)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.headers["content-type"], "image/jpeg")
        self.assertNotEqual(r.content, r2.content)            # really drawn again with the new size

    def test_unknown_page_asks_for_the_page(self):
        r = self.client.post("/api/preview?page=" + "0" * 64, headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "page_needed"))
        r = self.client.post("/api/preview?page=../../etc", headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (409, "page_needed"))

    def test_cache_forgets_old_pages(self):
        from app.main import PageCache
        c = PageCache(ttl=0.05, max_bytes=15)
        a = c.put(b"%PDF-aaaa")
        self.assertEqual(c.get(a), b"%PDF-aaaa")
        b = c.put(b"%PDF-bbbbbb")                              # over the size cap: the oldest page goes
        self.assertIsNone(c.get(a))
        self.assertEqual(c.get(b), b"%PDF-bbbbbb")
        time.sleep(0.08)
        self.assertIsNone(c.get(b))                            # past its time
        self.assertEqual(c.size, 0)


class TestRotatedPages(ApiTest):
    def test_a_page_turned_by_its_rotate_flag_is_converted_upright(self):
        """A page stored sideways and set right by /Rotate (2026-12-31): its text read as rotated text, and the file was
        refused as 「可能是純圖片」. The turn is made part of the page first, so the page is read as it is seen."""
        src = fitz.open()
        p = src.new_page()
        for i in range(3):
            p.insert_text((60, 90 + 40 * i), "小熊撐著一把又大又紅的雨傘，慢慢地走回家。", fontname="china-t", fontsize=14)
        doc = fitz.open()
        q = doc.new_page(width=842, height=595)
        q.show_pdf_page(q.rect, src, 0, rotate=90)
        q.set_rotation(90)
        for mode in ("inline", "keep", "reflow"):
            r = self.client.post(f"/api/convert?mode={mode}", content=doc.tobytes(), headers=PDF)
            self.assertEqual(r.status_code, 200, (mode, r.text))
            out = fitz.open(stream=self.client.get(r.json()["download_url"]).content, filetype="pdf")
            page = out[0]
            self.assertEqual((page.rotation, page.rect.width < page.rect.height), (0, True), mode)
            self.assertIn("ㄒㄩㄥˊ", page.get_text().replace("\n", ""), mode)


class TestNoChinese(ApiTest):
    @staticmethod
    def english_page_pdf(pages=1):
        doc = fitz.open()
        for i in range(pages):
            page = doc.new_page()
            if i == 0:
                page.insert_text((72, 100), "小熊撐著一把又大又紅的雨傘。", fontname="china-t", fontsize=14)
            else:
                page.insert_text((72, 100), "Name: ______  Class: 5-1  Score: 100", fontname="helv", fontsize=14)
        data = doc.tobytes()
        doc.close()
        return data

    def test_a_page_with_no_chinese_says_so_and_spends_no_quota(self):
        s = Settings(storage_dir=self.settings.storage_dir, mp_start="fork", daily_limit_per_ip=1, daily_limit_global=1)
        client = TestClient(create_app(s))
        for mode in ("keep", "inline", "reflow", "text"):
            r = client.post(f"/api/convert?pages=2&mode={mode}", content=self.english_page_pdf(2), headers=PDF)
            self.assertEqual((r.status_code, self.error_code(r)), (422, "no_chinese"), mode)
            self.assertEqual(r.json()["error"]["message"], "選的頁面沒有中文字，不需要加注音")
        self.assertEqual(client.post("/api/convert?pages=1", content=self.english_page_pdf(2), headers=PDF).status_code, 200)

    def test_a_whole_file_with_no_chinese(self):
        doc = fitz.open()
        doc.new_page().insert_text((72, 100), "Hello, world. 123", fontname="helv", fontsize=14)
        r = self.client.post("/api/convert", content=doc.tobytes(), headers=PDF)
        self.assertEqual((r.status_code, self.error_code(r)), (422, "no_chinese"))
        self.assertEqual(r.json()["error"]["message"], "這份 PDF 沒有中文字，不需要加注音")

    def test_the_preview_shows_the_page_with_the_reason(self):
        doc = fitz.open()
        doc.new_page().insert_text((72, 100), "Hello, world. 123", fontname="helv", fontsize=14)
        r = self.client.post("/api/preview?mode=inline", content=doc.tobytes(), headers=PDF)
        self.assertEqual((r.status_code, r.headers.get("X-Scan")), (200, "no_chinese"))

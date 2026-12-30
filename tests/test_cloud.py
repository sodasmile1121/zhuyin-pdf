"""Tests for the production pieces: config safety checks, Cloud Storage and Firestore backends (with fakes),
the purge endpoint and the legal page. Nothing here talks to Google Cloud."""
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.config import Settings
from app.limits import FirestoreLimiter, RateLimited
from app.main import create_app
from app.storage import GcsStorage


class FakeBlob:
    def __init__(self, bucket, name):
        self.bucket, self.name, self.data, self.time_created = bucket, name, None, None

    def upload_from_string(self, data, content_type=None):
        self.data, self.time_created = data, datetime.now(timezone.utc)
        self.bucket.blobs[self.name] = self

    def download_as_bytes(self):
        return self.data

    def delete(self):
        self.bucket.blobs.pop(self.name, None)


class FakeBucket:
    def __init__(self):
        self.blobs = {}

    def blob(self, name):
        return FakeBlob(self, name)

    def get_blob(self, name):
        return self.blobs.get(name)


class FakeGcsClient:
    def __init__(self):
        self._bucket = FakeBucket()

    def bucket(self, _name):
        return self._bucket

    def list_blobs(self, bucket):
        return list(bucket.blobs.values())


class GcsStorageTest(unittest.TestCase):
    def setUp(self):
        self.client = FakeGcsClient()
        self.storage = GcsStorage("b", 24 * 60, client=self.client)

    def test_roundtrip_and_kinds(self):
        rid = self.storage.save(b"%PDF-x", b"jpg")
        self.assertEqual(self.storage.read(rid), b"%PDF-x")
        self.assertEqual(self.storage.read(rid, "thumb"), b"jpg")
        self.assertGreater(self.storage.expires_at(rid), time.time())

    def test_bad_id_and_missing(self):
        self.assertIsNone(self.storage.read("../etc/passwd"))
        self.assertIsNone(self.storage.read("a" * 30))

    def test_a_purge_goes_on_past_a_file_another_purge_deleted(self):
        from google.api_core.exceptions import NotFound
        for _ in range(3):
            self.storage.save(b"x")
        blobs = list(self.client._bucket.blobs.values())
        for b in blobs:
            b.time_created = datetime.fromtimestamp(time.time() - 25 * 3600, timezone.utc)

        def gone():
            raise NotFound("No such object")
        blobs[0].delete = gone                        # deleted meanwhile by the other purge
        self.assertEqual(self.storage.purge(), 2)
        self.assertEqual(len(self.client._bucket.blobs), 1)   # only the one already gone (in the fake) is left listed

    def test_expired_is_refused_and_purged(self):
        rid = self.storage.save(b"x", b"y")
        for b in self.client._bucket.blobs.values():
            b.time_created = datetime.fromtimestamp(time.time() - 25 * 3600, timezone.utc)
        self.assertEqual(self.storage.purge(), 2)
        self.assertIsNone(self.storage.read(rid))


class FakeDoc:
    def __init__(self, store, key):
        self.store, self.key = store, key

    def get(self, transaction=None):
        d = self.store.get(self.key)
        return type("Snap", (), {"to_dict": lambda s: dict(d) if d else None})()


class FakeTxn:
    def __init__(self, store):
        self.store = store

    def set(self, ref, data):
        self.store[ref.key] = data


class FakeFirestore:
    def __init__(self):
        self.store = {}

    def collection(self, _name):
        return type("Col", (), {"document": lambda s, k: FakeDoc(self.store, k)})()

    def transaction(self):
        return FakeTxn(self.store)


class FirestoreLimiterTest(unittest.TestCase):
    def make(self, per_ip, global_limit, scope="convert", db=None):
        lim = FirestoreLimiter(per_ip, global_limit, "secret", scope, client=db or FakeFirestore())
        lim._transactional = lambda f: (lambda txn: f(txn))      # no real transactions without Firestore
        return lim

    def test_per_ip_limit(self):
        lim = self.make(2, 0)
        lim.consume("1.1.1.1")
        lim.consume("1.1.1.1")
        with self.assertRaises(RateLimited) as cm:
            lim.consume("1.1.1.1")
        self.assertEqual(cm.exception.scope, "ip")
        lim.consume("2.2.2.2")                                   # another IP is unaffected

    def test_global_limit(self):
        lim = self.make(0, 2)
        lim.consume("1.1.1.1")
        lim.consume("2.2.2.2")
        with self.assertRaises(RateLimited) as cm:
            lim.consume("3.3.3.3")
        self.assertEqual(cm.exception.scope, "global")

    def test_no_plaintext_ip_and_ttl_field(self):
        db = FakeFirestore()
        self.make(5, 5, db=db).consume("203.0.113.9")
        self.assertTrue(all("203.0.113.9" not in k for k in db.store))
        self.assertTrue(all("expires_at" in v for v in db.store.values()))

    def test_refund_gives_back_ip_and_global_quota(self):
        lim = self.make(1, 1)
        lim.consume("1.1.1.1")
        with self.assertRaises(RateLimited):
            lim.consume("1.1.1.1")
        lim.refund("1.1.1.1")
        lim.consume("1.1.1.1")                                   # allowed again

    def test_refund_never_goes_below_zero(self):
        lim = self.make(2, 2)
        lim.refund("1.1.1.1")
        lim.consume("1.1.1.1")
        lim.consume("1.1.1.1")
        with self.assertRaises(RateLimited):
            lim.consume("1.1.1.1")

    def test_scopes_do_not_share_counters(self):
        db = FakeFirestore()
        self.make(1, 0, "convert", db).consume("1.1.1.1")
        self.make(1, 0, "feedback", db).consume("1.1.1.1")       # would raise if the scopes collided


class ProductionConfigTest(unittest.TestCase):
    def test_unsafe_defaults_refuse_to_start(self):
        with self.assertRaises(RuntimeError) as cm:
            Settings(production=True).check_production()
        msg = str(cm.exception)
        for needle in ("ZHUYIN_IP_SECRET", "gcs", "firestore", "DAILY_LIMIT", "TRUST_PROXY"):
            self.assertIn(needle, msg)

    def test_safe_settings_pass(self):
        os.environ["ZHUYIN_IP_SECRET"] = "x"
        try:
            Settings(production=True, storage_backend="gcs", gcs_bucket="b", limiter_backend="firestore",
                     daily_limit_per_ip=5, daily_limit_global=100, trust_proxy_header=True).check_production()
        finally:
            del os.environ["ZHUYIN_IP_SECRET"]

    def test_development_is_unrestricted(self):
        Settings().check_production()


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def client(self, **kw):
        return TestClient(create_app(Settings(storage_dir=self.tmp.name, mp_start="fork", **kw)))

    def test_legal_page_has_source_and_links_to_contact(self):
        r = self.client(source_url="https://example.com/src").get("/legal")
        self.assertEqual(r.status_code, 200)
        self.assertIn("https://example.com/src", r.text)
        self.assertIn('href="/contact"', r.text)
        self.assertNotIn("__SOURCE__", r.text)
        self.assertNotIn("__V__", r.text)

    def test_legal_page_operator_and_email(self):
        plain = self.client().get("/legal").text
        self.assertIn("本網站為個人經營", plain)
        self.assertNotIn("mailto:", plain)
        self.assertNotIn("寄信到", plain)                         # no address configured: point to the contact form
        self.assertIn("透過<a href=\"/contact\">聯絡我們</a>告訴我們", plain)
        for ph in ("__ABOUT__", "__MAIL_OR__", "__MAIL_TO__"):
            self.assertNotIn(ph, plain)
        full = self.client(contact_email="help@example.com", operator_name="王小明").get("/legal").text
        self.assertIn("本網站由王小明個人經營，聯絡信箱：", full)
        self.assertEqual(full.count("mailto:help@example.com"), 3)   # header, copyright section, privacy section
        latin = self.client(operator_name="Mary Wang").get("/legal").text
        self.assertIn("本網站由 Mary Wang 個人經營", latin)
        evil = self.client(operator_name='<script>x</script>').get("/legal").text
        self.assertNotIn("<script>x</script>", evil)

    def test_contact_page_hides_email_unless_configured(self):
        none = self.client().get("/contact")
        self.assertEqual(none.status_code, 200)
        self.assertNotIn("mailto:", none.text)
        self.assertNotIn("__EMAIL__", none.text)
        shown = self.client(contact_email="help@example.com").get("/contact")
        self.assertIn("mailto:help@example.com", shown.text)

    def test_contact_email_is_escaped(self):
        r = self.client(contact_email='"><script>x</script>').get("/contact")
        self.assertNotIn("<script>x</script>", r.text)

    def test_home_has_source_link_and_terms_link(self):
        r = self.client(source_url="https://example.com/src").get("/")
        self.assertIn('href="https://example.com/src"', r.text)
        self.assertIn('href="/legal"', r.text)
        self.assertNotIn("__SOURCE__", r.text)

    def test_purge_endpoint_requires_token(self):
        c = self.client(purge_token="s3cret")
        self.assertEqual(c.post("/internal/purge").status_code, 404)
        self.assertEqual(c.post("/internal/purge", headers={"Authorization": "Bearer wrong"}).status_code, 404)
        r = c.post("/internal/purge", headers={"Authorization": "Bearer s3cret"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("deleted", r.json())

    def test_secrets_from_files_may_carry_a_trailing_newline(self):
        """`openssl rand ... | gcloud secrets create` stores a trailing newline; the token must still match."""
        os.environ["ZHUYIN_PURGE_TOKEN"] = "abc123\n"
        os.environ["ZHUYIN_IP_SECRET"] = "ipsecret\n"
        try:
            cfg = Settings()
        finally:
            del os.environ["ZHUYIN_PURGE_TOKEN"], os.environ["ZHUYIN_IP_SECRET"]
        self.assertEqual(cfg.purge_token, "abc123")
        self.assertEqual(cfg.ip_secret, "ipsecret")

    def test_purge_endpoint_disabled_without_token(self):
        self.assertEqual(self.client().post("/internal/purge", headers={"Authorization": "Bearer "}).status_code, 404)


if __name__ == "__main__":
    unittest.main()


class UmamiTest(unittest.TestCase):
    def client(self, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return TestClient(create_app(Settings(storage_dir=tmp.name, mp_start="fork", **kw)))

    def test_no_script_without_id(self):
        r = self.client().get("/")
        self.assertNotIn("umami", r.text)
        self.assertNotIn("__UMAMI__", r.text)

    def test_script_with_valid_id(self):
        uid = "123e4567-e89b-12d3-a456-426614174000"
        r = self.client(umami_website_id=uid).get("/")
        self.assertIn(f'data-website-id="{uid}"', r.text)
        self.assertIn('data-do-not-track="true"', r.text)

    def test_invalid_id_is_ignored_not_injected(self):
        r = self.client(umami_website_id='"><script>alert(1)</script>').get("/")
        self.assertNotIn("alert(1)", r.text)
        self.assertNotIn("umami.is", r.text)


class CspTest(unittest.TestCase):
    def test_csp_allows_the_hosts_the_umami_script_uses(self):
        """The Umami Cloud script loads from cloud.umami.is and posts to gateway.umami.is (checked against the live script)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        csp = TestClient(create_app(Settings(storage_dir=tmp.name, mp_start="fork"))).get("/").headers["content-security-policy"]
        script_src = [d for d in csp.split(";") if d.strip().startswith("script-src")][0]
        connect_src = [d for d in csp.split(";") if d.strip().startswith("connect-src")][0]
        self.assertIn("https://cloud.umami.is", script_src)
        self.assertIn("https://gateway.umami.is", connect_src)

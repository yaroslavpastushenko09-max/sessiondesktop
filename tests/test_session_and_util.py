import os, tempfile, unittest
from datetime import datetime
from tests.helpers import make_telethon_session
from core.session_manager import inspect_session_file, SessionManager
from core import secure_store, util
from config.settings import Settings


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_missing(self):
        self.assertFalse(inspect_session_file(os.path.join(self.d, "no.session"))[0])

    def test_valid_telethon(self):
        p = os.path.join(self.d, "a.session"); make_telethon_session(p)
        self.assertTrue(inspect_session_file(p)[0])

    def test_no_auth_key(self):
        p = os.path.join(self.d, "a.session"); make_telethon_session(p, auth=False)
        self.assertFalse(inspect_session_file(p)[0])

    def test_pyrogram_rejected(self):
        p = os.path.join(self.d, "a.session"); make_telethon_session(p, pyrogram=True)
        ok, msg = inspect_session_file(p)
        self.assertFalse(ok); self.assertIn("Pyrogram", msg)

    def test_garbage_and_wrong_ext(self):
        p = os.path.join(self.d, "g.session"); open(p, "wb").write(b"not sqlite at all" * 10)
        self.assertFalse(inspect_session_file(p)[0])
        q = os.path.join(self.d, "g.txt"); open(q, "w").write("x")
        self.assertFalse(inspect_session_file(q)[0])

    def test_inspect_does_not_modify_file(self):
        p = os.path.join(self.d, "a.session"); make_telethon_session(p)
        before = open(p, "rb").read(); inspect_session_file(p)
        self.assertEqual(before, open(p, "rb").read())

    def test_settings_roundtrip_and_secret_not_plain(self):
        s = Settings(os.path.join(self.d, "s.json")); sm = SessionManager(s)
        sm.remember("Акаунт", "/x/a.session", 123, "SECRETHASH")
        s2 = Settings(os.path.join(self.d, "s.json"))
        entry = SessionManager(s2).list()[0]
        self.assertNotIn("SECRETHASH", open(os.path.join(self.d, "s.json")).read())
        self.assertEqual(SessionManager(s2).api_hash(entry), "SECRETHASH")
        sm.forget("/x/a.session"); self.assertEqual(sm.list(), [])

    def test_corrupt_settings_file(self):
        p = os.path.join(self.d, "s.json"); open(p, "w").write("{broken")
        self.assertEqual(Settings(p).get("theme"), "dark")

    def test_secure_store(self):
        self.assertEqual(secure_store.unprotect(secure_store.protect("абв")), "абв")


class UtilTests(unittest.TestCase):
    def test_date_label(self):
        ts = int(datetime(2026, 12, 6, 12, 45, 32).timestamp())
        self.assertEqual(util.date_label(ts), "06 грудня 2026 року")
        self.assertEqual(util.fmt_time(ts), "12:45:32")

    def test_size_duration(self):
        self.assertEqual(util.fmt_size(0), ""); self.assertEqual(util.fmt_size(512), "512 Б")
        self.assertEqual(util.fmt_size(1536), "1.5 КБ"); self.assertEqual(util.fmt_duration(3725), "1:02:05")

    def test_dialog_date(self):
        now = datetime(2026, 12, 6, 15, 0)
        self.assertEqual(util.fmt_dialog_date(int(datetime(2026, 12, 6, 9, 5).timestamp()), now), "09:05")
        self.assertEqual(util.fmt_dialog_date(int(datetime(2026, 1, 2).timestamp()), now), "02.01.26")


if __name__ == "__main__":
    unittest.main()


class MigrationTests(unittest.TestCase):
    def test_old_settings_enable_thumbnails(self):
        import json
        d = tempfile.mkdtemp(); p = os.path.join(d, "s.json")
        json.dump({"auto_thumbnails": False, "theme": "light"}, open(p, "w"))
        s = Settings(p)
        self.assertTrue(s.get("auto_thumbnails")); self.assertEqual(s.get("theme"), "light")

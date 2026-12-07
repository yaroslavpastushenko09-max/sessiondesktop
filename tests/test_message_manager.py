import asyncio, os, tempfile, unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from tests.helpers import make_msg
from database.database import Database
from core.message_manager import MessageManager, convert_message, describe_media, preview_text

N = 1000


def fake_raw(i, chat=5, **kw):
    d = dict(id=i, date=datetime.fromtimestamp(1_700_000_000 + i, tz=timezone.utc), message=f"текст {i}",
             sender=NS(first_name="Іван", last_name="Петров", username="ivanpetrov"), sender_id=77, out=False,
             edit_date=None, fwd_from=None, reply_to=None, post_author=None, chat=NS(title="Чат"), chat_id=chat,
             photo=None, sticker=None, gif=None, voice=None, video_note=None, video=None, audio=None, document=None,
             geo=None, contact=None, poll=None, media=None, file=None, action=None, post=False)
    d.update(kw)
    return NS(**d)


class FakeService:
    """Імітує семантику Telethon iter_messages для історії 1..N."""
    def __init__(self): self.offline = False; self.calls = 0

    async def fetch_messages(self, chat_id, limit=None, offset_id=0, reverse=False, add_offset=0, **kw):
        self.calls += 1
        if self.offline:
            raise ConnectionError("offline")
        ids = list(range(1, N + 1))
        if reverse:
            ids = [i for i in ids if i > offset_id]
        else:
            ids = sorted([i for i in ids if (offset_id == 0 or i < offset_id)], reverse=True)
        return [fake_raw(i, chat_id) for i in ids[:limit]]


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(os.path.join(tempfile.mkdtemp(), "m.db"))
        self.svc = FakeService()
        self.mm = MessageManager(self.svc, self.db)

    def tearDown(self): self.db.close()

    def test_full_history_paging_no_dupes_no_gaps(self):
        async def go():
            msgs, cached = await self.mm.latest(5, "Чат", 60)
            self.assertFalse(cached); seen = {m.msg_id for m in msgs}
            self.assertEqual(max(seen), N)
            first = min(seen)
            while True:
                page, _ = await self.mm.older(5, first, "Чат", 60)
                if not page: break
                ids = {m.msg_id for m in page}
                self.assertFalse(ids & seen); seen |= ids; first = min(ids)
            return seen
        seen = asyncio.run(go())
        self.assertEqual(seen, set(range(1, N + 1)))
        self.assertEqual(self.db.count(5), N)

    def test_first_and_newer(self):
        async def go():
            f, _ = await self.mm.first(5, "Чат", 30)
            n, _ = await self.mm.newer(5, f[-1].msg_id, "Чат", 30)
            return f, n
        f, n = asyncio.run(go())
        self.assertEqual([m.msg_id for m in f], list(range(1, 31)))
        self.assertEqual(n[0].msg_id, 31)

    def test_offline_falls_back_to_cache(self):
        async def go():
            await self.mm.latest(5, "Чат", 60)
            self.svc.offline = True
            return await self.mm.latest(5, "Чат", 60), await self.mm.older(5, 950, "Чат", 10)
        (latest, c1), (older, c2) = asyncio.run(go())
        self.assertTrue(c1 and c2)
        self.assertEqual(latest[-1].msg_id, N); self.assertEqual(len(latest), 60)
        self.assertEqual([m.msg_id for m in older], list(range(941, 950)))

    def test_offline_without_cache_is_empty_not_crash(self):
        self.svc.offline = True
        msgs, cached = asyncio.run(self.mm.latest(5, "Чат", 60))
        self.assertEqual(msgs, []); self.assertTrue(cached)

    def test_empty_messages_skipped(self):
        out = self.mm._convert([fake_raw(1), NS(id=2, date=None), None], 5, "Чат")
        self.assertEqual([m.msg_id for m in out], [1])


class ConvertTests(unittest.TestCase):
    def test_sender_and_flags(self):
        r = fake_raw(10, edit_date=datetime(2026, 1, 1, tzinfo=timezone.utc), reply_to=NS(reply_to_msg_id=4), out=True)
        m = convert_message(r, 5, "Чат")
        self.assertEqual((m.sender_name, m.sender_username, m.sender_id), ("Іван Петров", "ivanpetrov", 77))
        self.assertTrue(m.out); self.assertEqual(m.reply_to, 4); self.assertTrue(m.edited)
        self.assertEqual(m.date, 1_700_000_010)

    def test_channel_post_uses_channel_name(self):
        m = convert_message(fake_raw(1, sender=None, sender_id=None, post=True, post_author="Редактор"), 5, "Мій канал")
        self.assertEqual(m.sender_name, "Мій канал"); self.assertEqual(m.post_author, "Редактор")

    def test_forward(self):
        m = convert_message(fake_raw(1, fwd_from=NS(from_name="Хтось")), 5, "Чат")
        self.assertEqual(m.fwd, "Хтось")

    def test_media_types(self):
        f = lambda **k: NS(**{**dict(size=2048, name="a.pdf", duration=None, mime_type="", emoji="", title="", performer=""), **k})
        self.assertEqual(describe_media(fake_raw(1, photo=object(), file=f()))[0], "photo")
        self.assertEqual(describe_media(fake_raw(1, document=object(), file=f(mime_type="application/pdf")))[0], "pdf")
        self.assertEqual(describe_media(fake_raw(1, document=object(), file=f(name="x.zip")))[0], "archive")
        self.assertEqual(describe_media(fake_raw(1, document=object(), file=f(name="x.bin")))[0], "document")
        self.assertEqual(describe_media(fake_raw(1, voice=object(), file=f(duration=7)))[0], "voice")
        self.assertEqual(describe_media(fake_raw(1, sticker=object(), document=object(), file=f(emoji="😀")))[0], "sticker")
        t, name, _, ex = describe_media(fake_raw(1, geo=NS(lat=50.4, long=30.5)))
        self.assertEqual((t, ex["lat"]), ("geo", 50.4))
        t, name, _, ex = describe_media(fake_raw(1, contact=NS(first_name="А", last_name="Б", phone_number="+380")))
        self.assertEqual((t, name, ex["phone"]), ("contact", "А Б", "+380"))
        poll = NS(poll=NS(question=NS(text="Питання?"), answers=[NS(text=NS(text="Так")), NS(text="Ні")]))
        t, name, _, ex = describe_media(fake_raw(1, poll=poll))
        self.assertEqual((t, name, ex["options"]), ("poll", "Питання?", ["Так", "Ні"]))
        self.assertEqual(describe_media(fake_raw(1))[0], "")

    def test_no_text_and_service(self):
        m = convert_message(fake_raw(1, message=None), 5, "Чат"); self.assertEqual(m.text, "")
        s = convert_message(fake_raw(2, message="", action=type("MessageActionPinMessage", (), {})()), 5, "Чат")
        self.assertEqual(s.media_type, "service"); self.assertIn("закріплено", s.text)
        self.assertIn("Фото", preview_text(fake_raw(1, photo=object(), file=NS(size=1, name="", duration=None, mime_type=""))))


if __name__ == "__main__":
    unittest.main()


class SyncTests(unittest.TestCase):
    def test_sync_all_loads_entire_history_and_is_cancellable(self):
        db = Database(os.path.join(tempfile.mkdtemp(), "s.db")); mm = MessageManager(FakeService(), db)
        seen = []
        total = asyncio.run(mm.sync_all(5, "Чат", seen.append, page=100))
        self.assertEqual(total, N); self.assertEqual(db.count(5), N); self.assertTrue(seen)
        db2 = Database(os.path.join(tempfile.mkdtemp(), "c.db")); mm2 = MessageManager(FakeService(), db2)
        asyncio.run(mm2.sync_all(5, "Чат", cancelled=lambda: True))
        self.assertEqual(db2.count(5), 0)

    def test_webpage_is_not_attachment(self):
        WebPage = type("MessageMediaWebPage", (), {})
        self.assertEqual(describe_media(fake_raw(1, media=WebPage()))[0], "")


class CardTests(unittest.TestCase):
    def test_call_and_gift_conversion(self):
        from core.cards import call_info, gift_info, endpoints
        Reason = type("PhoneCallDiscardReasonMissed", (), {})
        call = type("MessageActionPhoneCall", (), {})(); call.video = True; call.reason = Reason(); call.duration = None
        m = convert_message(fake_raw(1, message="", action=call, out=False), 5, "Анна")
        self.assertEqual((m.media_type, m.extra["reason"], m.extra["video"]), ("call", "Missed", True))
        self.assertEqual(call_info(m), ("Пропущений відеодзвінок", True, 0))
        call.duration = 83
        m2 = convert_message(fake_raw(2, message="", action=call, out=True), 5, "Анна")
        self.assertEqual(call_info(m2), ("Вихідний відеодзвінок", False, 83))
        self.assertEqual(endpoints(m2), ("Ви", "Анна"))
        gift = type("MessageActionStarGift", (), {})()
        gift.gift = NS(stars=100, title="Ведмедик", num=7); gift.message = NS(text="З днем народження!")
        g = convert_message(fake_raw(3, message="", action=gift), 5, "Анна")
        self.assertEqual(g.media_type, "gift")
        self.assertEqual(gift_info(g), ("Ведмедик #7", "З днем народження!", 100))
        prem = type("MessageActionGiftPremium", (), {})(); prem.months = 3
        self.assertEqual(gift_info(convert_message(fake_raw(4, message="", action=prem), 5, "А"))[0], "Telegram Premium на 3 міс.")
        self.assertIn("Дзвінок", preview_text(fake_raw(5, message="", action=call)))

    def test_waveform_and_size(self):
        from core.message_manager import decode_waveform
        bits = sum(v << (i * 5) for i, v in enumerate([0, 31, 10, 5, 20, 1, 2, 3]))
        data = bits.to_bytes(5, "little")
        self.assertEqual(decode_waveform(data, 100)[:3], [0, 31, 10])
        self.assertLessEqual(len(decode_waveform(bytes(range(100)), 48)), 48)
        f = NS(size=1, name="", duration=5, mime_type="", width=640, height=480, emoji="", title="", performer="")
        ex = describe_media(fake_raw(1, photo=object(), file=f))[3]
        self.assertEqual((ex["w"], ex["h"]), (640, 480))

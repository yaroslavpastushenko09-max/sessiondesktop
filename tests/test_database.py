import tempfile, unittest, os
from tests.helpers import make_msg
from database.database import Database, fts_query


class DbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Database(os.path.join(self.tmp, "t.db"))

    def tearDown(self):
        self.db.close()

    def test_no_duplicates_on_upsert(self):
        self.db.upsert_messages([make_msg(i) for i in range(1, 51)])
        self.db.upsert_messages([make_msg(i) for i in range(25, 76)])
        self.assertEqual(self.db.count(1), 75)

    def test_update_edited_text_is_searchable(self):
        self.db.upsert_messages([make_msg(1, text="старий текст")])
        self.db.upsert_messages([make_msg(1, text="новий вміст", edited=5)])
        self.assertEqual(len(self.db.search("старий")), 0)
        self.assertEqual(len(self.db.search("вміст")), 1)

    def test_pagination_order_and_equal_timestamps(self):
        self.db.upsert_messages([make_msg(i, date=1000 - i) for i in range(1, 101)])  # однакові/спадні дати
        page = self.db.get_before(1, 101, 30)
        self.assertEqual([m.msg_id for m in page], list(range(100, 70, -1)))
        nxt = self.db.get_before(1, page[-1].msg_id, 30)
        self.assertEqual(nxt[0].msg_id, 70)
        self.assertEqual([m.msg_id for m in self.db.get_after(1, 98, 10)], [99, 100])

    def test_cyrillic_case_insensitive_and_prefix(self):
        self.db.upsert_messages([make_msg(1, text="Привіт, ВЕЛИКИЙ світ")])
        self.assertEqual(len(self.db.search("великий")), 1)
        self.assertEqual(len(self.db.search("свіе")), 0)
        self.assertEqual(len(self.db.search("свіг")), 0)
        self.assertEqual(len(self.db.search("прив")), 1)       # префікс
        self.assertEqual(len(self.db.search('"великий світ"')), 1)  # фраза
        self.assertEqual(len(self.db.search('"світ великий"')), 0)

    def test_filters(self):
        self.db.upsert_messages([
            make_msg(1, chat=1, text="кіт", sender_name="Анна", sender_username="anna", date=100),
            make_msg(2, chat=2, text="кіт", sender_name="Борис", sender_username="boris", date=200, media_type="photo"),
        ])
        self.assertEqual(len(self.db.search("кіт")), 2)
        self.assertEqual(len(self.db.search("кіт", chat_id=1)), 1)
        self.assertEqual(self.db.search("кіт", sender="@boris")[0].msg_id, 2)
        self.assertEqual(len(self.db.search("кіт", date_from=150)), 1)
        self.assertEqual(len(self.db.search("кіт", date_to=150)), 1)
        self.assertEqual(len(self.db.search("", media_type="photo")), 1)

    def test_hostile_query_does_not_crash(self):
        self.db.upsert_messages([make_msg(1, text="a b c")])
        for q in ['"', '""', "AND OR NOT", "*", "(((", "a\"b", "NEAR(", "--"]:
            self.db.search(q)

    def test_clear(self):
        self.db.upsert_messages([make_msg(i) for i in range(5)])
        self.db.clear_all()
        self.assertEqual(self.db.count(), 0)
        self.assertEqual(len(self.db.search("повідомлення")), 0)

    def test_big_chat_100k(self):
        self.db.upsert_messages([make_msg(i, chat=7) for i in range(1, 100_001)])
        self.assertEqual(self.db.count(7), 100_000)
        self.assertEqual(len(self.db.get_latest(7, 60)), 60)
        self.assertEqual(len(self.db.search("повідомлення 99999")), 1)

    def test_fts_query_builder(self):
        self.assertEqual(fts_query('привіт "добрий день"'), '"привіт"* "добрий день"')


if __name__ == "__main__":
    unittest.main()

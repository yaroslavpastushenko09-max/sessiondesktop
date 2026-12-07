import asyncio, csv, json, os, tempfile, unittest
from tests.helpers import make_msg
from core.export import WRITERS, export_history


async def gen(msgs):
    for m in msgs:
        yield m


class ExportTests(unittest.TestCase):
    def run_fmt(self, fmt, msgs):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "out." + fmt)
        w = WRITERS[fmt](p, "Тестовий чат")
        n = asyncio.run(export_history(gen(msgs), w))
        self.assertEqual(n, len(msgs))
        return p

    def sample(self):
        return [make_msg(1, text="Привіт! Як справи?", out=False),
                make_msg(2, text='Рядок1\nРядок2, "лапки"', out=True, edited=1_700_100_000, reply_to=1),
                make_msg(3, text="", media_type="photo", media_size=2048, fwd="Канал X", date=1_700_000_000 + 90000)]

    def test_json(self):
        p = self.run_fmt("json", self.sample())
        data = json.load(open(p, encoding="utf-8"))
        self.assertEqual(data["chat"], "Тестовий чат")
        self.assertEqual(len(data["messages"]), 3)
        self.assertEqual(data["messages"][1]["reply_to"], 1)
        self.assertEqual(data["messages"][0]["sender_username"], "ivanpetrov")
        self.assertIn("Фото", data["messages"][2]["attachment"])

    def test_json_empty(self):
        p = self.run_fmt("json", [])
        self.assertEqual(json.load(open(p, encoding="utf-8"))["messages"], [])

    def test_csv(self):
        p = self.run_fmt("csv", self.sample())
        rows = list(csv.reader(open(p, encoding="utf-8-sig", newline="")))
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[2][7], 'Рядок1\nРядок2, "лапки"')
        self.assertEqual(rows[2][6], "out")

    def test_txt_has_dates_authors_ids(self):
        t = open(self.run_fmt("txt", self.sample()), encoding="utf-8").read()
        self.assertIn("Іван Петров", t); self.assertIn("@ivanpetrov", t)
        self.assertIn("ID повідомлення: 1", t); self.assertIn("(редаговано)", t)
        self.assertIn("року", t); self.assertEqual(t.count("━" * 20), 3)  # 2 дні + кінець

    def test_html_escapes(self):
        m = make_msg(1, text="<script>alert(1)</script>")
        t = open(self.run_fmt("html", [m]), encoding="utf-8").read()
        self.assertNotIn("<script>alert", t); self.assertIn("&lt;script&gt;", t)

    def test_cancel_closes_file(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "o.json")
        w = WRITERS["json"](p, "x")
        asyncio.run(export_history(gen(self.sample()), w, is_cancelled=lambda: True))
        json.load(open(p, encoding="utf-8"))  # файл валідний


if __name__ == "__main__":
    unittest.main()

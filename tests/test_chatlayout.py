import math, unittest
from tests.helpers import make_msg
from chatlayout import build_layout, classify

def measure(text, w, size, bold=False):
    if not text:
        return 0, 0
    cw = size * 0.5
    lines = sum(max(1, math.ceil(len(l) * cw / w)) for l in text.split("\n"))
    return min(w, max(len(l) for l in text.split("\n")) * cw), lines * size * 1.3

class LayoutTests(unittest.TestCase):
    W = 400
    def lay(self, **kw):
        return build_layout(make_msg(1, **kw), self.W, measure, 15)

    def test_kinds(self):
        for t, k in [("photo", "visual"), ("video", "visual"), ("gif", "visual"), ("voice", "voice"), ("audio", "voice"),
                     ("video_note", "round"), ("sticker", "sticker"), ("call", "card"), ("gift", "card"),
                     ("service", "service"), ("pdf", "text"), ("", "text")]:
            self.assertEqual(classify(make_msg(1, media_type=t)), k)

    def test_text_bubble_grows_with_text_and_stays_in_screen(self):
        a, b = self.lay(text="hi"), self.lay(text="дуже довге повідомлення " * 20)
        self.assertGreater(b["h"], a["h"]); self.assertLessEqual(b["bw"], self.W * 0.84 + 1)

    def test_photo_uses_natural_aspect_and_is_big(self):
        m = make_msg(1, media_type="photo", media_extra='{"w":1000,"h":500}')
        l = build_layout(m, self.W, measure, 15)
        self.assertAlmostEqual(l["mw"] / l["mh"], 2.0, 1); self.assertGreater(l["mw"], self.W * 0.6)
        tall = build_layout(m, self.W, measure, 15, nat=(500, 2000))
        self.assertLessEqual(tall["mh"], self.W * 1.1)

    def test_media_and_cards_heights_positive(self):
        for t, ex in [("voice", '{"duration":7}'), ("video_note", ""), ("sticker", '{"w":512,"h":512}'),
                      ("call", '{"duration":83,"reason":"Hangup"}'), ("gift", '{"title":"Ведмедик","stars":50,"comment":"привіт"}'),
                      ("document", ""), ("poll", '{"options":["a","b"]}')]:
            l = self.lay(media_type=t, media_extra=ex, text="підпис")
            self.assertGreater(l["h"], 40, t)

    def test_call_card_content(self):
        l = self.lay(media_type="call", media_extra='{"duration":83}', text="", out=True)
        texts = [x[0] for x in l["lines"]]
        self.assertIn("Вихідний дзвінок", texts); self.assertTrue(any("1:23" in t for t in texts))

    def test_layout_scales_with_density(self):
        m = make_msg(1, media_type="voice")
        self.assertGreater(build_layout(m, 800, measure, 30, d=2)["h"], build_layout(m, 400, measure, 15, d=1)["h"])

if __name__ == "__main__":
    unittest.main()

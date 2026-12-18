import tempfile
import unittest
from pathlib import Path
import requests
from data.press_monitor import check_press, parse_feed

RSS = '''<rss><channel>
<item><title> भोपाल में अपराध के आंकड़े जारी </title><link>https://www.bhaskar.com/a</link><pubDate>Fri, 18 Dec 2026 13:32:02 +0000</pubDate></item>
<item><title>बिजली कटौती</title><link>https://www.bhaskar.com/b</link><pubDate>Fri, 18 Dec 2026 13:32:02 +0000</pubDate></item>
<item><title>अपराध खबर</title><link>http://insecure.example/c</link><pubDate>Fri, 18 Dec 2026 13:32:02 +0000</pubDate></item>
</channel></rss>'''


class PressMonitorTests(unittest.TestCase):
    def test_only_https_keyword_stories_are_flagged(self):
        rows = parse_feed(RSS, 'X')
        self.assertEqual([r['link'] for r in rows], ['https://www.bhaskar.com/a'])

    def test_feed_failure_keeps_earlier_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'p.json'
            ok = lambda *a, **k: type('R', (), {'content': RSS.encode(), 'raise_for_status': lambda s: None})()
            check_press(path, get=ok)
            def down(*a, **k): raise requests.ConnectionError()
            report = check_press(path, get=down)
            self.assertEqual(report['failed_feeds'], ['Dainik Bhaskar'])
            self.assertEqual(len(report['candidates']), 1)


if __name__ == '__main__':
    unittest.main()


class UnreviewedTests(unittest.TestCase):
    def test_classify_and_label(self):
        from data.unreviewed import classify
        self.assertEqual(classify('थाना टीला: हत्या का प्रयास'), ('Violent Assault', ['assault']))
        self.assertEqual(classify('रन भोपाल रन का आयोजन'), ('Non-crime police update', []))
        self.assertEqual(classify('बड़ी सफलता', 'आरोपी गिरफ्तार')[0], 'Other police action')

    def test_thana_names_are_english_and_variants_merge(self):
        from data.unreviewed import unit_from
        self.assertEqual(unit_from('थाना अयोध्यानगर पुलिस'), 'Ayodhya Nagar')
        self.assertEqual(unit_from('थाना अयोध्या नगर पुलिस'), 'Ayodhya Nagar')
        self.assertEqual(unit_from('थाना प्रभारी उपस्थित'), 'Bhopal Police')

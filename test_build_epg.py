import gzip
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from build_epg import discover_channels, parse_schedule, build_xml, due, run, TZ, update_artwork_history

CATALOG = '''<div id="channel-grid">
<a href="/programacion/la-1" title="Programación La 1">La 1</a>
<a href="https://sincroguia-tv.expansion.com/programacion/canal-nuevo">Canal &amp; Nuevo</a>
<a href="/programacion/la-1">Duplicado</a>
<a href="https://example.org/programacion/otro">Otro</a>
<a href="/programacion-tv">Parrilla</a>
</div>'''
CHANNEL = {"id": "La1.es", "name": "La 1", "catalog_name": "La 1", "slug": "la-1"}
SCHEDULE = '''<div id="eventListContainer"><div class="m-schedule-day">
<div class="m-program" id="event-1"><meta itemprop="image" content="https://example.org/portrait.jpg">
<time itemprop="startDate" content="2026-12-20T22:50:00+00:00"></time>
<time itemprop="endDate" content="2026-12-21T00:35:00+00:00"></time>
<h2 class="m-program__title"><a>Programa &amp; Cine</a></h2>
<div class="m-program__image"><picture><source srcset="https://example.org/w400.webp 400w, https://example.org/w1000.webp 1000w"><img class="m-program__image-cover" src="https://example.org/wide.jpg"></picture></div>
</div><div class="m-program" id="event-2"><meta itemprop="image" content="https://example.org/same.jpg">
<time itemprop="startDate" content="2026-12-21T00:35:00+00:00"></time><time itemprop="endDate" content="2026-12-21T01:00:00+00:00"></time>
<h2 class="m-program__title">Segundo programa</h2><img class="m-program__image-cover" src="https://example.org/same.jpg">
</div><div class="m-program"><h2 class="m-program__title">Sin fechas</h2></div>
</div></div>'''


class TestEpg(unittest.TestCase):
    def test_catalog(self):
        channels = discover_channels(CATALOG)
        self.assertEqual([x["id"] for x in channels], ["La1.es", "canal-nuevo.sincro"])
        self.assertEqual(channels[1]["name"], "Canal & Nuevo")

    def test_midnight_and_artwork(self):
        _, programmes = parse_schedule(SCHEDULE, CHANNEL)
        self.assertEqual(len(programmes), 2)
        first = programmes[0]
        self.assertEqual(first["start"].day, 20)
        self.assertEqual(first["stop"].day, 21)
        self.assertEqual(first["stop"].hour, 1)
        self.assertEqual(first["images"], [("poster", "https://example.org/portrait.jpg"), ("fanart", "https://example.org/w1000.webp")])
        self.assertEqual(programmes[1]["images"], [("unknown", "https://example.org/same.jpg")])
        xml = build_xml([CHANNEL], programmes, {})
        root = ET.fromstring(gzip.decompress(gzip.compress(xml)))
        self.assertEqual(root.find("programme/title").text, "Programa & Cine")
        self.assertEqual([x.attrib.get("type") for x in root.findall("programme")[0].findall("icon")], ["poster", "fanart"])

    def test_generic_art_requires_stable_images_across_days(self):
        def root(day, picture):
            return ET.fromstring(f'<tv><channel id="a"/><programme channel="a" start="{day}190000 +0100"><title>Beta Podcast</title><icon type="fanart" src="https://example.org/{picture}.jpg"/></programme></tv>')
        today = date(2026, 12, 30)
        previous = update_artwork_history(root("20261228", "same"), None, today)
        current = update_artwork_history(root("20261229", "same"), previous, today)
        article = current.find("programme-artwork")
        self.assertEqual(article.get("title"), "betapodcast")
        self.assertNotEqual(article.get("first"), article.get("last"))
        missing = update_artwork_history(ET.fromstring('<tv><channel id="a"/></tv>'), current, today)
        self.assertEqual(len(missing.findall("programme")), 0)
        self.assertEqual(missing.find("programme-artwork").get("fanart"), "https://example.org/same.jpg")
        changed = update_artwork_history(root("20261230", "other"), current, today)
        self.assertEqual(changed.find("programme-artwork").get("first"), changed.find("programme-artwork").get("last"))

    def test_missing_data_does_not_invent_programmes(self):
        self.assertEqual(parse_schedule("<html>empty</html>", CHANNEL), ("", []))

    def test_23_hour_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            now = datetime.now(timezone.utc)
            (out / "status.json").write_text(json.dumps({"started_utc": (now-timedelta(hours=22, minutes=59)).isoformat()}))
            self.assertFalse(due(out, now))
            self.assertTrue(due(out, now+timedelta(minutes=1)))

    def test_invalid_result_keeps_previous(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "epg.xml.gz").write_bytes(b"old valid output")
            with patch("build_epg.Fetcher") as fetcher:
                fetcher.return_value.get.return_value = CATALOG
                with self.assertRaises(RuntimeError):
                    run(out, True)
            self.assertEqual((out / "epg.xml.gz").read_bytes(), b"old valid output")


if __name__ == "__main__":
    unittest.main()

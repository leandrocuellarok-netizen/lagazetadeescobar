import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class LocalityNavigationParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_localities = False
        self.current_href = None
        self.current_text = ""
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "nav" and "localities" in classes:
            self.in_localities = True
        elif self.in_localities and tag == "a":
            self.current_href = attrs.get("href")
            self.current_text = ""

    def handle_data(self, data):
        if self.in_localities and self.current_href is not None:
            self.current_text += data

    def handle_endtag(self, tag):
        if tag == "a" and self.in_localities and self.current_href is not None:
            self.links.append((self.current_href, self.current_text.strip()))
            self.current_href = None
            self.current_text = ""
        elif tag == "nav" and self.in_localities:
            self.in_localities = False


class TestLocalityDeepLinks(unittest.TestCase):
    def test_homepage_links_exactly_seven_official_localities(self):
        homepage = (ROOT / "index.html").read_text(encoding="utf-8")
        parser = LocalityNavigationParser()
        parser.feed(homepage)

        expected = [
            "Belén de Escobar",
            "Garín",
            "Ingeniero Maschwitz",
            "Maquinista Savio",
            "Matheu",
            "Loma Verde",
            "24 de Febrero",
        ]
        self.assertEqual([label for _, label in parser.links], expected)
        for href, label in parser.links:
            self.assertTrue(href.startswith("noticias/?localidad="))
            self.assertEqual(parse_qs(urlsplit(href).query).get("localidad"), [label])

        self.assertNotIn("El Cazador y Puerto Paraná se incluyen dentro de Belén de Escobar", homepage)
        self.assertNotIn("Maquinista Francisco Savio", homepage)

    def test_archive_applies_locality_query_parameter(self):
        archive = (ROOT / "noticias" / "index.html").read_text(encoding="utf-8")
        self.assertIn("new URLSearchParams(window.location.search)", archive)
        self.assertIn('params.get("localidad")', archive)
        self.assertIn("locality.value = requestedLocality;", archive)
        self.assertIn("foro-seguridad-matheu-2026.html", archive)


if __name__ == "__main__":
    unittest.main()

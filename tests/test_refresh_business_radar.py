import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import refresh_business_radar as radar


class RadarTests(unittest.TestCase):
    def test_normalize_accents(self):
        self.assertEqual(radar.normalize("Belén de Escobar"), "belen de escobar")

    def test_locality_match_all_seven(self):
        examples = [
            ("Belén de Escobar", "La actividad de pymes en Belén de Escobar"),
            ("Garín", "Una empresa abre una planta en Garín, Escobar"),
            ("Ingeniero Maschwitz", "Comercios de Ingeniero Maschwitz"),
            ("Maquinista Savio", "Industria y empleo en Maquinista Savio"),
            ("Matheu", "Un emprendimiento de Matheu, Escobar"),
            ("Loma Verde", "La fábrica de Loma Verde, Escobar"),
            ("24 de Febrero", "El barrio 24 de Febrero suma comercios"),
        ]
        by_name = {loc["name"]: loc for loc in radar.LOCALITIES}
        for name, text in examples:
            with self.subTest(name=name):
                self.assertTrue(radar.locality_match(by_name[name], text))

    def test_business_terms(self):
        self.assertTrue(radar.business_match("Una pyme industrial abrió un comercio"))
        self.assertTrue(radar.business_match("Abrió un centro comercial con locales y supermercado"))
        self.assertTrue(radar.business_match("277 empresas participaron de una ronda de negocios"))
        self.assertTrue(radar.business_match("Una planta industrial abrirá en Garín"))
        self.assertTrue(radar.business_match("Se incorporan emprendimientos locales al mercado"))
        self.assertFalse(radar.business_match("La planta es un emprendimiento de almacenamiento de energía"))
        self.assertFalse(radar.business_match("Obras en una planta de baterías y suspensión de trabajos"))
        self.assertFalse(radar.business_match("Una jornada deportiva y cultural"))
        self.assertFalse(radar.business_match("Jornada solidaria: vecinos transforman espacios comunitarios"))
        self.assertFalse(radar.business_match("Alquilaron una casa para preparar un robo"))

    def test_blocks_aggregator_and_social_urls(self):
        self.assertTrue(radar.valid_feed_item_url("https://news.google.com/rss/articles/abc"))
        self.assertTrue(radar.valid_feed_item_url("https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fexample.com%2Farticle"))
        self.assertFalse(radar.valid_article_url("https://news.google.com/rss/articles/abc"))
        self.assertFalse(radar.valid_article_url("https://facebook.com/empresa"))
        self.assertFalse(radar.valid_article_url("https://www.bing.com/news/apiclick.aspx"))
        self.assertTrue(radar.valid_article_url("https://www.escobar.gob.ar/noticias/empresa"))

    def test_discovery_uses_two_web_rss_providers(self):
        providers = [provider for provider, _ in radar.discovery_feeds(radar.LOCALITIES[0])]
        self.assertEqual(providers, ["Bing News RSS", "Google News RSS"])

    def test_dedupe_keeps_latest_story_per_locality_and_day(self):
        stories = [
            {"id": "old", "locality_slug": "loma-verde", "published_at": "2026-11-30T12:00:00+00:00"},
            {"id": "new", "locality_slug": "loma-verde", "published_at": "2026-11-30T15:00:00+00:00"},
            {"id": "other-day", "locality_slug": "loma-verde", "published_at": "2026-11-29T12:00:00+00:00"},
        ]
        result = radar.dedupe_stories(stories)
        self.assertEqual([s["id"] for s in result], ["new", "other-day"])

    def test_page_metadata_collects_publisher_links(self):
        parser = radar.PageMetadata()
        parser.feed('<html><head><link rel="canonical" href="/nota"></head><body><a href="https://publisher.example/story">Nota</a></body></html>')
        self.assertEqual(parser.links, ["https://publisher.example/story"])
        self.assertEqual(parser.canonical, "/nota")

    def test_parse_feed(self):
        xml = """<?xml version="1.0"?><rss><channel><item>
        <title>Pyme de Garín</title><link>https://example.com/noticia</link>
        <pubDate>Mon, 30 Nov 2026 12:00:00 GMT</pubDate>
        <description>Una empresa local amplía su planta.</description>
        <source url="https://example.com">Medio Local</source>
        </item></channel></rss>"""
        items = radar.parse_feed(xml)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source_name"], "Medio Local")
        self.assertIn("Pyme", items[0]["title"])

    def test_locality_metadata_rejects_district_wide_story(self):
        garin = next(loc for loc in radar.LOCALITIES if loc["slug"] == "garin")
        self.assertFalse(radar.locality_in_metadata(
            garin,
            "Finde Gastronómico en Escobar: más de 100 locales adheridos",
            "Una propuesta comercial para todo el partido; la bajada no especifica una localidad.",
        ))
        self.assertTrue(radar.locality_in_metadata(
            garin,
            "Garín sumará una nueva planta industrial",
            "Addnice proyecta instalar sus operaciones en Garín.",
        ))

    def test_published_business_coverage_requires_complete_recent_local_records(self):
        now = dt.datetime(2026, 12, 2, 1, 7, tzinfo=dt.timezone.utc)

        def article(locality, path, event_date, published_at="2026-11-30T12:00:00-03:00"):
            return {
                "path": path, "title": "Actividad empresarial en " + locality,
                "deck": "Una novedad productiva con fuente consultada.",
                "locality": locality, "category": "Economía y empresas",
                "business_category": True, "published_at": published_at,
                "published_label": "30/11/2026 12:00 ART", "event_date": event_date,
                "source_urls": ["https://example.org/fuente"], "source_count": 1,
                "source_records": [{"url": "https://example.org/fuente", "attribution": "Fuente principal"}],
                "source_consulted_at": "2026-12-01T22:07:00-03:00",
                "evidence_note_present": True,
            }

        articles = [
            article("Belén de Escobar", "belen.html", "2026-12-01"),
            article("Garín", "garin.html", "2026-11-04"),
            article("Ingeniero Maschwitz", "maschwitz.html", "2026-11-24"),
            article("Maquinista Savio", "savio.html", "2026-11-13"),
            article("Loma Verde", "ecosan.html", "2026-11-13", "2026-11-30T17:00:00-03:00"),
            {
                **article("Loma Verde", "quo.html", "2026-11-24", "2026-11-30T13:30:00-03:00"),
                "source_urls": [
                    "https://portalharas.com/",
                    "https://www.iprofesional.com/realestate/470284-tres-shoppings-llegan-a-zona-norte-que-marcas-tendran-y-cuando-abriran",
                ],
                "source_count": 2,
                "source_records": [
                    {"url": "https://www.iprofesional.com/realestate/470284-tres-shoppings-llegan-a-zona-norte-que-marcas-tendran-y-cuando-abriran", "attribution": "iProfesional: nota periodística principal"},
                    {"url": "https://portalharas.com/", "attribution": "Portal Haras: sitio comercial del proyecto"},
                ],
            },
            article("Matheu", "matheu.html", None),
            article("24 de Febrero", "barrio.html", "2026-08-30", "2026-09-01T12:00:00-03:00"),
            article("Partido de Escobar", "distrito.html", "2026-11-24"),
        ]
        coverage = radar.build_published_business_coverage(articles, now)
        self.assertEqual(coverage["with_business_story"], [
            "Belén de Escobar", "Garín", "Ingeniero Maschwitz", "Maquinista Savio", "Loma Verde"
        ])
        self.assertEqual(coverage["without_eligible_story"], ["Matheu", "24 de Febrero"])
        loma_verde = next(x for x in coverage["records"] if x["locality"] == "Loma Verde")
        self.assertEqual(loma_verde["article_path"], "quo.html")
        self.assertEqual(loma_verde["event_date_local"], "24/11/2026")
        self.assertEqual(
            loma_verde["source_url"],
            "https://www.iprofesional.com/realestate/470284-tres-shoppings-llegan-a-zona-norte-que-marcas-tendran-y-cuando-abriran",
        )
        self.assertEqual(loma_verde["source_domain"], "www.iprofesional.com")

    def test_home_section_covers_seven_zones_and_escapes(self):
        data = {
            "generated_at_local": "01/12/2026 22:07 ART",
            "coverage": {
                "with_business_story": ["Garín"],
                "without_eligible_story": [loc["name"] for loc in radar.LOCALITIES if loc["name"] != "Garín"],
                "window_days": 45,
            },
            "published_business_records": [{
                "locality": "Garín", "locality_slug": "garin",
                "title": "Empresa <script>alert(1)</script>",
                "summary": "Descripción segura", "category": "Economía y empresas",
                "article_url": "noticias/garin.html", "source_url": "https://example.com/noticia",
                "source_domain": "example.com", "event_date_local": "25/11/2026",
                "published_local": "01/12/2026 11:00 ART",
                "source_consulted_local": "01/12/2026 10:58 ART", "source_count": 2,
            }],
            "stories": [{"locality": "Garín", "title": "Pista RSS que no debe contar como cobertura"}],
        }
        rendered = radar.render_home_section(data)
        for loc in radar.LOCALITIES:
            self.assertIn(loc["name"], rendered)
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertEqual(rendered.count('<article class="article">'), 7)
        self.assertIn("1/7", rendered)
        self.assertIn("noticias/garin.html", rendered)
        self.assertIn("Fuente original", rendered)
        self.assertNotIn("Pista RSS que no debe contar como cobertura", rendered)
        self.assertIn("Monitoreo web · cada hora", rendered)

    def test_radar_page_uses_published_records_not_discovery_leads(self):
        data = {
            "generated_at_local": "01/12/2026 22:07 ART",
            "coverage": {
                "with_business_story": ["Garín"],
                "without_eligible_story": [loc["name"] for loc in radar.LOCALITIES if loc["name"] != "Garín"],
                "window_days": 45,
            },
            "published_business_records": [{
                "locality": "Garín", "title": "Empresa de Garín",
                "summary": "Descripción documentada.", "category": "Economía y empresas",
                "article_url": "noticias/garin.html", "source_url": "https://example.com/fuente",
                "source_domain": "example.com", "event_date_local": "25/11/2026",
                "published_local": "01/12/2026 11:00 ART",
                "source_consulted_local": "01/12/2026 10:58 ART", "source_count": 2,
            }],
            "stories": [{"title": "Pista RSS sin ficha publicada"}],
        }
        rendered = radar.render_radar_page(data)
        self.assertNotIn("../noticias/garin.html", rendered)
        self.assertIn("Garín", rendered)
        self.assertIn("Abrir fuente original", rendered) if "Abrir fuente original" in rendered else self.assertNotIn("Empresa de Garín", rendered)
        self.assertIn('<a href="../noticias/">Noticias</a>', rendered)
        self.assertIn('<a href="./">Locales destacados</a>', rendered)
        self.assertIn('<a href="../colaboraciones/">Colaboraciones</a>', rendered)
        self.assertIn('<a href="../publicidad/">Publicidad</a>', rendered)
        self.assertIn("Matheu", rendered)
        self.assertNotIn("Pista RSS sin ficha publicada", rendered)


if __name__ == "__main__":
    unittest.main()

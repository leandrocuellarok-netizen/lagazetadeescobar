import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_editorial_dashboard as dashboard


SAMPLE_ARTICLE = """<!doctype html>
<html lang="es"><body>
<div class="editionline"><span>Edición 1 de diciembre de 2026</span><span>Publicada 11:00 · Hora argentina</span></div>
<article class="story">
<p class="kicker">Garín · Economía e industria</p>
<h1>Una pyme amplía su planta</h1>
<p class="deck">La firma anunció una inversión.</p>
<div class="story-meta"><span>Localidad: Garín</span><span>Categoría: Economía e industria</span><span>1 de diciembre de 2026 · 11:00 ART</span></div>
<p>Fecha del hecho: 25/11/2026.</p>
<section class="sources"><h2>Fuentes consultadas</h2>
<ul><li><a href="https://www.escobar.gob.ar/noticias/empresa/">Municipalidad: “Nueva planta”. Publicación: 4 de noviembre de 2026.</a></li></ul>
<p class="editorial-note">Consulta de fuentes realizada el 1 de diciembre de 2026 a las 10:58, hora argentina.</p>
</section>
</article></body></html>"""


class EditorialDashboardTests(unittest.TestCase):
    def test_parse_article_extracts_locality_dates_and_source(self):
        article = dashboard.parse_article_html(SAMPLE_ARTICLE, "pyme-garin.html")
        self.assertEqual(article["locality"], "Garín")
        self.assertEqual(article["category"], "Economía e industria")
        self.assertEqual(article["title"], "Una pyme amplía su planta")
        self.assertEqual(article["source_count"], 1)
        self.assertEqual(article["source_records"][0]["url"], "https://www.escobar.gob.ar/noticias/empresa/")
        self.assertEqual(article["source_records"][0]["publication_date"], "2026-11-04")
        self.assertEqual(article["event_date"], "2026-11-25")
        self.assertEqual(article["published_label"], "01/12/2026 11:00 ART")
        self.assertEqual(article["source_consulted_at"], "2026-12-01T10:58:00-03:00")
        self.assertEqual(article["record_status"], "consulta_y_alcance_registrados")
        self.assertTrue(article["consultation_recorded"])
        self.assertTrue(article["evidence_note_present"])
        self.assertTrue(article["business_category"])


    def test_missing_consultation_time_is_flagged_without_inference(self):
        html = SAMPLE_ARTICLE.replace(
            "Consulta de fuentes realizada el 1 de diciembre de 2026 a las 10:58, hora argentina.",
            "Fuentes enlazadas para consulta editorial.",
        )
        article = dashboard.parse_article_html(html, "sin-consulta.html")
        self.assertIsNone(article["source_consulted_at"])
        self.assertFalse(article["consultation_recorded"])
        self.assertEqual(article["record_status"], "consulta_pendiente")

    def test_parse_article_keeps_district_scope_and_local_detail_separate(self):
        html = SAMPLE_ARTICLE.replace(
            "Garín · Economía e industria",
            "Partido de Escobar · sede legislativa en Belén de Escobar · Política e instituciones",
        )
        article = dashboard.parse_article_html(html, "presupuesto-escobar.html")
        self.assertEqual(article["locality"], "Partido de Escobar")
        self.assertEqual(article["location_detail"], "sede legislativa en Belén de Escobar")
        self.assertEqual(article["category"], "Política e instituciones")
        self.assertFalse(article["business_category"])

    def test_dashboard_does_not_assign_district_news_to_localities(self):
        garin = dashboard.parse_article_html(SAMPLE_ARTICLE, "pyme-garin.html")
        matheu = {
            "path": "actividad-matheu.html",
            "title": "Actividad comunitaria",
            "deck": "Una actividad local.",
            "locality": "Matheu",
            "category": "Comunidad",
            "published_at": "2026-12-01T12:00:00-03:00",
            "published_label": "01/12/2026 12:00 ART",
            "event_date": None,
            "source_urls": ["https://example.org/comunidad"],
            "source_count": 1,
            "consultation_recorded": True,
            "evidence_note_present": True,
            "business_category": False,
        }
        district = {
            **garin,
            "path": "programa-distrital.html",
            "locality": "Partido de Escobar",
            "category": "Empresas y sostenibilidad",
            "business_category": True,
        }
        result = dashboard.build_dashboard([garin, matheu, district])
        self.assertEqual(result["published_count"], 3)
        self.assertEqual(result["source_documented_count"], 3)
        self.assertEqual(result["business_coverage_count"], 1)
        self.assertIn("Matheu", result["business_gaps"])
        self.assertIn("24 de Febrero", result["business_gaps"])
        self.assertEqual(result["district_business_article_count"], 1)
        garin_row = next(x for x in result["by_locality"] if x["name"] == "Garín")
        self.assertEqual(garin_row["business_articles_with_sources"], 1)
        matheu_row = next(x for x in result["by_locality"] if x["name"] == "Matheu")
        self.assertEqual(matheu_row["business_articles_with_sources"], 0)


    def test_dashboard_builds_oldest_first_actionable_verification_queue(self):
        older = dashboard.parse_article_html(SAMPLE_ARTICLE, "older.html")
        older["published_at"] = "2026-11-20T11:00:00-03:00"
        older["published_label"] = "20/11/2026 11:00 ART"
        older["source_consulted_at"] = None
        older["consultation_recorded"] = False
        older["record_status"] = "consulta_pendiente"

        newer = dashboard.parse_article_html(SAMPLE_ARTICLE, "newer.html")
        newer["published_at"] = "2026-11-30T11:00:00-03:00"
        newer["published_label"] = "30/11/2026 11:00 ART"
        newer["source_consulted_at"] = None
        newer["consultation_recorded"] = False
        newer["record_status"] = "consulta_pendiente"

        completed = dashboard.parse_article_html(SAMPLE_ARTICLE, "completed.html")
        result = dashboard.build_dashboard([newer, completed, older])

        self.assertEqual(result["verification_queue_count"], 2)
        self.assertEqual(result["verification_queue_omitted_count"], 0)
        self.assertEqual(
            [item["path"] for item in result["verification_queue"]],
            ["older.html", "newer.html"],
        )
        self.assertEqual(
            result["verification_queue"][0]["next_action"],
            "Abrir las fuentes originales y registrar fecha y hora de consulta.",
        )

    def test_archive_group_map_rejects_locality_mismatch(self):
        archive = """<main>
        <section class="archive-group"><h2>Partido de Escobar</h2>
        <article class="archive-item"><h3><a href="presupuesto.html">Presupuesto</a></h3></article>
        </section>
        </main>"""
        article = {"path": "presupuesto.html", "locality": "Partido de Escobar"}
        mapping = dashboard.validate_archive_group_map(archive, [article])
        self.assertEqual(mapping["presupuesto.html"], "Partido de Escobar")

        wrong_archive = archive.replace(
            "<h2>Partido de Escobar</h2>",
            "<h2>Belén de Escobar</h2>",
        )
        with self.assertRaisesRegex(ValueError, "localidades inconsistentes"):
            dashboard.validate_archive_group_map(wrong_archive, [article])


    def test_regional_correction_is_preserved_but_excluded_from_local_archive_count(self):
        local = dashboard.parse_article_html(SAMPLE_ARTICLE, "pyme-garin.html")
        regional = {
            "path": "msu-bess-matheu-150-mw-edenor-2026.html",
            "locality": "Región",
        }
        self.assertTrue(dashboard.is_in_archive_scope(local))
        self.assertFalse(dashboard.is_in_archive_scope(regional))

    def test_business_categories_are_explicit(self):
        self.assertTrue(dashboard.is_business_category("Economía popular y comercio"))
        self.assertTrue(dashboard.is_business_category("Industria y empleo"))
        self.assertFalse(dashboard.is_business_category("Cultura y comunidad"))
        self.assertFalse(dashboard.is_business_category("Seguridad y justicia"))


    def test_regional_msu_project_named_after_matheu_is_not_counted_as_local_coverage(self):
        article_path = Path(__file__).resolve().parents[1] / "noticias" / "msu-bess-matheu-150-mw-edenor-2026.html"
        article = dashboard.parse_article_html(article_path.read_text(encoding="utf-8"), article_path.name)

        self.assertEqual(article["locality"], "Región")
        self.assertEqual(article["location_detail"], "Villa Rosa, Pilar")
        self.assertEqual(article["category"], "Rectificación territorial")
        self.assertFalse(article["business_category"])

        result = dashboard.build_dashboard([article])
        self.assertEqual(result["business_coverage_count"], 0)
        self.assertIn("Matheu", result["business_gaps"])
        self.assertIn("24 de Febrero", result["business_gaps"])
        self.assertNotIn("Región", [item["name"] for item in result["by_locality"]])



if __name__ == "__main__":
    unittest.main()

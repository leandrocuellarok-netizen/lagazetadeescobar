import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "territorio" / "cobertura-empresarial.html"
HOME = ROOT / "index.html"


class BusinessCoverageReportTests(unittest.TestCase):
    def test_all_seven_official_localities_have_distinct_records(self):
        html = PAGE.read_text(encoding="utf-8")
        ids = re.findall(r'<article class="locality-card(?: gap)?" id="([^"]+)"', html)
        self.assertEqual(ids, ["belen", "garin", "maschwitz", "savio", "matheu", "loma-verde", "24-febrero"])
        for locality in ["Belén de Escobar", "Garín", "Ingeniero Maschwitz", "Maquinista Savio", "Matheu", "Loma Verde", "24 de Febrero"]:
            with self.subTest(locality=locality):
                self.assertIn(locality, html)

    def test_documented_coverage_and_two_gaps_are_explicit(self):
        html = PAGE.read_text(encoding="utf-8")
        self.assertIn("<strong>5/7</strong>", html)
        self.assertEqual(html.count("Brecha · Sin novedad empresarial publicable"), 2)
        self.assertIn("no significa que no haya empresas", html)

    def test_published_records_and_source_links_are_present(self):
        html = PAGE.read_text(encoding="utf-8")
        for path in [
            "../noticias/vital-mayorista-belen-150-empleos-2026.html",
            "../noticias/addnice-planta-industrial-garin-2027.html",
            "../noticias/ronda-negocios-277-empresas-maschwitz-2026.html",
            "../noticias/feria-familia-savio-346-puestos-2026.html",
            "../noticias/loma-verde-nuevos-centros-comerciales.html",
        ]:
            with self.subTest(path=path):
                self.assertIn(path, html)
        for url in [
            "https://www.escobar.gob.ar/conecta/",
            "https://www.escobar.gob.ar/municipio/mercado-popular/",
            "https://www.escobar.gob.ar/municipio/comercios-locales/",
            "https://molinomatheu.com.ar/",
            "https://www.molinomayal.com/",
            "https://donacero.com.ar/quienessomos/",
        ]:
            with self.subTest(url=url):
                self.assertIn(url, html)

    def test_evidence_limits_are_not_misrepresented(self):
        html = PAGE.read_text(encoding="utf-8")
        for phrase in [
            "no 346 aperturas ni empleos nuevos confirmados",
            "Los 45 puntos no equivalen a pesos",
            "no acredita selección ni ejecución",
            "no identifica a los comercializadores",
            "No se publicaron contratos cerrados",
        ]:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, html)

    def test_canonical_uses_current_github_pages_repository_path(self):
        html = PAGE.read_text(encoding="utf-8")
        self.assertIn('href="https://leandrocuellarok-netizen.github.io/lagazetadeescobar/territorio/cobertura-empresarial.html"', html)
        self.assertNotIn("/eldiarioescobarense/", html)

    def test_homepage_keeps_coverage_report_out_of_primary_content(self):
        home = HOME.read_text(encoding="utf-8")
        self.assertNotIn('href="territorio/cobertura-empresarial.html"', home)
        self.assertNotIn("Cobertura por localidad", home)


if __name__ == "__main__":
    unittest.main()

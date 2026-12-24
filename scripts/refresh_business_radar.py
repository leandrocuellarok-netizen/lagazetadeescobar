#!/usr/bin/env python3
"""Actualiza el radar empresarial de La Gaceta desde publicaciones públicas de la web.

No usa ChatGPT, modelos generativos ni claves API. Descubre candidatos mediante Google
News RSS, abre la página original, comprueba metadatos y localidad, y publica fichas
breves atribuidas que enlazan a la fuente. No copia el cuerpo de los artículos.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

import build_editorial_dashboard as editorial_dashboard

ROOT = Path(__file__).resolve().parents[1]
NEWS_DIR = ROOT / "noticias"
DATA_FILE = ROOT / "DATA" / "ESCOBAR" / "radar-empresarial.json"
RUNS_FILE = ROOT / "DATA" / "ESCOBAR" / "radar-empresarial-runs.json"
HOME_FILE = ROOT / "index.html"
RADAR_FILE = ROOT / "radar-empresarial" / "index.html"
LOCAL_TZ = ZoneInfo("America/Argentina/Buenos_Aires")
USER_AGENT = "LaGacetaEscobar-WebRadar/1.0 (+https://github.com/leandrocuellarok-netizen/lagazetadeescobar)"
MAX_AGE_DAYS = 45
MAX_FEED_ITEMS = 8
MAX_STORIES = 140
START_MARKER = "<!-- AUTO_BUSINESS_RADAR_START -->"
END_MARKER = "<!-- AUTO_BUSINESS_RADAR_END -->"
REJECTION_COUNTS = {}

LOCALITIES = [
    {"slug": "belen-de-escobar", "name": "Belén de Escobar", "aliases": ["belen de escobar", "belen escobar"], "query": '"Belén de Escobar" (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
    {"slug": "garin", "name": "Garín", "aliases": ["garin", "garin escobar"], "query": 'Garín Escobar (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
    {"slug": "ingeniero-maschwitz", "name": "Ingeniero Maschwitz", "aliases": ["ingeniero maschwitz", "maschwitz escobar"], "query": '"Ingeniero Maschwitz" (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
    {"slug": "maquinista-savio", "name": "Maquinista Savio", "aliases": ["maquinista savio", "maquinista francisco savio"], "query": '"Maquinista Savio" Escobar (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
    {"slug": "matheu", "name": "Matheu", "aliases": ["matheu escobar", "matheu, escobar"], "query": 'Matheu Escobar (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
    {"slug": "loma-verde", "name": "Loma Verde", "aliases": ["loma verde", "loma verde escobar"], "query": '"Loma Verde" Escobar (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
    {"slug": "24-de-febrero", "name": "24 de Febrero", "aliases": ["barrio 24 de febrero", "24 de febrero escobar"], "query": '"24 de Febrero" Escobar (pyme OR pymes OR comercio OR empresa OR industria OR emprendimiento OR negocio)'},
]
BUSINESS_TERMS = (
    "pyme", "pymes", "microempresa", "microempresas", "comercio", "comercios",
    "comerciante", "comercio local", "emprendimientos locales", "emprendedores locales",
    "emprendedores", "productores locales", "negocio local", "negocios locales",
    "local comercial", "locales comerciales", "nuevo local",
    "apertura de local", "centro comercial", "paseo comercial", "shopping", "supermercado",
    "franquicia", "restaurante", "gastronomia", "empresa familiar", "fabrica",
    "planta industrial", "parque industrial", "industria local", "ronda de negocios",
    "feria de emprendedores", "feria comercial", "feria de la familia",
    "puestos comerciales", "mercado popular", "proveedor local", "productor local",
    "inversion privada"
)
BLOCKED_HOSTS = (
    "news.google.", "google.com", "facebook.com", "instagram.com", "x.com",
    "twitter.com", "tiktok.com", "youtube.com", "linkedin.com", "t.me",
    "whatsapp.com", "wikipedia.org", "bing.com"
)


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", value.lower()).strip()


def plain_text(value: str) -> str:
    class TextOnly(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts = []
        def handle_data(self, data):
            self.parts.append(data)
    parser = TextOnly()
    try:
        parser.feed(value or "")
        text = " ".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


class PageMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.canonical = ""
        self.title_parts = []
        self.body_parts = []
        self.links = []
        self.in_title = False
        self.in_body = False
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key and attrs.get("content"):
                self.meta[key] = attrs["content"].strip()
        elif tag == "link" and "canonical" in (attrs.get("rel") or "").lower():
            self.canonical = attrs.get("href", "").strip()
        elif tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        elif tag == "title":
            self.in_title = True
        elif tag == "body":
            self.in_body = True
        elif tag in ("script", "style", "noscript"):
            self.skip_depth += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "body":
            self.in_body = False
        elif tag in ("script", "style", "noscript") and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if self.in_body and not self.skip_depth:
            self.body_parts.append(data)


def parse_feed(xml_text: str):
    root = ET.fromstring(xml_text)
    items = []
    for item in root.findall(".//item")[:MAX_FEED_ITEMS]:
        source = item.find("source")
        items.append({
            "title": plain_text(item.findtext("title", "")),
            "url": (item.findtext("link", "") or "").strip(),
            "published": (item.findtext("pubDate", "") or "").strip(),
            "description": plain_text(item.findtext("description", "")),
            "source_name": plain_text(source.text or "") if source is not None else "",
            "source_url": source.get("url", "") if source is not None else "",
        })
    return items


def valid_http_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url or "")
    return parsed.scheme in ("http", "https") and bool(parsed.hostname) and "." in (parsed.hostname or "")


def valid_article_url(url: str) -> bool:
    if not valid_http_url(url):
        return False
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return not any(host == blocked or host.endswith("." + blocked) or blocked in host for blocked in BLOCKED_HOSTS)


def valid_feed_item_url(url: str) -> bool:
    if not valid_http_url(url):
        return False
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host == "news.google.com" or host == "www.bing.com" or host.endswith(".bing.com") or valid_article_url(url)


def fetch_text(url: str, limit: int = 1_500_000):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/xml"})
    with urllib.request.urlopen(request, timeout=22) as response:
        final_url = response.geturl()
        content_type = response.headers.get("Content-Type", "").lower()
        raw = response.read(limit)
        charset = response.headers.get_content_charset() or "utf-8"
    if "html" not in content_type and "xml" not in content_type and content_type:
        raise ValueError("El recurso no devolvió HTML/XML")
    return final_url, raw.decode(charset, errors="replace")


def parse_published(value: str):
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def locality_match(locality, text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(alias) in normalized for alias in locality["aliases"])


def locality_in_metadata(locality, title: str, description: str) -> bool:
    """Only assign a locality when it appears in the headline or deck, not merely in article body text."""
    return locality_match(locality, " ".join((title or "", description or "")))


def business_match(text: str) -> bool:
    normalized = normalize(text)
    return any(normalize(term) in normalized for term in BUSINESS_TERMS)


def reject_story(reason):
    REJECTION_COUNTS[reason] = REJECTION_COUNTS.get(reason, 0) + 1
    return None


def make_story(locality, item, now):
    published = parse_published(item.get("published", ""))
    if not published:
        return reject_story("fecha_ausente_o_invalida")
    if (now - published).days > MAX_AGE_DAYS or published > now + dt.timedelta(days=1):
        return reject_story("fuera_de_ventana_temporal")

    rss_url = item.get("url", "")
    if not valid_feed_item_url(rss_url):
        return reject_story("url_de_feed_invalida")

    final_url, page = fetch_text(rss_url)
    if not valid_article_url(final_url):
        wrapper = PageMetadata()
        wrapper.feed(page)
        possible_urls = []
        for key in ("url", "u", "r"):
            for value in urllib.parse.parse_qs(urllib.parse.urlparse(rss_url).query).get(key, []):
                possible_urls.append(value)
        possible_urls.extend(urllib.parse.urljoin(final_url, href) for href in wrapper.links)
        resolved = False
        for candidate_url in possible_urls:
            if not valid_article_url(candidate_url):
                continue
            try:
                candidate_final, candidate_page = fetch_text(candidate_url)
            except Exception:
                continue
            if valid_article_url(candidate_final):
                final_url, page, resolved = candidate_final, candidate_page, True
                break
        if not resolved:
            return reject_story("enlace_editorial_no_resuelto")

    parser = PageMetadata()
    parser.feed(page)
    canonical = urllib.parse.urljoin(final_url, parser.canonical) if parser.canonical else final_url
    if not valid_article_url(canonical):
        canonical = final_url
    title = (parser.meta.get("og:title") or parser.meta.get("twitter:title") or " ".join(parser.title_parts) or item.get("title") or "").strip()
    description = (parser.meta.get("og:description") or parser.meta.get("description") or parser.meta.get("twitter:description") or item.get("description") or "").strip()
    if not title or not description:
        return reject_story("metadatos_editoriales_insuficientes")
    if not locality_in_metadata(locality, title, description):
        return reject_story("mencion_territorial_no_confirmada")
    business_evidence = " ".join((title, description))
    if not business_match(business_evidence):
        return reject_story("contenido_no_empresarial_en_titular_o_bajada")

    host = urllib.parse.urlparse(canonical).hostname or ""
    source_name = item.get("source_name") or host.removeprefix("www.")
    story_id = hashlib.sha256((locality["slug"] + "|" + canonical).encode("utf-8")).hexdigest()[:20]
    local_published = published.astimezone(LOCAL_TZ)
    return {
        "id": story_id,
        "locality": locality["name"],
        "locality_slug": locality["slug"],
        "title": plain_text(title)[:220],
        "summary": plain_text(description)[:320],
        "source_name": plain_text(source_name)[:100],
        "source_url": canonical,
        "source_domain": host,
        "published_at": published.isoformat(),
        "published_local": local_published.strftime("%d/%m/%Y %H:%M"),
        "discovered_at": now.isoformat(),
        "status": "fuente_publica_accesible",
        "method": item.get("discovery_source", "RSS público") + " + comprobación de página original, metadatos y mención territorial",
    }


def discovery_feeds(locality):
    query = locality["query"]
    bing = "https://www.bing.com/news/search?q=" + urllib.parse.quote(query) + "&format=RSS&setlang=es-AR&cc=AR"
    google_query = query + " when:45d"
    google = "https://news.google.com/rss/search?q=" + urllib.parse.quote(google_query) + "&hl=es-419&gl=AR&ceid=AR:es-419"
    return [("Bing News RSS", bing), ("Google News RSS", google)]

def dedupe_stories(stories):
    """Conserva una sola nota por localidad y fecha para evitar republicar el mismo tema."""
    ordered = sorted(stories, key=lambda s: s.get("published_at", ""), reverse=True)
    kept = []
    seen = set()
    for story in ordered:
        day = (story.get("published_at", "") or "")[:10]
        key = (story.get("locality_slug", ""), day)
        if not day or key in seen:
            continue
        seen.add(key)
        kept.append(story)
    return kept


def latest_by_locality(stories):
    result = {}
    for locality in LOCALITIES:
        matches = [s for s in stories if s.get("locality_slug") == locality["slug"]]
        matches.sort(key=lambda s: s.get("published_at", ""), reverse=True)
        result[locality["slug"]] = matches[0] if matches else None
    return result


def load_published_articles():
    articles = []
    for path in sorted(NEWS_DIR.glob("*.html")):
        if path.name == "index.html":
            continue
        try:
            articles.append(editorial_dashboard.parse_article_html(path.read_text(encoding="utf-8"), path.name))
        except (OSError, ValueError):
            continue
    return articles


def build_published_business_coverage(articles, now):
    """Count recent locality-specific business articles with event dates and documented source checks."""
    cutoff = now - dt.timedelta(days=MAX_AGE_DAYS)
    local_today = now.astimezone(LOCAL_TZ).date()
    event_cutoff = local_today - dt.timedelta(days=MAX_AGE_DAYS)
    locality_by_name = {locality["name"]: locality for locality in LOCALITIES}
    latest = {}

    for article in articles:
        locality_name = article.get("locality")
        locality = locality_by_name.get(locality_name)
        if not locality or not article.get("business_category"):
            continue
        if not article.get("event_date") or not article.get("source_urls"):
            continue
        if not article.get("source_consulted_at") or not article.get("evidence_note_present"):
            continue
        try:
            published = dt.datetime.fromisoformat(article["published_at"])
            event_date = dt.date.fromisoformat(article["event_date"])
            checked = dt.datetime.fromisoformat(article["source_consulted_at"])
        except (TypeError, ValueError, KeyError):
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=dt.timezone.utc)
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=LOCAL_TZ)
        if published < cutoff or published > now + dt.timedelta(days=1):
            continue
        if event_date < event_cutoff or event_date > local_today + dt.timedelta(days=1):
            continue

        source_urls = article.get("source_urls", [])
        if not source_urls:
            continue
        # Keep the editorially ordered source list from the article page. The
        # normalized source_urls array is sorted for stable data output and
        # must not decide which source is labelled "original" on the homepage.
        source_records = article.get("source_records", [])
        source_url = next(
            (
                source.get("url")
                for source in source_records
                if isinstance(source, dict) and source.get("url") in source_urls
            ),
            source_urls[0],
        )
        source_domain = urllib.parse.urlparse(source_url).hostname or ""
        record = {
            "locality": locality_name,
            "locality_slug": locality["slug"],
            "title": article.get("title", ""),
            "summary": article.get("deck", ""),
            "category": article.get("category", ""),
            "article_path": article.get("path", ""),
            "article_url": "noticias/" + article.get("path", ""),
            "event_date": event_date.isoformat(),
            "event_date_local": event_date.strftime("%d/%m/%Y"),
            "published_at": published.isoformat(),
            "published_local": article.get("published_label") or published.astimezone(LOCAL_TZ).strftime("%d/%m/%Y %H:%M ART"),
            "source_urls": source_urls,
            "source_url": source_url,
            "source_domain": source_domain,
            "source_count": len(source_urls),
            "source_consulted_at": checked.isoformat(),
            "source_consulted_local": checked.astimezone(LOCAL_TZ).strftime("%d/%m/%Y %H:%M ART"),
        }
        current = latest.get(locality_name)
        candidate_key = (record["event_date"], record["published_at"])
        current_key = (current["event_date"], current["published_at"]) if current else None
        if current is None or candidate_key > current_key:
            latest[locality_name] = record

    records = [latest[loc["name"]] for loc in LOCALITIES if loc["name"] in latest]
    covered = [loc["name"] for loc in LOCALITIES if loc["name"] in latest]
    gaps = [loc["name"] for loc in LOCALITIES if loc["name"] not in latest]
    return {"with_business_story": covered, "without_eligible_story": gaps, "records": records, "window_days": MAX_AGE_DAYS}


def esc(value) -> str:
    return html.escape(str(value or ""), quote=True)




def gap_context(locality_name: str) -> str:
    """Explain investigated locality gaps without treating directories or recurring services as news."""
    contexts = {
        "Matheu": "Se identificaron Molino Matheu, Molino Mayal y Don Acero con actividad y domicilio o producción vinculados a Matheu, pero sus páginas institucionales no acreditan una novedad empresarial reciente fechada. CONECTA lista una propuesta Centro Huertas para herramientas y maquinaria de producción hortícola; no hay resultado ni ejecución acreditada. El Finde Gastronómico ya está cubierto en una nota distrital y no se duplica.",
        "24 de Febrero": "El Mercado Popular funciona los martes de 9 a 14 en Pablo Marín e Islas Malvinas, pero no identifica pymes participantes. CONECTA lista una propuesta de mejora de la zona comercial; la página dice que la votación sigue abierta, mientras que el aviso municipal del 16/09 había fijado el cierre para el 25/09. No hay nuevo plazo ni resultados, por lo que no se cuenta como noticia empresarial ni obra ejecutada."
    }
    return contexts.get(locality_name, "No hay una ficha empresarial local reciente con fecha del hecho, fuente original y hora de consulta registradas. No se asignan noticias de alcance distrital.")

def render_home_section(data) -> str:
    coverage = data.get("coverage", {})
    records = {record.get("locality"): record for record in data.get("published_business_records", [])}
    covered = coverage.get("with_business_story", [])
    gaps = coverage.get("without_eligible_story", [])
    window_days = coverage.get("window_days", MAX_AGE_DAYS)
    summary = (
        "Cobertura empresarial documentada: " + str(len(covered)) + "/7 localidades en los últimos "
        + str(window_days) + " días. Brechas: " + (", ".join(gaps) if gaps else "ninguna") + "."
    )
    cards = []
    for locality in LOCALITIES:
        record = records.get(locality["name"])
        if record:
            cards.append(
                '<article class="article"><div class="label">' + esc(locality["name"]) + ' · ' + esc(record.get("category") or "Empresas y pymes") + '</div>'
                '<h3><a href="' + esc(record.get("article_url")) + '">' + esc(record.get("title")) + '</a></h3>'
                '<p>' + esc(record.get("summary")) + '</p>'
                '<p class="leadmeta">Hecho: ' + esc(record.get("event_date_local")) + ' · Publicada: ' + esc(record.get("published_local")) + ' · Fuentes: ' + esc(record.get("source_count")) + ' · Consulta: ' + esc(record.get("source_consulted_local")) + '</p>'
                '<p><a href="' + esc(record.get("source_url")) + '" target="_blank" rel="noopener noreferrer">Fuente original: ' + esc(record.get("source_domain")) + '</a></p></article>'
            )
        else:
            cards.append(
                '<article class="article"><div class="label">' + esc(locality["name"]) + ' · Empresas y pymes</div>'
                '<h3>Brecha de cobertura empresarial</h3>'
                '<p>' + esc(gap_context(locality["name"])) + '</p></article>'
            )
        if locality["name"] == "Garín":
            cards.append(
                '<article class="article featured-local"><div class="label">Garín · Local destacado</div>'
                '<h3>Aroma Pizza: pizzas y empanadas en Garín</h3>'
                '<p>Una propuesta gastronómica local para disfrutar pizzas y empanadas, con distintas promociones para aprovechar. Consultá las promociones vigentes y realizá tu pedido por WhatsApp.</p>'
                '<p><strong>Dirección:</strong> Av. Fructuoso Díaz 630, Garín · <strong>Pedidos:</strong> <a href="https://wa.me/541134344019" target="_blank" rel="noopener noreferrer">11 3434-4019</a></p></article>'
            )
    checked = data.get("generated_at_local", "En actualización")
    return (
        START_MARKER + '\n'
        '<section class="section" id="radar-empresarial"><div class="section-title"><h2>Radar empresarial por localidad</h2>'
        '<span>Monitoreo web · cada hora</span></div>'
        '<p>' + esc(summary) + '</p>'
        '<p>El contador considera fichas individuales publicadas con localidad explícita, categoría empresarial, fecha del hecho, fuentes enlazadas, hora de consulta y nota de alcance. Las detecciones RSS no suman cobertura editorial.</p>'
        '<div class="newsgrid" aria-label="Cobertura empresarial por localidad">' + ''.join(cards) + '</div>'
        '<p class="archive-link"><a href="radar-empresarial/">Ver radar empresarial completo</a> · Última consulta: ' + esc(checked) + ' · <a href="DATA/ESCOBAR/radar-empresarial.json">Datos y trazabilidad</a> · <a href="DATA/ESCOBAR/investigacion-brechas-empresariales-2026-12-02.json">Investigación de brechas</a></p>'
        '</section>\n' + END_MARKER
    )


def render_radar_page(data) -> str:
    coverage = data.get("coverage", {})
    records = {record.get("locality"): record for record in data.get("published_business_records", [])}
    sections = []
    for locality in LOCALITIES:
        record = records.get(locality["name"])
        if record:
            content = (
                '<article class="archive-item"><div class="tag">' + esc(record.get("category")) + '<br>Hecho: ' + esc(record.get("event_date_local")) + '<br>Publicada: ' + esc(record.get("published_local")) + '<br>Consulta: ' + esc(record.get("source_consulted_local")) + '</div><div>'
                '<h3><a href="../' + esc(record.get("article_url")) + '">' + esc(record.get("title")) + '</a></h3>'
                '<p>' + esc(record.get("summary")) + '</p>'
                '<p>Fuentes consultadas: ' + esc(record.get("source_count")) + ' · <a href="' + esc(record.get("source_url")) + '" target="_blank" rel="noopener noreferrer">Abrir fuente original (' + esc(record.get("source_domain")) + ')</a></p>'
                '</div></article>'
            )
        else:
            content = '<p class="editorial-note">' + esc(gap_context(locality["name"])) + '</p>'
        if locality["name"] == "Garín":
            content += (
                '<article class="archive-item featured-local"><div class="tag">Comercio destacado<br>Gastronomía</div><div>'
                '<h3>Aroma Pizza: pizzas y empanadas en Garín</h3>'
                '<p>Una propuesta gastronómica local para disfrutar pizzas y empanadas, con distintas promociones para aprovechar. Consultá las promociones vigentes y realizá tu pedido por WhatsApp.</p>'
                '<p><strong>Dirección:</strong> Av. Fructuoso Díaz 630, Garín · <strong>Pedidos:</strong> <a href="https://wa.me/541134344019" target="_blank" rel="noopener noreferrer">11 3434-4019</a></p>'
                '</div></article>'
            )
        sections.append('<section class="archive-group"><h2>' + esc(locality["name"]) + '</h2>' + content + '</section>')

    covered = coverage.get("with_business_story", [])
    gaps = coverage.get("without_eligible_story", [])
    window_days = coverage.get("window_days", MAX_AGE_DAYS)
    checked = esc(data.get("generated_at_local", "En actualización"))
    intro = (
        "Cobertura empresarial documentada: " + str(len(covered)) + "/7 localidades en los últimos "
        + str(window_days) + " días. Brechas: " + (", ".join(gaps) if gaps else "ninguna") + ". "
        "La página reúne fichas individuales publicadas por La Gaceta con localidad explícita, fecha del hecho, fuentes enlazadas y hora de consulta. "
        "Las detecciones RSS son pistas de investigación y no se contabilizan como cobertura."
    )
    return (
        '<!doctype html>\n<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<title>Radar empresarial por localidad | La Gaceta de Escobar</title>\n'
        '<meta name="description" content="Cobertura empresarial publicada por La Gaceta, con fuentes y control de consulta para las siete localidades de Escobar.">\n'
        '<link rel="stylesheet" href="../noticias/estilos.css"></head>\n'
        '<body><header class="wrap"><div class="masthead"><div class="edition">Cobertura empresarial publicada · Fuentes y fechas registradas</div>\n'
        '<a class="brand" href="../index.html">La Gaceta de Escobar</a><p class="motto">Noticias · Negocios · Comunidad</p><div class="rule"></div></div>\n'
        '<nav class="site-nav"><a href="../noticias/">Archivo</a><a href="./">Locales destacados</a></nav>\n'
        '<div class="editionline"><span>Radar empresarial</span><span>Consulta: ' + checked + '</span><span>Partido de Escobar</span></div></header>\n'
        '<main class="wrap archive"><p class="kicker">Empresas, pymes y comercios</p><h1>La actividad productiva, localidad por localidad</h1>\n'
        '<p class="archive-intro">' + esc(intro) + '</p>\n'
        + ''.join(sections) +
        '<p class="editorial-note">La cobertura se calcula desde páginas individuales publicadas en noticias/. Cada ficha contabilizada debe incluir fecha del hecho, categoría empresarial, localidad explícita, fuente enlazada, hora de consulta y nota de alcance. Una fuente consultada acredita trazabilidad, no verificación independiente. Las notas distritales no se asignan a una localidad.</p>\n'
        '<div class="backline"><a href="../index.html">← Volver a la portada</a><a href="../DATA/ESCOBAR/radar-empresarial.json">Consultar datos y trazabilidad</a> · <a href="../DATA/ESCOBAR/investigacion-brechas-empresariales-2026-12-02.json">Investigación de brechas</a></div></main>\n'
        '<footer class="footer"><div class="wrap"><a class="brand" href="../index.html">La Gaceta de Escobar</a><p>Información empresarial local con atribución y límites de evidencia.</p><p><a href="../publicidad/">Publicidad</a></p></div></footer></body></html>'
    )


def load_json(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run():
    now = dt.datetime.now(dt.timezone.utc)
    now_local = now.astimezone(LOCAL_TZ)
    data = load_json(DATA_FILE, {"schema_version": 1, "stories": []})
    stories = [
        story for story in data.get("stories", [])
        if business_match(" ".join((story.get("title", ""), story.get("summary", ""))))
        and any(
            locality["slug"] == story.get("locality_slug")
            and locality_in_metadata(locality, story.get("title", ""), story.get("summary", ""))
            for locality in LOCALITIES
        )
    ]
    known = {s.get("id") for s in stories}
    new_by_locality = {}
    errors = []
    successful_feeds = 0
    checked_items = 0

    feeds_used = []
    for locality in LOCALITIES:
        candidates = []
        for provider, rss_url in discovery_feeds(locality):
            try:
                _, feed_xml = fetch_text(rss_url, limit=800000)
                items = parse_feed(feed_xml)
                successful_feeds += 1
                feeds_used.append(provider)
            except Exception as exc:
                errors.append({"locality": locality["name"], "stage": provider, "error": str(exc)[:240]})
                continue
            for item in items:
                checked_items += 1
                item["discovery_source"] = provider
                try:
                    story = make_story(locality, item, now)
                    if story:
                        candidates.append(story)
                except (urllib.error.URLError, TimeoutError, ValueError, UnicodeError) as exc:
                    errors.append({"locality": locality["name"], "stage": "article", "error": str(exc)[:200]})
                except Exception as exc:
                    errors.append({"locality": locality["name"], "stage": "article", "error": str(exc)[:200]})
            if candidates:
                break
        candidates.sort(key=lambda s: s["published_at"], reverse=True)
        for candidate in candidates:
            if candidate["id"] not in known:
                stories.append(candidate)
                known.add(candidate["id"])
                new_by_locality[locality["slug"]] = candidate["id"]
                break
    if successful_feeds == 0:
        raise RuntimeError("Fallaron las siete consultas RSS; no se modificó la edición publicada.")

    stories.sort(key=lambda s: s.get("published_at", ""), reverse=True)
    stories = dedupe_stories(stories)[:MAX_STORIES]
    published_coverage = build_published_business_coverage(load_published_articles(), now)
    discovery_latest = latest_by_locality(stories)
    discovered = [loc["name"] for loc in LOCALITIES if discovery_latest[loc["slug"]]]
    discovery_gaps = [loc["name"] for loc in LOCALITIES if not discovery_latest[loc["slug"]]]
    data = {
        "schema_version": 2,
        "generated_at": now.isoformat(),
        "generated_at_local": now_local.strftime("%d/%m/%Y %H:%M ART"),
        "source_method": "Bing News RSS + Google News RSS para descubrimiento; cobertura pública derivada de fichas individuales con fecha del hecho, fuente original, consulta y nota de alcance",
        "uses_chatgpt": False,
        "localities": [loc["name"] for loc in LOCALITIES],
        "coverage": {
            "with_business_story": published_coverage["with_business_story"],
            "without_eligible_story": published_coverage["without_eligible_story"],
            "window_days": published_coverage["window_days"],
            "basis": "fichas_individuales_publicadas_con_fecha_hecho_fuentes_consultadas_y_nota_de_alcance",
        },
        "discovery_coverage": {
            "with_external_lead": discovered,
            "without_external_lead": discovery_gaps,
        },
        "published_business_records": published_coverage["records"],
        "stories": stories,
    }
    write_json(DATA_FILE, data)

    home = HOME_FILE.read_text(encoding="utf-8")
    block = render_home_section(data)
    if START_MARKER in home and END_MARKER in home:
        before, rest = home.split(START_MARKER, 1)
        _, after = rest.split(END_MARKER, 1)
        HOME_FILE.write_text(before + block + after, encoding="utf-8")
    else:
        print("La portada no contiene el bloque opcional del radar; se conserva sin cambios y se actualiza la página independiente.")

    RADAR_FILE.parent.mkdir(parents=True, exist_ok=True)
    RADAR_FILE.write_text(render_radar_page(data), encoding="utf-8")

    run_log = load_json(RUNS_FILE, {"schema_version": 1, "runs": []})
    run_log["runs"].append({
        "checked_at": now.isoformat(),
        "checked_at_local": now_local.strftime("%d/%m/%Y %H:%M ART"),
        "feeds_ok": successful_feeds,
        "items_checked": checked_items,
        "new_stories": len(new_by_locality),
        "new_localities": list(new_by_locality.keys()),
        "covered_localities": published_coverage["with_business_story"],
        "coverage_gaps": published_coverage["without_eligible_story"],
        "published_business_records": len(published_coverage["records"]),
        "discovery_localities": discovered,
        "discovery_coverage_gaps": discovery_gaps,
        "feeds_used": sorted(set(feeds_used)),
        "rejection_counts": dict(REJECTION_COUNTS),
        "errors": errors[:80],
    })
    run_log["runs"] = run_log["runs"][-200:]
    write_json(RUNS_FILE, run_log)
    print(json.dumps({
        "checked_at_local": data["generated_at_local"],
        "feeds_ok": successful_feeds,
        "items_checked": checked_items,
        "new_stories": len(new_by_locality),
        "covered_localities": published_coverage["with_business_story"],
        "coverage_gaps": published_coverage["without_eligible_story"],
        "published_business_records": len(published_coverage["records"]),
        "discovery_localities": discovered,
        "errors": len(errors),
        "rejection_counts": dict(REJECTION_COUNTS),
    }, ensure_ascii=False))


if __name__ == "__main__":
    run()

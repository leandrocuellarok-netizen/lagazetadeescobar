#!/usr/bin/env python3
"""Recolecta y publica automáticamente titulares y datos públicos recientes de Escobar.
Publica fichas breves atribuidas con fecha y enlace; no verifica independientemente los hechos.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "DATA" / "ESCOBAR"
QUEUE_DIR = ROOT / "bandeja-editorial"
PUBLIC_PAGE = ROOT / "actualidad-automatica" / "index.html"
TZ = ZoneInfo("America/Argentina/Buenos_Aires")
USER_AGENT = "LaGacetaEscobar-InformacionPublica/1.0"
MAX_AGE_HOURS = 96
MAX_ITEMS = 60

LOCALITIES = {
    "Belén de Escobar": ("belen de escobar", "belen escobar"),
    "Garín": ("garin", "garin escobar"),
    "Ingeniero Maschwitz": ("ingeniero maschwitz", "maschwitz"),
    "Maquinista Savio": ("maquinista savio", "maquinista francisco savio"),
    "Matheu": ("matheu",),
    "Loma Verde": ("loma verde",),
    "24 de Febrero": ("24 de febrero",),
}

QUERIES = [
    'Escobar Buenos Aires municipio noticias',
    'site:escobar.gob.ar/noticias Escobar',
    'site:hcdescobar.gob.ar Escobar',
    '"Belén de Escobar" OR Garín OR "Ingeniero Maschwitz"',
    '"Maquinista Savio" OR Matheu OR "Loma Verde" OR "24 de Febrero" Escobar',
    'Escobar Buenos Aires obras salud educación seguridad cultura ambiente',
]


def clean(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def parse_date(value: str):
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml, text/xml, text/html",
    })
    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read(1_500_000).decode(
            response.headers.get_content_charset() or "utf-8", errors="replace"
        )


def resolve_article_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.hostname not in ("news.google.com", "www.google.com"):
        return url
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            final = response.geturl()
        host = urllib.parse.urlparse(final).hostname or ""
        return final if host not in ("news.google.com", "www.google.com") else ""
    except Exception:
        return ""


def classify_locality(text: str) -> str:
    normalized = clean(text).lower()
    for name, aliases in LOCALITIES.items():
        if any(alias in normalized for alias in aliases):
            return name
    return "Partido de Escobar"


def collect(now: dt.datetime):
    seen = set()
    stories = []
    failures = []
    for query in QUERIES:
        params = urllib.parse.urlencode({
            "q": query + " when:4d",
            "hl": "es-419", "gl": "AR", "ceid": "AR:es-419",
        })
        feed_url = "https://news.google.com/rss/search?" + params
        try:
            root = ET.fromstring(fetch(feed_url))
        except Exception as exc:
            failures.append({"query": query, "error": type(exc).__name__})
            continue
        for item in root.findall(".//item"):
            title = clean(item.findtext("title", ""))
            description = clean(item.findtext("description", ""))
            published = parse_date(item.findtext("pubDate", ""))
            raw_url = (item.findtext("link", "") or "").strip()
            source_node = item.find("source")
            source = clean(source_node.text or "") if source_node is not None else ""
            source_url = source_node.get("url", "") if source_node is not None else ""
            if not title or not published or not raw_url:
                continue
            age = now.astimezone(dt.timezone.utc) - published
            if age < dt.timedelta(hours=-3) or age > dt.timedelta(hours=MAX_AGE_HOURS):
                continue
            url = resolve_article_url(raw_url)
            if not url:
                continue
            host = (urllib.parse.urlparse(url).hostname or "").lower()
            if not host or host.endswith("google.com") or host.endswith("google.com.ar"):
                continue
            key = url.split("#", 1)[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            stories.append({
                "title": title,
                "description": description[:420],
                "source": source or host,
                "source_url": source_url,
                "url": url,
                "published_at": published.astimezone(TZ).isoformat(),
                "locality": classify_locality(title + " " + description),
                "review_status": "publicada_automaticamente_sin_verificacion_independiente",
            })
    stories.sort(key=lambda row: row["published_at"], reverse=True)
    return stories[:MAX_ITEMS], failures



def render_public_page(stories, now):
    PUBLIC_PAGE.parent.mkdir(parents=True, exist_ok=True)
    cards = []
    for row in stories:
        title = html.escape(row["title"])
        description = html.escape(row["description"] or "La fuente no publicó una descripción adicional.")
        source = html.escape(row["source"])
        locality = html.escape(row["locality"])
        url = html.escape(row["url"], quote=True)
        published = html.escape(row["published_at"])
        cards.append(
            '<article class="story"><p class="meta">' + locality + ' · ' + published + '</p>'
            + '<h2><a href="' + url + '" target="_blank" rel="noopener noreferrer">' + title + '</a></h2>'
            + '<p>' + description + '</p><p class="source">Fuente: <a href="' + url
            + '" target="_blank" rel="noopener noreferrer">' + source + '</a></p></article>'
        )
    featured = [
        ("dengue-escobar-operativo-verano-2026-2027.html", "Escobar despliega 70 trabajadores y 12 vehículos para reforzar la prevención del dengue", "Salud pública · Operativo de verano"),
        ("escobar-licitaciones-viales-32085-millones-2027.html", "Escobar licita obras viales por más de $32.000 millones", "Infraestructura · Licitaciones 2027"),
        ("escobar-prevencion-riesgo-hidrico-arroyos-2026.html", "Obras hidráulicas y prevención ante lluvias intensas y crecidas", "Ambiente · Riesgo hídrico"),
        ("escobar-cooperadoras-escolares-inversion-2027.html", "Las 105 cooperadoras escolares recibieron subsidios y habrá $160 millones en 2027", "Educación · Presupuesto"),
    ]
    featured_cards = [
        '<article class="story featured"><p class="meta">NOTA ESPECIAL · ' + html.escape(category) + '</p>'
        + '<h2><a href="' + html.escape(slug, quote=True) + '">' + html.escape(title) + '</a></h2>'
        + '<p>Informe ampliado con datos atribuidos y fuentes consultadas.</p></article>'
        for slug, title, category in featured
    ]
    curated = [
        ("../noticias/cout-escobar-consulta-vecinal-2027-2026-12-31.html", "Partido de Escobar · Política e instituciones", "Escobar abrió una nueva instancia de consulta sobre el Código de Ordenamiento Urbano", "El proyecto recibió conformidad técnica provincial y tendrá una etapa de consultas ciudadanas del 18 de enero al 12 de febrero de 2027."),
        ("../noticias/belen-canton-allanamiento-descargo-cannabis-2026-12-31.html", "Belén de Escobar · Seguridad y justicia", "El allanamiento en El Cantón abrió una controversia por permisos de cannabis medicinal", "El procedimiento derivó en un contrapunto entre la información oficial y el descargo de la defensa. La causa continúa bajo investigación judicial."),
        ("../noticias/garin-vecino-base-antartica-belgrano-ii-2026-12-31.html", "Garín · Comunidad e instituciones", "Un vecino de Garín integrará la conducción de la Base Antártica Belgrano II", "El teniente primero Marcos Ezequiel Rodríguez fue designado segundo jefe de la base durante la Campaña Antártica 2026/2027."),
        ("../noticias/maschwitz-udp-carlos-legaria-guardia-ano-nuevo-2026-12-31.html", "Ingeniero Maschwitz · Salud y servicios públicos", "La UDP Carlos Legaria mantiene guardia clínica y pediátrica las 24 horas", "El directorio municipal informa atención permanente en la unidad ubicada en El Dorado y Avellaneda."),
        ("../noticias/maquinista-savio-carlos-serquis-bomberos-jefe-2026-12-31.html", "Maquinista Savio · Instituciones y comunidad", "Carlos Serquis asumió como jefe del Cuerpo de Bomberos Voluntarios", "El oficial auxiliar de dotación tomó la conducción del cuartel el 17 de diciembre, tras más de dos décadas de servicio."),
        ("../noticias/matheu-udp-horacio-canesi-guardia-ano-nuevo-2026-12-31.html", "Matheu · Salud y servicios públicos", "Matheu cuenta con guardia clínica y pediátrica permanente en el Polo Sanitario", "El directorio municipal informa la disponibilidad de guardia clínica y pediátrica durante las 24 horas."),
        ("../noticias/loma-verde-caps-marta-velazco-guardia-ano-nuevo-2026-12-31.html", "Loma Verde · Salud y servicios públicos", "El CAPS Marta Velazco figura con guardia general las 24 horas", "El directorio municipal incluye al centro de atención primaria entre los servicios permanentes."),
        ("../noticias/24-de-febrero-caps-juan-carlos-selles-guardia-2026-12-31.html", "Barrio 24 de Febrero · Garín · Salud y servicios públicos", "El CAPS Juan Carlos Selles ofrece guardia clínica las 24 horas", "El centro está ubicado en el barrio 24 de Febrero de Garín, según la cartilla sanitaria municipal."),
    ]
    curated_cards = [
        '<article class="story"><p class="meta">' + html.escape(label) + ' · 31 de diciembre de 2026</p>'
        + '<h2><a href="' + html.escape(url, quote=True) + '">' + html.escape(title) + '</a></h2>'
        + '<p>' + html.escape(description) + '</p></article>'
        for url, label, title, description in curated
    ]
    content = '<section class="featured-section"><h2>Informes especiales</h2>' + "".join(featured_cards) + '</section>'
    content += '<section class="latest-section"><h2>Últimas publicaciones de La Gaceta</h2>' + "".join(curated_cards) + '</section>'
    content += '<section class="latest-section"><h2>Últimas publicaciones públicas</h2>' + ("".join(cards) or "<p>No se encontraron publicaciones recientes en las fuentes consultadas.</p>") + '</section>'
    generated = now.strftime("%d/%m/%Y %H:%M")
    document = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Actualidad · La Gaceta de Escobar</title>
<meta name="description" content="Titulares y referencias públicas recientes sobre el Partido de Escobar.">
<style>
:root{--paper:#eee7d9;--ink:#211d18;--muted:#71695e;--line:#8b8173;--red:#762d28}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 Georgia,serif}
.wrap{width:min(920px,calc(100% - 32px));margin:auto}header{padding:22px 0 14px;border-bottom:3px double var(--ink)}
.brand{font:34px Georgia,serif}nav{position:sticky;top:0;z-index:1000;display:flex;gap:18px;flex-wrap:wrap;padding:12px 0;border-bottom:1px solid var(--line);font:600 13px Arial,sans-serif;text-transform:uppercase;background:var(--paper);box-shadow:0 2px 5px rgba(33,29,24,.12)}
html{scroll-padding-top:64px}
h1{font-size:34px;margin:26px 0 8px}.notice{background:#e2d8c8;border-left:4px solid var(--red);padding:12px 15px;font-size:13px;color:#51493f}
.updated{font:12px Arial,sans-serif;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin:18px 0}
.story{padding:18px 0;border-top:1px solid var(--line)}.story h2{font-size:23px;line-height:1.25;margin:6px 0}.featured-section,.latest-section{margin-top:28px}.featured-section>h2,.latest-section>h2{font-size:24px;border-bottom:2px solid var(--ink);padding-bottom:8px}.featured{background:#e7dece;padding:16px;margin:12px 0;border-top:2px solid var(--red)}
a{color:inherit}a:hover{color:var(--red)}.meta,.source{font:12px Arial,sans-serif;color:var(--muted)}.source a{color:var(--red)}
footer{border-top:3px double var(--ink);padding:20px 0;margin-top:35px;font:12px Arial,sans-serif;color:var(--muted)}
</style></head><body><div class="wrap">
<header><a class="brand" href="../">La Gaceta de Escobar</a></header>
<nav aria-label="Secciones principales"><a href="../">Gaceta</a><a href="./">ACTUALIDAD</a><a href="../colaboraciones/">Colaboraciones</a></nav>
<main><h1>ACTUALIDAD</h1>
<p class="notice">Esta sección reúne informes especiales de La Gaceta y referencias de información pública reciente. Los informes identifican sus fuentes y distinguen los datos documentados de los aspectos que requieren seguimiento. Los titulares automáticos enlazan a su publicación original y no implican verificación independiente.</p>
<p class="updated">Actualizado automáticamente: GENERATED · Hora argentina · Ventana: últimas WINDOW horas</p>
CONTENT
</main><footer>La Gaceta de Escobar · Recopilación automática de información pública. Los derechos de cada publicación pertenecen a sus respectivos medios.<p><a href="../noticias/">Repositorio</a></p><p>Fecha de fundación: 1 de enero de 2027</p></footer>
</div></body></html>"""
    document = document.replace("GENERATED", generated).replace("WINDOW", str(MAX_AGE_HOURS)).replace("CONTENT", content)
    PUBLIC_PAGE.write_text(document, encoding="utf-8")



def main():
    now = dt.datetime.now(TZ)
    stories, failures = collect(now)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": now.isoformat(),
        "timezone": "America/Argentina/Buenos_Aires",
        "scope": "Partido de Escobar y sus siete localidades",
        "window_hours": MAX_AGE_HOURS,
        "total": len(stories),
        "items": stories,
        "feed_failures": failures,
        "editorial_policy": "Publicación automática de titulares y descripciones públicas sin verificación editorial previa; cada elemento enlaza a su fuente original.",
    }
    render_public_page(stories, now)
    (DATA_DIR / "actualidad-publica.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    day = now.strftime("%Y-%m-%d")
    lines = [
        f"# Bandeja de información pública - {now.strftime('%d/%m/%Y')}",
        "",
        f"Generada automáticamente: {now.strftime('%H:%M')} (Argentina).",
        f"Elementos detectados: {len(stories)}. Ventana: últimas {MAX_AGE_HOURS} horas.",
        "",
        "> Material publicado automáticamente sin verificación editorial previa. Consultar siempre la fuente original.",
        "",
    ]
    if not stories:
        lines += ["No se detectaron elementos nuevos que superen los filtros.\n"]
    for i, row in enumerate(stories, 1):
        lines += [
            f"## {i}. {row['title']}",
            f"- Fecha: {row['published_at']}",
            f"- Fuente: {row['source']}",
            f"- Localidad: {row['locality']}",
            f"- Enlace: {row['url']}",
            f"- Descripción pública: {row['description'] or 'Sin descripción disponible.'}",
            "- Estado: publicado automáticamente; sin verificación independiente.",
            "",
        ]
    if failures:
        lines += ["## Fuentes que no respondieron", ""]
        lines += [f"- {row['query']} ({row['error']})" for row in failures]
        lines.append("")
    (QUEUE_DIR / f"actualidad-publica-{day}.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(f"Elementos publicados en la web y GitHub: {len(stories)}; fallos de consulta: {len(failures)}")


if __name__ == "__main__":
    main()

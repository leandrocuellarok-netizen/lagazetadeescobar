#!/usr/bin/env python3
"""Recolecta titulares y datos públicos recientes sobre el Partido de Escobar.

La salida es una bandeja de investigación: no publica noticias en el sitio ni copia
artículos completos. Cada candidato conserva medio, fecha y enlace de la fuente.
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
                "review_status": "pendiente_de_revision",
            })
    stories.sort(key=lambda row: row["published_at"], reverse=True)
    return stories[:MAX_ITEMS], failures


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
        "editorial_policy": "Borradores de investigación; no publicar sin verificación y revisión humana.",
    }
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
        "> Material de investigación. No constituye una noticia verificada ni se publica automáticamente.",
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
            "- Estado: pendiente de verificación y revisión editorial.",
            "",
        ]
    if failures:
        lines += ["## Fuentes que no respondieron", ""]
        lines += [f"- {row['query']} ({row['error']})" for row in failures]
        lines.append("")
    (QUEUE_DIR / f"actualidad-publica-{day}.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print(f"Elementos incorporados a GitHub: {len(stories)}; fallos de consulta: {len(failures)}")


if __name__ == "__main__":
    main()

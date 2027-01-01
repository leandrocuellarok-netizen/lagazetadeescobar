from pathlib import Path
import re
import os

ROOT = Path(__file__).resolve().parents[1]
MENU = [
    ("Gaceta", "index.html"),
    ("ACTUALIDAD", "actualidad-automatica/"),
    ("Colaboraciones", "colaboraciones/"),
]

for page in ROOT.rglob("*.html"):
    if ".git" in page.parts:
        continue
    rel_dir = page.parent.relative_to(ROOT)
    depth = len(rel_dir.parts)
    prefix = "../" * depth
    nav_links = "".join(
        f'<a href="{prefix}{target}">{label}</a>'
        for label, target in MENU
    )
    content = page.read_text(encoding="utf-8")
    nav_pattern = re.compile(r'<nav\b[^>]*>.*?</nav>', re.I | re.S)
    match = nav_pattern.search(content)
    if match:
        opening = re.match(r'<nav\b[^>]*>', match.group(0), re.I).group(0)
        content = content[:match.start()] + opening + nav_links + "</nav>" + content[match.end():]

    repo_href = os.path.relpath(ROOT / "noticias" / "index.html", page.parent).replace(os.sep, "/")
    footer_pattern = re.compile(r'<footer\b[^>]*>.*?</footer>', re.I | re.S)
    footer = footer_pattern.search(content)
    if footer:
        footer_html = footer.group(0)
        if "Repositorio" not in footer_html:
            footer_html = footer_html.replace(
                "</footer>",
                f'<p><a href="{repo_href}">Repositorio</a></p></footer>'
            )
        if "Fecha de fundación: 1 de enero de 2027" not in footer_html:
            footer_html = footer_html.replace(
                "</footer>",
                '<p>Fecha de fundación: 1 de enero de 2027</p></footer>'
            )
        content = content[:footer.start()] + footer_html + content[footer.end():]

    page.write_text(content, encoding="utf-8")

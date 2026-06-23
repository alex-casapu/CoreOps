"""
Document generators — turn a title + sections into file bytes.

One pure function per format (no DB, no IO side effects beyond an in-memory
buffer) so they are trivially testable. Input shape is shared across formats::

    title:    str
    sections: list[{"heading": str, "body": str}]

For slides (pptx) each section is one slide; body lines become bullet points.
For docx/pdf/md each section is a heading + paragraph.
"""

from __future__ import annotations

import io
import re
from typing import Any

# (extension, mime type) per supported format.
FORMATS: dict[str, tuple[str, str]] = {
    "pptx": (
        "pptx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ),
    "docx": (
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    "pdf": ("pdf", "application/pdf"),
    "md": ("md", "text/markdown"),
}


def slugify(title: str, fallback: str = "documento") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.strip().lower()).strip("-")
    return slug or fallback


# Raw single-file artifacts (code / markup) saved VERBATIM — no section machinery.
# This is what lets the agent produce a runnable file (e.g. a self-contained HTML
# app with inline CSS/JS) that the user downloads and opens in the browser.
RAW_MIME: dict[str, str] = {
    "html": "text/html",
    "htm": "text/html",
    "css": "text/css",
    "js": "text/javascript",
    "mjs": "text/javascript",
    "ts": "text/typescript",
    "jsx": "text/jsx",
    "tsx": "text/tsx",
    "json": "application/json",
    "py": "text/x-python",
    "sh": "text/x-shellscript",
    "sql": "text/plain",
    "txt": "text/plain",
    "csv": "text/csv",
    "xml": "application/xml",
    "svg": "image/svg+xml",
    "md": "text/markdown",
}


def raw_artifact(filename: str, content: str) -> tuple[bytes, str, str]:
    """Save raw text/code verbatim. Returns (file_bytes, safe_filename, mime_type).

    The filename is reduced to a safe basename (no path separators) and given a
    .txt extension if it has none; the mime type is looked up from the extension
    (defaulting to text/plain). Content is stored exactly as written — this is for
    code/markup, not for the section-based document builders above.
    """
    name = re.sub(r"[\\/]+", "-", filename.strip()).lstrip(".") or "file.txt"
    if "." not in name:
        name = f"{name}.txt"
    ext = name.rsplit(".", 1)[-1].lower()
    mime = RAW_MIME.get(ext, "text/plain")
    return content.encode("utf-8"), name, mime


# Leading bullet markers the LLM tends to include in the body. We strip them so
# each format can render its own native bullet instead of showing a literal dash.
_BULLET_RE = re.compile(r"^\s*(?:[-*•·‣◦]|✓|✔|[0-9]+[.)])\s+")


def _body_lines(section: dict[str, Any]) -> list[str]:
    """Body split into clean lines with any leading bullet/number marker removed."""
    out: list[str] = []
    for ln in str(section.get("body", "")).splitlines():
        ln = ln.strip()
        if ln:
            out.append(_BULLET_RE.sub("", ln))
    return out


def build_md(title: str, sections: list[dict[str, Any]]) -> bytes:
    parts = [f"# {title}", ""]
    for s in sections:
        heading = str(s.get("heading", "")).strip()
        if heading:
            parts.append(f"## {heading}")
        lines = _body_lines(s)
        # Single line → paragraph; multiple → bullet list.
        if len(lines) == 1:
            parts.append(lines[0])
        else:
            parts.extend(f"- {ln}" for ln in lines)
        parts.append("")
    return "\n".join(parts).encode("utf-8")


def build_docx(title: str, sections: list[dict[str, Any]]) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading(title, level=0)
    for s in sections:
        heading = str(s.get("heading", "")).strip()
        if heading:
            doc.add_heading(heading, level=1)
        lines = _body_lines(s)
        if len(lines) == 1:
            doc.add_paragraph(lines[0])
        else:
            for ln in lines:
                doc.add_paragraph(ln, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# Map common non-latin-1 glyphs to ASCII so the PDF core font renders them
# instead of dropping them. Anything still unencodable is removed (not "?").
_PDF_SYMBOLS = {ord(k): v for k, v in {"✓": "-", "✔": "-", "•": "-", "·": "-", "–": "-", "—": "-", "’": "'"}.items()}  # noqa: RUF001


def _latin1(text: str) -> str:
    return text.translate(_PDF_SYMBOLS).encode("latin-1", "ignore").decode("latin-1")


def build_pdf(title: str, sections: list[dict[str, Any]]) -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    # new_x=LMARGIN/new_y=NEXT returns the cursor to the left margin on a new
    # line after each block; without it w=0 leaves x at the right margin and the
    # next multi_cell has zero width ("Not enough horizontal space").
    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 10, _latin1(title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    for s in sections:
        heading = str(s.get("heading", "")).strip()
        if heading:
            pdf.set_font("Helvetica", "B", 14)
            pdf.multi_cell(0, 8, _latin1(heading), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        lines = _body_lines(s)
        pdf.set_font("Helvetica", "", 11)
        if len(lines) == 1:
            pdf.multi_cell(0, 6, _latin1(lines[0]), new_x="LMARGIN", new_y="NEXT")
        else:
            for ln in lines:
                pdf.multi_cell(0, 6, _latin1(f"  -  {ln}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
    return bytes(pdf.output())


def build_pptx(title: str, sections: list[dict[str, Any]]) -> bytes:
    from pptx import Presentation

    prs = Presentation()
    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = title

    for s in sections:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = str(s.get("heading", "")).strip() or " "
        lines = _body_lines(s)
        tf = slide.placeholders[1].text_frame
        tf.text = lines[0] if lines else ""
        for extra in lines[1:]:
            tf.add_paragraph().text = extra

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


_BUILDERS = {
    "md": build_md,
    "docx": build_docx,
    "pdf": build_pdf,
    "pptx": build_pptx,
}


def generate(fmt: str, title: str, sections: list[dict[str, Any]]) -> tuple[bytes, str, str]:
    """Return (file_bytes, filename, mime_type) for *fmt*. Raises ValueError if unknown."""
    if fmt not in FORMATS:
        raise ValueError(f"Formato non supportato: {fmt}. Usa uno di: {', '.join(FORMATS)}")
    ext, mime = FORMATS[fmt]
    data = _BUILDERS[fmt](title, sections or [])
    filename = f"{slugify(title)}.{ext}"
    return data, filename, mime

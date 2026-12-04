"""Convert supported message files to UTF-8 plain text before planning."""
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO


class InputError(ValueError):
    """The input cannot be safely converted into a non-empty text pack."""


TEXT_SUFFIXES = {".txt", ".text", ".md", ".markdown", ""}
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_DOCUMENT_XML = 8 * 1024 * 1024


def markdown_to_text(text):
    lines = []
    in_fence = False
    for line in text.splitlines():
        if re.match(r"^\s*(```+|~~~+)", line):
            in_fence = not in_fence
            continue
        if in_fence:
            lines.append(line)
            continue
        if re.fullmatch(r"\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*", line):
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+", "", line)
        if re.fullmatch(r"\s*[-*_]{3,}\s*", line):
            continue
        if line.strip().startswith("|") and line.strip().endswith("|"):
            line = "\t".join(cell.strip() for cell in line.strip().strip("|").split("|"))
        line = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1 (image: \2)", line)
        line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", line)
        line = re.sub(r"`([^`]+)`", r"\1", line)
        line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
        line = re.sub(r"(?<!\w)(\*|_)(.+?)\1(?!\w)", r"\2", line)
        line = re.sub(r"<[^>]+>", "", line)
        lines.append(line)
    return "\n".join(lines).strip()


def _paragraph_text(paragraph):
    parts = []
    for node in paragraph.iter():
        if node.tag == WORD_NS + "t":
            parts.append(node.text or "")
        elif node.tag == WORD_NS + "tab":
            parts.append("\t")
        elif node.tag in (WORD_NS + "br", WORD_NS + "cr"):
            parts.append("\n")
    return "".join(parts).strip()


def docx_to_text(raw):
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            try:
                document = archive.getinfo("word/document.xml")
            except KeyError as error:
                raise InputError("The DOCX file has no document body.") from error
            if document.file_size > MAX_DOCUMENT_XML:
                raise InputError("The DOCX document body is too large to convert safely.")
            if any(name.startswith("word/media/") for name in archive.namelist()):
                raise InputError("This DOCX contains images. Add their contents as text before uploading.")
            root = ET.fromstring(archive.read(document))
    except InputError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, OSError, RuntimeError) as error:
        raise InputError("This is not a readable DOCX file.") from error

    body = root.find(".//" + WORD_NS + "body")
    if body is None:
        raise InputError("The DOCX file has no readable document body.")
    blocks = []
    for element in body:
        if element.tag == WORD_NS + "p":
            blocks.append(_paragraph_text(element))
        elif element.tag == WORD_NS + "tbl":
            for row in element.findall(WORD_NS + "tr"):
                cells = []
                for cell in row.findall(WORD_NS + "tc"):
                    paragraphs = [_paragraph_text(p) for p in cell.findall(WORD_NS + "p")]
                    cells.append("\n".join(value for value in paragraphs if value))
                blocks.append("\t".join(cells))
    return "\n".join(blocks).strip()


def convert_bytes(filename, raw):
    """Decode supported text files and extract DOCX paragraphs/tables."""
    suffix = os.path.splitext(filename)[1].lower()
    if suffix == ".docx":
        text = docx_to_text(raw)
    elif suffix in TEXT_SUFFIXES:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise InputError("Text files must use UTF-8 encoding.") from error
        if suffix in (".md", ".markdown"):
            text = markdown_to_text(text)
    else:
        raise InputError(
            f"Unsupported file format '{suffix}'. Use .txt, .text, .md, .markdown or .docx."
        )
    if not text.strip():
        raise InputError("The file is empty after text conversion.")
    return text.strip()


def read_file(path):
    try:
        with open(path, "rb") as source:
            raw = source.read()
    except OSError as error:
        raise InputError(f"Cannot read {path}: {error.strerror or error}") from error
    return convert_bytes(os.path.basename(path), raw)

import logging
import re
from pathlib import Path
from typing import Literal

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from .identifiers import normalize_code
from .models import SourceRef, TextRecord

logger = logging.getLogger(__name__)
_CODE = r"[A-Z]{1,3}[- ]?\d+"
_HEADING = re.compile(
    rf"^\s*(?:(?:compound|example|соединение|пример)\s*(?:no\.?\s*|№\s*)?"
    rf"(?P<explicit>{_CODE}|\d+)\b|(?P<bare>{_CODE})(?=\s*(?:[:.)]|$)))",
    re.I,
)
_BIO_HEADING = re.compile(
    r"^\s*(?:biological (?:assay|protocol|examples?)|(?:bio)?assay(?: protocol)?\b|"
    r"(?:биологическ\w+|ферментативн\w+|клеточн\w+)\s+(?:анализ|исследован|эксперимент|протокол))", re.I
)
_BIO_HINT = re.compile(
    r"\b(?:cell viability|enzymatic|fluorescence|assay|cell line|клеточн\w+|ферментативн\w+|"
    r"флуоресценц\w+|люминесценц\w+|жизнеспособн\w+)\b", re.I,
)
_SYNTHESIS_HINT = re.compile(r"\b(?:synthesis|synthetic|preparation|синтез\w+|получени\w+)\b", re.I)


class TextParser:
    def __init__(self, kind: Literal["auto", "synthesis", "bio_protocol"] = "auto"):
        self.kind = kind

    def parse(self, path: str | Path) -> list[TextRecord]:
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".txt":
            try:
                lines = path.read_text(encoding="utf-8-sig").splitlines()
            except UnicodeDecodeError:
                lines = path.read_text(encoding="cp1251").splitlines()
        elif suffix == ".docx":
            lines = []
            for block in Document(path).iter_inner_content():
                if isinstance(block, Paragraph):
                    lines.append(block.text)
                elif isinstance(block, Table):
                    lines.extend("\t".join(cell.text for cell in row.cells) for row in block.rows)
        else:
            raise ValueError(f"Unsupported text format: {path.suffix}")
        records = []
        start = 1
        codes = []
        current_kind = None
        block = []

        def emit() -> None:
            text = "\n".join(block).strip()
            if not text:
                return
            kind = current_kind
            if kind is None:
                if self.kind != "auto":
                    kind = self.kind
                elif _BIO_HINT.search(text):
                    kind = "bio_protocol"
                elif codes or _SYNTHESIS_HINT.search(text):
                    kind = "synthesis"
                else:
                    kind = "unclassified"
            records.append(TextRecord(
                kind=kind, internal_codes=codes, text=text,
                source=SourceRef(path=str(path), position=start),
            ))
            logger.info("Parsed %s block %s:%d", kind, path, start)

        for position, line in enumerate(lines, 1):
            heading = _HEADING.match(line) if self.kind != "bio_protocol" else None
            is_bio = self.kind != "synthesis" and _BIO_HEADING.match(line)
            if heading or is_bio:
                emit()
                start, block = position, []
                current_kind = "bio_protocol" if is_bio else "synthesis"
                codes = [normalize_code(heading["explicit"] or heading["bare"])] if heading else []
            block.append(line)
        emit()
        if not records:
            logger.warning("Skipped empty text source: %s", path)
        return records

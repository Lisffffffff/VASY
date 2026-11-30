"""In-memory ingestion of laboratory structures, measurements, and notes."""
import logging
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from .identifiers import normalize_code
from .models import CompoundRecord, IngestionResult, SourceRef, TableRecord, TextRecord
from .sdf import SDFParser
from .tabular import TableParser
from .text import TextParser

__all__ = [
    "CompoundRecord", "IngestionResult", "SourceRef", "TableRecord", "TextRecord",
    "SDFParser", "TableParser", "TextParser", "ingest",
]
logger = logging.getLogger(__name__)


def ingest(
    *,
    sdf_paths: Iterable[str | Path] = (),
    table_paths: Iterable[str | Path] = (),
    synthesis_paths: Iterable[str | Path] = (),
    bio_protocol_paths: Iterable[str | Path] = (),
    text_paths: Iterable[str | Path] = (),
) -> IngestionResult:
    """Merge identical structures and attach records with unambiguous identifiers."""
    result = IngestionResult()
    by_smiles: dict[str, CompoundRecord] = {}
    for path in sdf_paths:
        for record in SDFParser().parse(path):
            existing = by_smiles.get(record.smiles)
            if existing is None:
                by_smiles[record.smiles] = record
                continue
            existing.internal_codes = list(dict.fromkeys(existing.internal_codes + record.internal_codes))
            existing.sources.extend(record.sources)
            for key, value in record.raw_properties.items():
                previous = existing.raw_properties.get(key)
                if previous is None:
                    existing.raw_properties[key] = value
                elif previous != value:
                    values = previous if isinstance(previous, list) else [previous]
                    existing.raw_properties[key] = list(dict.fromkeys([*values, value]))

    result.compounds = list(by_smiles.values())
    by_code: dict[str, set[str]] = defaultdict(set)
    for compound in result.compounds:
        for code in compound.internal_codes:
            by_code[normalize_code(code)].add(compound.smiles)

    def target(codes: list[str]) -> CompoundRecord | None:
        candidates = set().union(*(by_code.get(normalize_code(code), set()) for code in codes))
        return by_smiles[next(iter(candidates))] if len(candidates) == 1 else None

    for path in table_paths:
        for row in TableParser().parse(path):
            result.table_records.append(row)
            compound = target(row.internal_codes)
            if compound is None:
                result.unmatched_tables.append(row)
                logger.warning("No unique structure for table record %s", row.source)
                continue
            for key, value in row.numeric_results.items():
                compound.bio_results.setdefault(key, []).append(value)

    for parser, paths in (
        (TextParser("synthesis"), synthesis_paths),
        (TextParser("bio_protocol"), bio_protocol_paths),
        (TextParser(), text_paths),
    ):
        for path in paths:
            for block in parser.parse(path):
                result.text_records.append(block)
                if block.kind != "synthesis":
                    continue
                compound = target(block.internal_codes)
                if compound is None:
                    result.unmatched_synthesis.append(block)
                    logger.warning("No unique structure for synthesis block %s", block.source)
                else:
                    compound.synthesis_text = "\n\n".join(
                        filter(None, (compound.synthesis_text, block.text))
                    )
    return result

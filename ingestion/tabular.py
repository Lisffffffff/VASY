import csv
import io
import logging
import math
import re
from pathlib import Path

import pandas as pd

from .models import SourceRef, TableRecord

logger = logging.getLogger(__name__)
_ID_WORDS = {"id", "code", "compound", "sample", "name", "№", "код", "номер", "соединение", "образец"}
_ID_PARTS = {"id", "code", "number", "no", "identifier", "№", "код", "номер"}
_NUMBER = re.compile(r"([<>]=?|[≤≥=])?\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:e[+-]?\d+)?)\s*%?", re.I)


def _identifier_score(label: str) -> int:
    words = set(re.findall(r"[^\W_]+|№", label))
    if words & _ID_PARTS:
        return 3
    if label in _ID_WORDS:
        return 2
    if words & {"compound", "sample", "соединение", "образец"} and words & {"name", "название"}:
        return 1
    return 0


def _numeric(value: object) -> tuple[float, str | None] | None:
    if isinstance(value, bool):
        return None
    match = _NUMBER.fullmatch(str(value).strip().replace("−", "-"))
    if not match:
        return None
    number = float(match[2].replace(",", "."))
    if math.isfinite(number):
        return number, match[1]
    return None


class TableParser:
    def __init__(self, *, keep_unlabelled: bool = False):
        self.keep_unlabelled = keep_unlabelled

    def parse(self, path: str | Path) -> list[TableRecord]:
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".csv":
            try:
                content = path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                content = path.read_text(encoding="cp1251")
            try:
                dialect = csv.Sniffer().sniff(content[:8192], delimiters=",;\t")
            except csv.Error:
                delimiter = max((",",";","\t"), key=lambda char: content.count(char))
                rows = list(csv.reader(io.StringIO(content), delimiter=delimiter))
            else:
                rows = list(csv.reader(io.StringIO(content), dialect))
            sheets = {None: pd.DataFrame(rows, dtype=object)}
        elif suffix in {".xls", ".xlsx", ".xlsm"}:
            sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object, keep_default_na=False)
        else:
            raise ValueError(f"Unsupported table format: {path.suffix}")
        return [record for sheet, frame in sheets.items() for record in self._read_rows(path, sheet, frame)]

    def _read_rows(self, path: Path, sheet: str | None, frame: pd.DataFrame) -> list[TableRecord]:
        rows = list(frame.itertuples(index=False, name=None))
        header_index = None
        for index, row in enumerate(rows):
            labels = [re.sub(r"([a-z])([A-Z])", r"\1 \2", str(value)).lower().strip()
                      for value in row]
            scores = [_identifier_score(label) for label in labels]
            if scores and max(scores):
                header_index = index
                id_index = scores.index(max(scores))
                break
        if header_index is None:
            logger.warning("Skipped table without a compound ID column: %s (%s)", path, sheet)
            return []
        used = set()
        columns = []
        for pos, value in enumerate(rows[header_index], 1):
            original = str(value).lower().strip() if not pd.isna(value) else ""
            name = original or f"column_{pos}"
            while name in used:
                name += "_2"
            used.add(name)
            columns.append(name)
        records = []
        for position, row in enumerate(rows[header_index + 1:], header_index + 2):
            code = row[id_index]
            has_code = not pd.isna(code) and bool(str(code).strip())
            if not has_code:
                if not any(not pd.isna(value) and str(value).strip() for value in row):
                    continue
                if not self.keep_unlabelled:
                    logger.warning("Skipped row without compound ID: %s (%s):%d", path, sheet, position)
                    continue
            if isinstance(code, float) and code.is_integer():
                code = int(code)
            raw = {}
            numeric = {}
            operators = {}
            coordinates = {}
            for column_index, (name, value) in enumerate(zip(columns, row)):
                if column_index == id_index or pd.isna(value):
                    continue
                raw[name] = value
                coordinates[name] = column_index + 1
                parsed = _numeric(value)
                if parsed is not None:
                    numeric[name], operator = parsed
                    if operator is not None:
                        operators[name] = operator
            records.append(TableRecord(
                internal_codes=[str(code).strip()] if has_code else [], numeric_results=numeric,
                operators=operators, raw_values=raw, columns=coordinates,
                source=SourceRef(path=str(path), sheet=sheet, position=position),
            ))
            logger.info("Parsed table row %s (%s):%d", path, sheet, position)
        return records

"""Versioned MCP workflow for a small-molecule dossier."""
import base64
import binascii
import hashlib
import io
import json
import re
import textwrap
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl.utils import get_column_letter
from PIL import Image, ImageChops, ImageDraw, ImageFont
from rdkit import Chem
from rdkit.Chem import Draw, rdChemReactions, rdDepictor, rdMolDescriptors

from ingestion import CompoundRecord, SDFParser, TableParser, TextParser
from ingestion.identifiers import normalize_code
from src.export.docx_generator import _split_row, export_docx, markdown_blocks
from src.export.pct import CYRILLIC, INVALID_XML, SECTIONS, validate_sections
from src.generation.patent_generator import _markdown_cell
from src.markush import MarkushBuilder, number_compounds

from .activity import ActivityRule
from .core import Workspace
from .package_schema import (SOURCE_TYPES, Assay, DraftReview, Filing, Package, ReviewScheme, ReviewStructure,
                             checklist, source_name, workflow_plan)

MAX_FILE = 10 * 1024 * 1024
MAX_PACKAGE = 50 * 1024 * 1024
MAX_RECORDS = 3000
MAX_ATTACHMENTS = 100
PROJECT = re.compile(r"[\w -]{1,64}")
SYNTHESIS_NAME = re.compile(r"synth|exampl|chemistry|синтез|синтетик|пример|химик", re.I)
PROTOCOL_NAME = re.compile(r"protocol|assay|method|методик|протокол|биолог", re.I)
NUMBER = re.compile(r"(?:[<>]=?|[≤≥=])?\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)\s*%?")
OPEN_CLAIMS = "Claim scope remains open for review."


def english_single_line(value):
    return bool(value.strip()) and len(value.splitlines()) == 1 and not (CYRILLIC.search(value) or INVALID_XML.search(value))


def printable_source(name):
    # Keep English document text compatible with the export profile; retain exact names in evidence.
    return name if english_single_line(name) else name.encode("unicode_escape").decode("ascii")


def render_scheme(path, scheme):
    if scheme["reaction_smiles"]:
        reaction = rdChemReactions.ReactionFromSmarts(scheme["reaction_smiles"], useSmiles=True)
        draw = Draw.MolDraw2DCairo(1000, 360)
        draw.drawOptions().useBWAtomPalette()
        draw.DrawReaction(reaction)
        draw.FinishDrawing()
        path.write_bytes(draw.GetDrawingText())
        return
    steps = [textwrap.wrap(step, 59, break_long_words=True) for step in scheme["steps"]]
    heights = [max(64, 34 + 29 * len(lines)) for lines in steps]
    image = Image.new("RGB", (950, 24 + sum(heights) + 35 * (len(steps) - 1)), "white")
    canvas = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=25)
    y = 12
    for index, (lines, height) in enumerate(zip(steps, heights)):
        canvas.rounded_rectangle((24, y, 926, y + height), radius=12, outline="black", width=3)
        for line_index, line in enumerate(lines):
            canvas.text((475, y + 20 + line_index * 29), line, anchor="mt", font=font, fill="black")
        y += height
        if index + 1 < len(steps):
            canvas.line((475, y, 475, y + 29), fill="black", width=3)
            canvas.polygon(((468, y + 25), (482, y + 25), (475, y + 34)), fill="black")
            y += 35
    image.save(path)


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(encode(value).encode()).hexdigest()


def bounded_read(path: Path) -> bytes:
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
    except OSError as error:
        raise ValueError(f"Не удалось прочитать файл: {path.name}.") from error
    if len(data) > MAX_FILE:
        raise ValueError(f"Файл {path.name} превышает 10 МиБ.")
    return data


def text_lines(text: str) -> list[str]:
    # Source prose is not treated as Markdown instructions by the renderer.
    return [line.strip().replace("\t", " ").replace("|", " / ") if line.lstrip().startswith("|")
            else line.strip().replace("\t", " ") for line in text.splitlines() if line.strip()]


class PatentPackages:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace
        self.artifacts = workspace.database.parent / "patent_assets"
        self.attachments = workspace.database.parent / "attachments"
        with workspace.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS patent_packages (
                    project TEXT, version TEXT, snapshot TEXT,
                    PRIMARY KEY (project, version)
                );
                CREATE TABLE IF NOT EXISTS patent_setup (
                    project TEXT PRIMARY KEY, settings TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS patent_draft_reviews (
                    project TEXT PRIMARY KEY, review TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS patent_resolutions (
                    project TEXT, version TEXT, record TEXT, decision TEXT,
                    PRIMARY KEY (project, version, record),
                    FOREIGN KEY (project, version) REFERENCES patent_packages(project, version)
                );
                CREATE TABLE IF NOT EXISTS patent_options (
                    project TEXT, version TEXT, name TEXT, value TEXT,
                    PRIMARY KEY (project, version, name),
                    FOREIGN KEY (project, version) REFERENCES patent_packages(project, version)
                );
                CREATE TABLE IF NOT EXISTS patent_drafts (
                    project TEXT, version TEXT, draft TEXT, payload TEXT,
                    PRIMARY KEY (project, version, draft),
                    FOREIGN KEY (project, version) REFERENCES patent_packages(project, version)
                );
            """)

    def folder(self, project: str) -> Path:
        if not PROJECT.fullmatch(project) or not project.strip() or project != project.strip():
            raise ValueError("Название папки проекта: до 64 букв, цифр, пробелов, дефисов или подчёркиваний.")
        root = self.workspace.input_dir
        path = root / project
        try:
            if path.resolve() != path or path.exists() and not path.is_dir():
                raise ValueError("Выберите обычную папку проекта во входных материалах.")
        except PermissionError:
            # The chat workflow does not depend on the optional input mount.
            pass
        return path

    @staticmethod
    def local_entries(directory: Path, warnings: set[str] | None = None) -> list[Path]:
        try:
            return list(directory.iterdir()) if not directory.is_symlink() else []
        except (FileNotFoundError, NotADirectoryError):
            return []
        except PermissionError:
            if warnings is not None:
                warnings.add("Локальная папка недоступна для чтения. Можно продолжить с вложениями из чата или через форму загрузки.")
            return []

    def files(self, folder: Path, warnings: set[str] | None = None) -> dict[str, tuple[Path, str]]:
        found = {}
        for directory, origin in ((folder, "project_folder"), (self.attachments / folder.name, "attachment")):
            entries = (self.local_entries(directory, warnings) if origin == "project_folder" else
                       list(directory.iterdir()) if directory.is_dir() and not directory.is_symlink() else [])
            for path in entries:
                if (source_name(path.name) and path.suffix.lower() in SOURCE_TYPES
                        and not path.is_symlink() and path.is_file()):
                    found[path.name] = (path, origin)
        return found

    def attach_encoded(self, project: str, entries: list[tuple[str, str]]) -> dict:
        files = []
        total = 0
        for name, encoded in entries:
            if len(encoded) > ((MAX_FILE + 2) // 3) * 4:
                raise ValueError(f"Файл «{name}» превышает 10 МиБ.")
            try:
                data = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as error:
                raise ValueError(f"Не удалось передать оригинал файла «{name}». Прикрепите его ещё раз.") from error
            total += len(data)
            if total > MAX_PACKAGE:
                raise ValueError("Общий размер вложений превышает 50 МиБ.")
            files.append((name, data))
        return self.attach(project, files)

    def attach(self, project: str, files: list[tuple[str, bytes]]) -> dict:
        folder = self.folder(project)
        if not 1 <= len(files) <= 20:
            raise ValueError("Прикрепите от 1 до 20 файлов за один раз.")
        for name, data in files:
            if not source_name(name) or Path(name).suffix.lower() not in SOURCE_TYPES:
                raise ValueError(f"Формат или имя файла «{name}» не поддерживается.")
            if not data or len(data) > MAX_FILE:
                raise ValueError(f"Файл «{name}» пуст или превышает 10 МиБ.")

        directory = self.attachments / project
        if self.attachments.is_symlink() or directory.is_symlink():
            raise ValueError("Хранилище вложений проекта недоступно.")
        received = []
        with self.workspace.connect() as db:
            db.execute("BEGIN IMMEDIATE")  # Serialize naming and quota checks across writers.
            existing = self.files(folder)
            current = [path for path, origin in existing.values() if origin == "attachment"]
            pending: dict[str, bytes] = {}
            for name, data in files:
                stem, suffix = Path(name).stem, Path(name).suffix
                candidate = name
                index = 2
                checksum = hashlib.sha256(data).hexdigest()
                while candidate in existing or candidate in pending:
                    if candidate in pending:
                        identical = pending[candidate] == data
                    else:
                        path, origin = existing[candidate]
                        identical = (origin == "attachment" and path.stat().st_size == len(data)
                                     and hashlib.sha256(bounded_read(path)).hexdigest() == checksum)
                    if identical:
                        break
                    marker = f" ({index}){suffix}"
                    limit = 200 - len(marker.encode())
                    candidate = stem.encode()[:limit].decode(errors="ignore") + marker
                    index += 1
                else:
                    pending[candidate] = data
                received.append(dict(name=candidate, original_name=name, size=len(data), sha256=checksum))
            if (len(current) + len(pending) > MAX_ATTACHMENTS or
                    sum(path.stat().st_size for path in current) + sum(map(len, pending.values())) > MAX_PACKAGE):
                raise ValueError("В проекте можно хранить до 100 вложений общим размером 50 МиБ.")
            for name, data in pending.items():
                with self.workspace.temporary_file(directory / name, mode=0o600) as temporary:
                    temporary.write_bytes(data)
        return {**self.start(project), "received_files": received, "message": f"Файлов принято: {len(received)}."}

    def settings(self, db, project: str) -> dict:
        row = db.execute("SELECT settings FROM patent_setup WHERE project=?", (project,)).fetchone()
        return json.loads(row["settings"]) if row else {}

    def setup(self, project: str, fields: dict, *, assay: tuple[str, Assay | None] | None = None):
        self.folder(project)
        fields = {key: value for key, value in fields.items() if value is not None}
        if "filing" in fields:
            fields["filing"] = fields["filing"].model_dump(mode="json", exclude_unset=True)
        with self.workspace.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            changes = self.settings(db, project)
            if "filing" in fields:
                fields["filing"] = dict(changes.get("filing", {}), **fields["filing"])
            changes.update(fields)
            if assay is not None:
                column, value = assay
                assays = changes.setdefault("assays", {})
                if value is None:
                    assays.pop(column, None)
                else:
                    assays[column] = value.model_dump(mode="json")
            Package.model_validate(changes)
            db.execute("INSERT OR REPLACE INTO patent_setup VALUES (?, ?)", (project, encode(changes)))
        return self.start(project)

    def set_assay(self, project: str, column: str, name: str | None, unit: str | None,
                  protocol: str | None, remove: bool):
        key = column.strip().lower()
        if not key:
            raise ValueError("Укажите заголовок столбца с измерениями.")
        if remove:
            return self.setup(project, {}, assay=(key, None))
        if not (name and unit and protocol and protocol.strip()):
            raise ValueError("Укажите название анализа, единицу измерения и файл с методикой.")
        return self.setup(project, {}, assay=(key, Assay(name=name, unit=unit, protocol=protocol)))

    def inputs(self, project: str, warnings: set[str] | None = None):
        folder = self.folder(project)
        available = self.files(folder, warnings)
        inventory = [dict(name=name, kind=SOURCE_TYPES[path.suffix.lower()], origin=origin)
                     for name, (path, origin) in sorted(available.items(), key=lambda item: item[0].casefold())]
        with self.workspace.connect() as db:
            settings = self.settings(db, project)
        detected = {}
        for kind in ("structures", "measurements"):
            names = [item["name"] for item in inventory if item["kind"] == kind]
            if len(names) == 1:
                detected[kind] = names
        notes = [item["name"] for item in inventory if item["kind"] == "notes"]
        synthesis = [name for name in notes if SYNTHESIS_NAME.search(name) and not PROTOCOL_NAME.search(name)]
        if len(synthesis) == 1:
            detected["synthesis"] = synthesis
        package = Package.model_validate({**detected, **settings})
        missing, sources = checklist(package, {name: item[0] for name, item in available.items()})
        return package, folder, missing, sources, inventory, detected

    def draft_review(self, project: str, review: DraftReview | None = None) -> dict:
        self.folder(project)
        with self.workspace.connect() as db:
            if review is not None:
                db.execute("INSERT INTO patent_draft_reviews VALUES (?, ?) "
                           "ON CONFLICT(project) DO UPDATE SET review=excluded.review", (project, review.model_dump_json()))
            row = db.execute("SELECT review FROM patent_draft_reviews WHERE project=?", (project,)).fetchone()
        return {"ok": True, "project": project, "review": DraftReview.model_validate_json(row["review"]).model_dump()
                if row else None}

    def read_source(self, project: str, file: str, offset: int = 0) -> dict:
        item = self.files(self.folder(project)).get(file)
        if item is None or SOURCE_TYPES[item[0].suffix.lower()] not in {"notes", "measurements"}:
            raise ValueError("Выберите текстовый документ или таблицу из списка файлов проекта.")
        path = item[0]
        if path.stat().st_size > MAX_FILE:
            raise ValueError("Размер файла превышает 10 МиБ.")
        try:
            if SOURCE_TYPES[path.suffix.lower()] == "notes":
                records = [dict(position=r.source.position, text=r.text) for r in TextParser().parse(path)]
            else:
                records = [dict(position=r.source.position, sheet=r.source.sheet, values=r.raw_values)
                           for r in TableParser(keep_unlabelled=True).parse(path)]
        except Exception as error:
            raise ValueError("Не удалось прочитать исходный файл.") from error
        text = encode(records)
        end = offset + 16000
        return {"ok": True, "file": file, "offset": offset, "text_fragment": text[offset:end],
                "next_offset": end if end < len(text) else None}

    def start(self, project: str | None) -> dict:
        warnings: set[str] = set()
        if project is None:
            root = self.workspace.input_dir
            local = self.local_entries(root, warnings)
            attached = list(self.attachments.iterdir()) if self.attachments.is_dir() else []
            names = {path.name for path in (*local, *attached) if path.is_dir() and not path.is_symlink()}
            projects = [name for name in sorted(names) if PROJECT.fullmatch(name) and name.strip() == name
                        and self.files(root / name, warnings)]
            missing, _ = checklist(Package(), {})
            return {"ok": True, "projects": projects, "ready_to_import": False, "missing_documents": missing,
                    "next_tool": "start_patent", "message": "Назовите проект и прикрепите исходники или выберите существующий проект.",
                    "warnings": sorted(warnings), **workflow_plan()}
        package, _, missing, _, inventory, detected = self.inputs(project, warnings)
        ready = not any(item["stage"] == "draft" for item in missing)
        missing_codes = {item["code"] for item in missing if item["stage"] == "draft"}
        next_tool = ("import_patent_sources" if ready else "attach_patent_files" if not inventory else
                     "set_patent_sources" if {"structures", "measurements", "synthesis"} & missing_codes else
                     "inspect_patent_measurements" if not package.assays else
                     "set_patent_assay" if any(code.startswith("protocol:") for code in missing_codes) else
                     "set_patent_filing" if "drawings" in missing_codes else "set_patent_details")
        return {"ok": True, "project": project, "files": inventory, "detected_sources": detected,
                "draft_review": self.draft_review(project)["review"],
                "selected_sources": {key: getattr(package, key) for key in ("structures", "measurements", "synthesis")},
                "assays": {key: item.model_dump() for key, item in package.assays.items()},
                "missing_documents": missing, "ready_to_import": ready,
                "next_tool": next_tool, "review_tool": "build_patent_review_draft" if inventory else None,
                "warnings": sorted(warnings), **({} if inventory else {
                    "message": "Прикрепите структуры, таблицы измерений и лабораторные документы. Можно начать с тех файлов, которые уже есть."}),
                **workflow_plan()}

    def inspect(self, project: str, file: str):
        folder = self.folder(project)
        item = self.files(folder).get(file)
        if item is None or SOURCE_TYPES[item[0].suffix.lower()] != "measurements":
            raise ValueError("Выберите таблицу из списка файлов проекта.")
        path = item[0]
        if path.stat().st_size > MAX_FILE:
            raise ValueError("Размер таблицы превышает 10 МиБ.")
        try:
            records = TableParser(keep_unlabelled=True).parse(path)
        except Exception as error:
            raise ValueError("Не удалось прочитать таблицу измерений.") from error
        sheets = defaultdict(dict)
        for row in records:
            for column, value in row.raw_values.items():
                item = sheets[row.source.sheet].setdefault(column, {"column": column, "numeric": False, "examples": []})
                item["numeric"] |= column in row.numeric_results
                if len(item["examples"]) < 3 and str(value).strip():
                    item["examples"].append(str(value)[:100])
        return {"ok": bool(sheets), "file": file,
                "sheets": [{"name": sheet, "columns": list(columns.values())} for sheet, columns in sheets.items()],
                **({} if sheets else {"message": "Не найдены данные: проверьте колонку с идентификаторами образцов."})}

    def import_package(self, project: str) -> dict:
        package, folder, missing, sources, _, _ = self.inputs(project)
        if any(item["stage"] == "draft" for item in missing):
            return {"ok": False, "code": "incomplete_package", "missing_documents": missing,
                    "review_tool": "build_patent_review_draft"}
        if len({assay.name for assay in package.assays.values()}) != len(package.assays):
            raise ValueError("Укажите разные названия для разных анализов.")
        if any(key != key.strip().lower() or not key for key in package.assays):
            raise ValueError("Ключи assays — непустые названия колонок в нижнем регистре.")
        hashes = {}
        drawings = {}
        files = {}
        total = 0
        with TemporaryDirectory() as temporary_dir:
            for index, (name, source) in enumerate(sources.items()):
                data = bounded_read(source)
                total += len(data)
                if total > MAX_PACKAGE:
                    raise ValueError("Пакет превышает 50 МиБ.")
                hashes[name] = hashlib.sha256(data).hexdigest()
                local = Path(temporary_dir) / f"source-{index}{source.suffix.lower()}"
                local.write_bytes(data)
                files[name] = local
                if name in package.filing.drawings:
                    try:
                        with Image.open(io.BytesIO(data)) as image:
                            if image.format != "PNG" or image.width * image.height > 16_000_000:
                                raise ValueError("Нужен PNG размером не более 16 Мп.")
                            rgb = image.convert("RGB")
                            red, green, blue = rgb.split()
                            if ImageChops.difference(red, green).getbbox() or ImageChops.difference(red, blue).getbbox():
                                raise ValueError("Листы чертежей должны быть чёрно-белыми.")
                    except (ValueError, OSError, Image.DecompressionBombError) as error:
                        missing.append(dict(code="drawings", document=str(error), stage="draft",
                                            path=name, status="invalid_content"))
                    drawings[name] = data
            compounds, records, protocols, diagnostics = self.parse(package, files)
        missing.extend(diagnostics)
        if any(item["stage"] == "draft" for item in missing):
            return {"ok": False, "code": "unusable_sources", "missing_documents": missing}
        snapshot = dict(package=package.model_dump(mode="json"), source_folder=folder.name, source_hashes=hashes,
                        compounds=compounds, records=records, protocols=protocols)
        version = digest(snapshot)
        if drawings:
            assets = self.assets(project, version)
            assets.mkdir(parents=True, exist_ok=True)
            for index, name in enumerate(package.filing.drawings, 1):
                (assets / f"drawing-{index}.png").write_bytes(drawings[name])
        with self.workspace.connect() as db:
            db.execute("INSERT OR IGNORE INTO patent_packages VALUES (?, ?, ?)", (project, version, encode(snapshot)))
        return {"ok": True, "project": project, "version": version, "compounds": len(compounds),
                "pending": self.review(project, version)["pending"], "missing_documents": missing,
                "next_tool": "review_patent_records"}

    @staticmethod
    def parse(package: Package, files: dict[str, Path]) -> tuple:
        compounds = {}
        records = []
        protocols = {}
        diagnostics = []

        def invalid(code, name, label):
            diagnostics.append(dict(code=code, path=name, document=label, stage="draft", status="invalid_content"))

        def parsed(parser, name, kind):
            try:
                result = parser.parse(files[name])
            except Exception as error:
                detail = str(error) if type(error) is ValueError and str(error).startswith("Invalid SDF record ") else type(error).__name__
                invalid(kind, name, f"Не удалось прочитать исходник ({detail}).")
                return []
            if not result:
                invalid(kind, name, "В файле нет распознаваемых записей.")
            return result

        for name in dict.fromkeys(package.structures):
            for row in parsed(SDFParser(strict=True), name, "structures"):
                item = compounds.setdefault(row.smiles, dict(id=f"Compound {len(compounds) + 1}",
                    smiles=row.smiles, mol_weight=row.mol_weight, aliases=[], sources=[]))
                item["aliases"] = list(dict.fromkeys(item["aliases"] + row.internal_codes))
                item["sources"].extend({**source.model_dump(), "path": name} for source in row.sources)
        if len(compounds) > 100:
            raise ValueError("MVP поддерживает до 100 уникальных структур на версию.")
        by_alias = defaultdict(set)
        for item in compounds.values():
            for alias in item["aliases"]:
                by_alias[normalize_code(alias)].add(item["id"])

        def add(kind, name, row, payload, forced=False):
            known = sorted(set().union(*(by_alias[normalize_code(code)] for code in row.internal_codes)))
            records.append(dict(id=f"R{len(records) + 1}", kind=kind, codes=row.internal_codes,
                                candidates=known, automatic=known[0] if len(known) == 1 and not forced else None,
                                source={**row.source.model_dump(), "path": name}, **payload))
            if len(records) > MAX_RECORDS:
                raise ValueError("MVP поддерживает до 3000 записей на версию.")

        observed = set()
        for name in dict.fromkeys(package.measurements):
            for row in parsed(TableParser(keep_unlabelled=True), name, "measurements"):
                measurements = []
                problems = []
                for column in sorted(package.assays.keys() & row.raw_values.keys()):
                    raw = str(row.raw_values[column]).strip()
                    if raw.casefold() in {"", "na", "n/a", "nd", "—", "-"}:
                        continue
                    value = row.numeric_results.get(column)
                    if value is None or value < 0 or raw.endswith("%") and package.assays[column].unit != "%":
                        problems.append(f"Проверьте значение в колонке {column}: {raw}")
                        continue
                    normalized = NUMBER.fullmatch(raw.replace("−", "-"))[1].replace(",", ".")
                    measurements.append(dict(column=column, raw=raw, value=normalized,
                                             cell=f"{get_column_letter(row.columns[column])}{row.source.position}",
                                             operator=row.operators.get(column, "=")))
                    observed.add(column)
                if measurements or problems:
                    add("measurement", name, row, dict(measurements=measurements, problems=problems), bool(problems))
        for column in package.assays.keys() - observed:
            invalid(f"assay_results:{column}", None, f"Таблица с читаемыми значениями в колонке {column}.")
        for name in dict.fromkeys(package.synthesis):
            for row in parsed(TextParser("synthesis"), name, "synthesis"):
                first, _, rest = row.text.partition("\n")
                # Strip only an identifier-only heading. Preserve any content on the same line.
                text = (rest if row.internal_codes and re.fullmatch(
                    r"\s*(?:(?:compound|example|соединение|пример)\s*(?:no\.?\s*|№\s*)?)?"
                    r"(?:[A-Za-z]{1,3}[- ]?)?\d+[:.)]?\s*", first, re.I) else row.text)
                if not text.strip():
                    invalid("synthesis", name, f"Нет текста примера в позиции {row.source.position}.")
                    continue
                add("synthesis", name, row, dict(text=text, original_text=row.text, problems=[]))
        for column, assay in package.assays.items():
            protocols[column] = [dict(text=row.text, source={**row.source.model_dump(), "path": assay.protocol})
                                 for row in parsed(TextParser("bio_protocol"), assay.protocol, f"protocol:{column}")]
        return list(compounds.values()), records, protocols, diagnostics

    def snapshot(self, project, version):
        with self.workspace.connect() as db:
            row = db.execute("SELECT snapshot FROM patent_packages WHERE project=? AND version=?",
                             (project, version)).fetchone()
        if row is None:
            raise ValueError("Версия пакета не найдена в этом проекте.")
        return json.loads(row["snapshot"])

    def assets(self, project, version):
        return self.artifacts / project / version

    def review(self, project, version):
        snapshot = self.snapshot(project, version)
        with self.workspace.connect() as db:
            saved = {row["record"]: json.loads(row["decision"]) for row in db.execute(
                "SELECT record, decision FROM patent_resolutions WHERE project=? AND version=?", (project, version))}
        records = [{**item, "resolution": saved.get(item["id"]) or (
            {"compound": item["automatic"], "reason": "unique_identifier"} if item["automatic"] else None)}
            for item in snapshot["records"]]
        return {"ok": True, "project": project, "version": version, "records": records,
                "compounds": snapshot["compounds"], "pending": [item["id"] for item in records if not item["resolution"]]}

    def resolve(self, project, version, record, compound, reason):
        review = self.review(project, version)
        entry = next((item for item in review["records"] if item["id"] == record), None)
        if entry is None or entry["automatic"]:
            raise ValueError("Запись не найдена или имеет однозначную автоматическую связь.")
        if not reason.strip() or len(reason) > 1000:
            raise ValueError("Укажите основание выбора или причину исключения (до 1000 символов).")
        allowed = entry["candidates"] or [item["id"] for item in review["compounds"]]
        if compound is not None and (compound not in allowed or entry["problems"]):
            raise ValueError("Выберите допустимый образец. Запись с некорректным числом можно исключить или исправить в исходнике.")
        decision = dict(compound=compound, reason=reason.strip())
        with self.workspace.connect() as db:
            key = (project, version, record)
            db.execute("INSERT OR IGNORE INTO patent_resolutions VALUES (?, ?, ?, ?)", (*key, encode(decision)))
            existing = db.execute("SELECT decision FROM patent_resolutions WHERE project=? AND version=? AND record=?",
                                  key).fetchone()
            if json.loads(existing["decision"]) != decision:
                raise ValueError("Для этой версии решение уже зафиксировано; повторите импорт исправленного пакета.")
        return {"ok": True, "record": record, "resolution": decision, "pending": self.review(project, version)["pending"]}

    def compare(self, project, version):
        snapshot = self.snapshot(project, version)
        if snapshot.get("provisional"):
            return {"ok": True, "variants": [], "warning": "Объём Маркуша нельзя определить по неподтверждённым структурам."}
        if candidate := self.options(project, version).get("markush"):
            return {**candidate["comparison"], "core_url": candidate["core_url"]}
        exact = dict(scope_level="Exact", coverage=100.0, covered_compounds=[item["id"] for item in snapshot["compounds"]],
                     description="Перечень наблюдавшихся структур без расширения.")
        records = [CompoundRecord(internal_codes=item["aliases"], smiles=item["smiles"], mol_weight=item["mol_weight"],
                                  mol_object=Chem.MolFromSmiles(item["smiles"])) for item in snapshot["compounds"]]
        if len(records) < 2:
            return {"ok": True, "variants": [exact]}
        try:
            with TemporaryDirectory() as directory:
                report = MarkushBuilder().build(number_compounds(records), output_dir=directory, render_png=True)
                core = Path(report["core_png_path"]).read_bytes()
                target = self.workspace.export_dir / project / version / "markush_core.svg"
                with self.workspace.temporary_file(target) as temporary:
                    temporary.write_bytes(Path(report["core_svg_path"]).read_bytes())
        except (ValueError, TimeoutError, RuntimeError) as error:
            return {"ok": True, "variants": [exact], "warning": str(error)}
        comparison = {"ok": True, "variants": [exact, *report["variants"]], "core_smarts": report["core_smarts"],
                      "warning": "Покрытие — структурное, варианты Medium и Broad могут включать непроверенные структуры."}
        core_url = target.relative_to(self.workspace.export_dir).as_posix()
        self.set_option(project, version, "markush", dict(comparison=comparison, core_url=core_url,
                                                          core_png=base64.b64encode(core).decode("ascii")))
        return {**comparison, "core_url": core_url}

    def set_option(self, project, version, name, value):
        with self.workspace.connect() as db:
            db.execute("INSERT OR REPLACE INTO patent_options VALUES (?, ?, ?, ?)", (project, version, name, encode(value)))

    def set_markush_preference(self, project, version, required):
        self.snapshot(project, version)
        with self.workspace.connect() as db:
            db.execute("INSERT OR REPLACE INTO patent_options VALUES (?, ?, ?, ?)",
                       (project, version, "markush_required", encode(required)))
            db.execute("DELETE FROM patent_options WHERE project=? AND version=? AND name='scope'", (project, version))
        return {"ok": True, "required": required,
                "next_tool": "compare_markush_variants" if required else "build_patent_draft"}

    def select(self, project, version, variant, reason):
        if variant == "Exact" and self.options(project, version).get("markush_required") is True:
            raise ValueError("Exact — перечень структур без Маркуша. Выберите вариант с формулой или измените ответ.")
        if not reason.strip() or len(reason) > 1000:
            raise ValueError("Укажите основание выбора объёма притязаний (до 1000 символов).")
        if variant not in {item["scope_level"] for item in self.compare(project, version)["variants"]}:
            raise ValueError("Вариант недоступен для этой версии.")
        self.set_option(project, version, "scope", dict(variant=variant, reason=reason.strip()))
        return {"ok": True, "variant": variant, "requires_expert_claims": variant in {"Medium", "Broad"}}

    def set_rules(self, project, version, rules: dict[str, ActivityRule]):
        package = Package.model_validate(self.snapshot(project, version)["package"])
        for name, rule in rules.items():
            if name not in package.assays:
                raise ValueError(f"Для столбца «{name}» не указан анализ.")
            rule.check_for(package.assays[name].unit)
        self.set_option(project, version, "activity", {name: rule.model_dump(mode="json") for name, rule in rules.items()})
        return {"ok": True, "rules": list(rules)}

    def options(self, project, version):
        with self.workspace.connect() as db:
            return {row["name"]: json.loads(row["value"]) for row in db.execute(
                "SELECT name, value FROM patent_options WHERE project=? AND version=?", (project, version))}

    def store_draft(self, project, version, payload):
        draft = digest(payload)
        with self.workspace.connect() as db:
            db.execute("INSERT OR IGNORE INTO patent_drafts VALUES (?, ?, ?, ?)", (project, version, draft, encode(payload)))
        return {"ok": True, "project": project, "version": version, "draft": draft}

    def build(self, project, version, expert_claims=None, schemes=()):
        snapshot = self.snapshot(project, version)
        if snapshot.get("provisional"):
            raise ValueError("Для подтверждённой формулы импортируйте проверенные исходники отдельной версией.")
        review = self.review(project, version)
        if review["pending"]:
            return {"ok": False, "code": "pending_review", "pending": review["pending"], "missing_documents": []}
        package = Package.model_validate(snapshot["package"])
        options = self.options(project, version)
        scope = options.get("scope")
        if options.get("markush_required") is False:
            options.pop("markush", None)
            scope = options["scope"] = dict(variant="Exact", reason="Пользователь не запросил формулу Маркуша.")
        if not scope:
            return {"ok": False, "code": "scope_not_selected", "next_tool": "select_markush_variant"}
        if scope["variant"] in {"Medium", "Broad"} and not (expert_claims and expert_claims.strip()):
            return {"ok": False, "code": "expert_claims_required", "missing_documents": [
                dict(code="expert_claims", document="Согласованные пункты формулы для расширенного варианта",
                     stage="draft", path=None, status="missing")]}
        chosen = [row for row in review["records"] if row["resolution"]["compound"]]
        missing = []
        if not any(row["kind"] == "synthesis" for row in chosen):
            missing.append(dict(code="confirmed_synthesis", document="Подтверждённый экспериментальный пример", stage="draft"))
        observed = {item["column"] for row in chosen for item in row.get("measurements", [])}
        for column in package.assays.keys() - observed:
            missing.append(dict(code=f"confirmed_results:{column}", document=f"Подтверждённые данные: {column}", stage="draft"))
        if missing:
            return {"ok": False, "code": "missing_evidence", "missing_documents": [
                dict(item, status="missing", path=None) for item in missing]}
        sections, figures = make_sections(package, snapshot, chosen, options, expert_claims)
        prepared_schemes = self.add_schemes(sections, figures, schemes, snapshot["source_hashes"])
        payload = dict(sections=sections, figures=figures, schemes=prepared_schemes, scope=scope, options=options, records=review["records"])
        return {**self.store_draft(project, version, payload), "next_tool": "validate_patent_draft",
                "draft_review": self.draft_review(project)["review"]}

    def build_review(self, project, sections, structures: list[ReviewStructure], schemes: list[ReviewScheme]):
        package, _, missing, _, inventory, _ = self.inputs(project)
        if not inventory:
            raise ValueError("Добавьте исходники проекта перед сборкой черновика для ревью.")
        if set(sections) != set(SECTIONS) - {"claims"} or any(len(text) > 500_000 for text in sections.values()):
            raise ValueError("Передайте все разделы описания и реферат без claims; до 500 000 символов на раздел.")
        files = self.files(self.folder(project))
        for entry in structures:
            if entry.source not in files:
                raise ValueError(f"Источник не найден в проекте: {entry.source}.")
            if not english_single_line(entry.locator):
                raise ValueError("Для иллюстраций нужны непустые однострочные английские подписи и ссылки.")
        compounds = []
        figures = {}
        structure_lines = []
        labels = set()
        for index, item in enumerate(structures, 1):
            mol = Chem.MolFromSmiles(item.smiles)
            if mol is None or not 1 <= mol.GetNumAtoms() <= 250 or item.label.casefold() in labels:
                raise ValueError(f"Проверьте SMILES и уникальность метки {item.label}.")
            labels.add(item.label.casefold())
            smiles = Chem.MolToSmiles(mol, isomericSmiles=True)
            formula = rdMolDescriptors.CalcMolFormula(mol)
            name = f"formula-{index}.png"
            figures[name] = smiles
            compounds.append(dict(id=item.label, smiles=smiles, molecular_formula=formula,
                                  status="provisional", sources=[dict(path=item.source, position=item.locator)]))
            structure_lines.extend([f"![Formula ({index}). Intended structure {item.label}; identity unverified.]({name})",
                                    f"Calculated molecular formula: {formula}. Source: {printable_source(item.source)}, {item.locator}."])
        sections = dict(sections, claims=f"## CLAIMS\n\n{OPEN_CLAIMS}")
        if structure_lines:
            sections["detailed_description"] += "\n\n### Intended structures\n" + "\n".join(structure_lines)
        by_name = self.add_schemes(sections, figures, schemes, files)
        validation = validate_sections(sections, set(figures), open_claims_note=OPEN_CLAIMS)
        if not validation["ok"]:
            return validation
        hashes = {}
        total = 0
        for entry in inventory:
            name = entry["name"]
            data = bounded_read(files[name][0])
            total += len(data)
            if total > MAX_PACKAGE:
                raise ValueError("Пакет превышает 50 МиБ.")
            hashes[name] = hashlib.sha256(data).hexdigest()
        snapshot = dict(package=package.model_dump(mode="json"), source_folder=project, source_hashes=hashes,
                        compounds=compounds, records=[], protocols={}, provisional=True, missing_documents=missing)
        version = digest(snapshot)
        with self.workspace.connect() as db:
            db.execute("INSERT OR IGNORE INTO patent_packages VALUES (?, ?, ?)", (project, version, encode(snapshot)))
        payload = dict(sections=sections, figures=figures, schemes=by_name, scope=None, options={}, records=[],
                       draft_review=self.draft_review(project)["review"])
        return {**self.store_draft(project, version, payload), "next_tool": "validate_patent_draft",
                "provisional": True, "figures": list(figures), "missing_documents": missing}

    @staticmethod
    def add_schemes(sections, figures, schemes, sources):
        by_name = {}
        scheme_lines = []
        for index, item in enumerate(schemes, 1):
            if item.source not in sources:
                raise ValueError(f"Источник схемы не найден: {item.source}.")
            if not all(map(english_single_line, (item.title, item.locator, *item.steps))):
                raise ValueError("Для схемы нужны однострочные английские подписи и ссылки.")
            if item.reaction_smiles:
                try:
                    reaction = rdChemReactions.ReactionFromSmarts(item.reaction_smiles, useSmiles=True)
                    if not reaction.GetNumReactantTemplates() or not reaction.GetNumProductTemplates():
                        raise ValueError
                    rdChemReactions.SanitizeRxnAsMols(reaction)
                except (ValueError, RuntimeError, AttributeError) as error:
                    raise ValueError(f"Некорректный reaction SMILES для схемы {index}.") from error
            elif not 2 <= len(item.steps) <= 8:
                raise ValueError("Для блок-схемы укажите от двух до восьми документированных этапов.")
            if any(len(step) > 130 for step in item.steps):
                raise ValueError("Подпись этапа схемы должна быть не длиннее 130 символов.")
            name = f"scheme-{index}.png"
            figures[name] = None
            by_name[name] = item.model_dump()
            title = item.title.replace("]", ")")
            scheme_lines.extend([f"![Scheme {index}. {title}]({name})",
                                 f"Source: {printable_source(item.source)}, {item.locator}."])
        if scheme_lines:
            sections["detailed_description"] += "\n\n### Preparation schemes\n" + "\n".join(scheme_lines)
        return by_name

    def get_draft(self, project, version, draft):
        self.snapshot(project, version)
        with self.workspace.connect() as db:
            row = db.execute("SELECT payload FROM patent_drafts WHERE project=? AND version=? AND draft=?",
                             (project, version, draft)).fetchone()
        if row is None:
            raise ValueError("Ревизия черновика не найдена.")
        return json.loads(row["payload"])

    def save(self, project, version, draft, sections):
        payload = self.get_draft(project, version, draft)
        if not sections or any(key not in SECTIONS or len(value) > 500_000 for key, value in sections.items()):
            raise ValueError("Укажите существующие разделы, до 500 000 символов на раздел.")
        if self.snapshot(project, version).get("provisional") and "claims" in sections:
            raise ValueError("В предварительном режиме объём притязаний остаётся открытым.")
        payload["sections"].update(sections)
        return self.store_draft(project, version, payload)

    def validate(self, project, version, draft):
        snapshot = self.snapshot(project, version)
        payload = self.get_draft(project, version, draft)
        provisional = snapshot.get("provisional", False)
        result = validate_sections(payload["sections"], set(payload["figures"]),
                                   open_claims_note=OPEN_CLAIMS if provisional else None)
        if provisional:
            referenced = {name for text in payload["sections"].values() for name in re.findall(
                r"(?m)^!\[[^\]\n]+\]\(([A-Za-z0-9_-]+\.png)\)$", text)}
            if set(payload["figures"]) - referenced:
                result["errors"].append("В черновике не размещены все сформированные иллюстрации.")
        package = Package.model_validate(snapshot["package"])
        cover_text = [package.title, *package.applicants, *package.inventors, package.filing.priority_details or "",
                      package.filing.representative or ""]
        if CYRILLIC.search(" ".join(cover_text)):
            result["errors"].append("Для титула нужны английские реквизиты или утверждённая транслитерация.")
        if any(INVALID_XML.search(value) for value in cover_text):
            result["errors"].append("В реквизитах титула есть управляющие символы.")
        for key, text in payload["sections"].items():
            for is_table, lines in markdown_blocks(text.splitlines()):
                if not is_table:
                    continue
                rows = [_split_row(line) for line in lines]
                columns = len(rows[0])
                if (key == "claims" or len(lines) < 3 or not 2 <= columns <= 8
                        or any(len(row) != columns for row in rows) or any(not line.endswith("|") for line in lines)
                        or not all(re.fullmatch(r":?-{3,}:?", part) for part in rows[1])):
                    result["errors"].append(f"Раздел {key}: некорректная или неподдерживаемая таблица.")
        filing_drawings = [] if provisional else package.filing.drawings
        for index, name in enumerate(filing_drawings, 1):
            path = self.assets(project, version) / f"drawing-{index}.png"
            if not path.is_file() or hashlib.sha256(bounded_read(path)).hexdigest() != snapshot["source_hashes"][name]:
                result["errors"].append(f"Лист чертежей {index} отсутствует или изменён.")
        result["missing_documents"] = snapshot["missing_documents"] if provisional else self.filing_documents(snapshot)
        result["provisional"] = provisional
        result["profile"] = "WIPO PCT draft"
        result["docx_profile"] = "ISO/IEC 29500 OOXML Transitional"
        for index, _ in enumerate(filing_drawings, 1):
            description = payload["sections"].get("detailed_description", "")
            if not re.search(rf"\bFig\.\s+{index}\b", description, re.I):
                result["errors"].append(f"В описании нет ссылки на Fig. {index}.")
        result["ok"] = not result["errors"]
        result["filing_precheck_passed"] = bool(
            result["ok"] and not provisional and not result["missing_documents"])
        result["filing_review_required"] = True
        return result

    def filing_documents(self, snapshot):
        package = Package.model_validate(snapshot["package"])
        root = self.workspace.input_dir
        base = root / snapshot["source_folder"] if "source_folder" in snapshot else (root / snapshot["manifest"]).parent
        missing, _ = checklist(package, {name: item[0] for name, item in self.files(base).items()})
        return [entry for entry in missing if entry["stage"] == "filing"]

    def export(self, project, version, draft, include_sdf=False):
        validation = self.validate(project, version, draft)
        if not validation["ok"]:
            return validation
        snapshot = self.snapshot(project, version)
        package = Package.model_validate(snapshot["package"])
        payload = self.get_draft(project, version, draft)
        target = self.workspace.export_dir / project / version / f"{draft}.docx"
        cover = {"Applicants": "; ".join(package.applicants), "Inventors": "; ".join(package.inventors)}
        for label, value in (("Priority", package.filing.priority_details), ("Representative", package.filing.representative)):
            if value:
                cover[label] = value
        with TemporaryDirectory() as folder:
            figures = {}
            for name, smiles in payload["figures"].items():
                path = Path(folder) / name
                if name in payload.get("schemes", {}):
                    render_scheme(path, payload["schemes"][name])
                    figures[name] = path
                    continue
                if name == "markush-core.png":
                    path.write_bytes(base64.b64decode(payload["options"]["markush"]["core_png"]))
                    figures[name] = path
                    continue
                mol = Chem.MolFromSmiles(smiles)
                draw = Draw.MolDraw2DCairo(720, 480)
                draw.drawOptions().useBWAtomPalette()
                draw.DrawMolecule(mol)
                draw.FinishDrawing()
                path.write_bytes(draw.GetDrawingText())
                figures[name] = path
            drawings = [self.assets(project, version) / f"drawing-{index}.png"
                        for index in range(1, len(package.filing.drawings) + 1) if not validation["provisional"]]
            with self.workspace.temporary_file(target) as temporary:
                export_docx({key: payload["sections"][key] for key in SECTIONS}, None, temporary, figures=figures,
                            title=package.title, pct_cover=cover, drawings=drawings,
                            review_label="PROVISIONAL DRAFT FOR REVIEW — NOT FOR FILING" if validation["provisional"] else None,
                            open_claims_note=OPEN_CLAIMS if validation["provisional"] else None)
        evidence = target.with_suffix(".evidence.json")
        with self.workspace.temporary_file(evidence) as temporary:
            temporary.write_text(json.dumps(dict(project=project, version=version, draft=draft,
                source_folder=snapshot.get("source_folder", str(Path(snapshot.get("manifest", "")).parent)),
                source_hashes=snapshot["source_hashes"], compounds=snapshot["compounds"],
                records=payload["records"], protocols=snapshot["protocols"],
                schemes=payload.get("schemes", {}), draft_review=payload.get("draft_review"),
                options={key: value if key != "markush" else value["comparison"]
                         for key, value in payload["options"].items()},
                validation=validation), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        sdf = None
        if include_sdf and snapshot["compounds"]:
            sdf = target.with_suffix(".provisional.sdf" if validation["provisional"] else ".sdf")
            with self.workspace.temporary_file(sdf) as temporary:
                writer = Chem.SDWriter(str(temporary))
                try:
                    for item in snapshot["compounds"]:
                        mol = Chem.MolFromSmiles(item["smiles"])
                        rdDepictor.Compute2DCoords(mol)
                        mol.SetProp("_Name", item["id"])
                        mol.SetProp("StructureStatus", "PROVISIONAL — IDENTITY UNVERIFIED" if validation["provisional"] else "SOURCE STRUCTURE")
                        mol.SetProp("MolecularFormula", rdMolDescriptors.CalcMolFormula(mol))
                        mol.SetProp("Provenance", encode(item["sources"]))
                        writer.write(mol)
                finally:
                    writer.close()
        return {**validation, "kind": "pct_review_draft", "path": target.relative_to(self.workspace.export_dir).as_posix(),
                "sdf_available": bool(snapshot["compounds"]),
                "sdf_path": sdf.relative_to(self.workspace.export_dir).as_posix() if sdf else None,
                "evidence_path": evidence.relative_to(self.workspace.export_dir).as_posix()}


def make_sections(package, snapshot, chosen, options, expert_claims):
    by_compound = defaultdict(list)
    rules = {key: ActivityRule.model_validate(value) for key, value in options.get("activity", {}).items()}
    for row in chosen:
        by_compound[row["resolution"]["compound"]].append(row)
    figures = {f"formula-{index}.png": item["smiles"] for index, item in enumerate(snapshot["compounds"], 1)}
    formula_lines = [f"![Chemical structure of Compound {index}.]({name})" for index, name in enumerate(figures, 1)]
    description = ["The chemical structures of the disclosed compounds are identified below."]
    for item, line in zip(snapshot["compounds"], formula_lines):
        formula = rdMolDescriptors.CalcMolFormula(Chem.MolFromSmiles(item["smiles"]))
        description.extend([line, f"Calculated molecular formula of {item['id']}: {formula}."])
    variant = options["scope"]["variant"]
    if variant != "Exact" and "markush" in options:
        figures["markush-core.png"] = None
        description.extend([
            "### Common scaffold and observed substitution patterns",
            "![Common scaffold and mapped positions.](markush-core.png)",
            "The common scaffold diagram is read together with the individual chemical structures above. "
            "Only the combinations appearing in the individual structures are recorded as observed.",
        ])
        narrow = next(item for item in options["markush"]["comparison"]["variants"] if item["scope_level"] == "Narrow")
        for compound, combination in narrow["observed_combinations"].items():
            if combination:
                observations = "; ".join(f"{label}: {', '.join(fragments) or 'no substituent'}"
                                         for label, fragments in combination.items())
                description.append(f"Observed fragments for {compound}: {observations}.")
    if package.filing.drawings:
        description.extend(f"Fig. {index} reproduces the corresponding supporting illustration."
                           for index in range(1, len(package.filing.drawings) + 1))
    examples = []
    example_number = 0
    for item in snapshot["compounds"]:
        for row in by_compound[item["id"]]:
            if row["kind"] == "synthesis":
                example_number += 1
                source = row["source"]
                identifiers = ", ".join(row["codes"])
                examples.extend([f"### Example {example_number}. {item['id']}",
                                 f"Source: {source['path']}, position {source['position']}."
                                 + (f" Sample identifiers: {identifiers}." if identifiers else ""),
                                 *text_lines(row["text"])])
    for column, assay in package.assays.items():
        examples.append(f"### {assay.name}")
        for protocol in snapshot["protocols"][column]:
            examples.extend(text_lines(protocol["text"]))
    examples.extend(["Table 1. Recorded measurements. An em dash indicates no reported result.",
                     "| Compound | Assay | Reported result |", "| --- | --- | --- |"])
    for item in snapshot["compounds"]:
        for column, assay in package.assays.items():
            values = []
            for row in by_compound[item["id"]]:
                for observation in row.get("measurements", []):
                    if observation["column"] != column:
                        continue
                    raw = observation["raw"]
                    result = raw if assay.unit == "%" and raw.endswith("%") else f"{raw} {assay.unit}"
                    if rule := rules.get(column):
                        result += f" ({rule.category(observation['value'], assay.unit, observation['operator']) or 'unclassified'})"
                    values.append(result)
            examples.append("| " + " | ".join(map(_markdown_cell, [item["id"], assay.name, "; ".join(values) or "—"])) + " |")
    # For the default scopes, enumerate the actually observed structures rather than treating
    # independent R-group lists as evidence of every possible combination.
    claims = expert_claims or "\n\n".join(
        f"{index}. A compound having the chemical structure shown below.\n{line}"
        for index, line in enumerate(formula_lines, 1))
    abstract = (
        "The disclosure concerns chemical compounds in the technical field described herein. "
        "The compounds are defined by recorded molecular structures. The description identifies individual "
        "members of the series and sets out experimental examples and measurement methods. "
        "The experimental section reports observations for the tested members and identifies where a result "
        "was not reported. " + " ".join(text_lines(package.industrial_applicability))
    )
    content = [text_lines(package.technical_field), text_lines(package.background),
               [f"The disclosure describes {len(formula_lines)} structurally identified chemical compound(s)."], description,
               examples, text_lines(package.industrial_applicability), [claims.removeprefix("## CLAIMS\n").lstrip()],
               [abstract, formula_lines[0]]]
    return {key: f"## {key.replace('_', ' ').upper()}\n\n" + "\n".join(value)
            for key, value in zip(SECTIONS, content)}, figures

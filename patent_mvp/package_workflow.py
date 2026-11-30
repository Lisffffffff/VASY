"""Versioned MCP workflow for a small-molecule dossier."""
import base64
import hashlib
import io
import json
import re
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl.utils import get_column_letter
from PIL import Image, ImageChops
from rdkit import Chem
from rdkit.Chem import Draw

from ingestion import CompoundRecord, SDFParser, TableParser, TextParser
from ingestion.identifiers import normalize_code
from src.export.docx_generator import _split_row, export_docx
from src.export.pct import CYRILLIC, INVALID_XML, SECTIONS, validate_sections
from src.generation.patent_generator import _markdown_cell
from src.markush import MarkushBuilder, number_compounds

from .activity import ActivityRule
from .core import Workspace
from .package_schema import Package, checklist, workflow_plan

MAX_FILE = 10 * 1024 * 1024
MAX_PACKAGE = 50 * 1024 * 1024
MAX_RECORDS = 3000
PROJECT = re.compile(r"[A-Za-z0-9_-]{1,64}")
NUMBER = re.compile(r"(?:[<>]=?|[≤≥=])?\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)\s*%?")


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
        with workspace.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS patent_packages (
                    project TEXT, version TEXT, snapshot TEXT,
                    PRIMARY KEY (project, version)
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

    def manifest(self, project: str | None, filename: str | None):
        if project is not None and not PROJECT.fullmatch(project):
            raise ValueError("ID проекта: 1–64 латинские буквы, цифры, дефисы или подчёркивания.")
        root = self.workspace.input_dir
        name = filename or (f"{project}/package.json" if project else "package.json")
        path = (root / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(root) or path.suffix.lower() != ".json":
            raise ValueError("Укажите относительный путь к JSON-манифесту внутри input/.")
        extra = []
        if not path.is_file():
            package = Package()
            extra.append(dict(code="manifest", document="Манифест проекта", stage="draft",
                              path=name, status="missing"))
        else:
            try:
                content = bounded_read(path)
            except ValueError as error:
                package = Package()
                extra.append(dict(code="manifest", document=str(error), stage="draft",
                                  path=name, status="unreadable"))
            else:
                try:
                    package = Package.model_validate_json(content)
                except ValueError:
                    package = Package()
                    extra.append(dict(code="manifest", document="Исправный JSON-манифест проекта", stage="draft",
                                      path=name, status="invalid"))
        missing, sources = checklist(package, path.parent, root)
        return package, path, extra + missing, sources

    def start(self, project: str | None, filename: str | None) -> dict:
        _, path, missing, _ = self.manifest(project, filename)
        return {"ok": True, "project": project, "manifest": path.relative_to(self.workspace.input_dir).as_posix(),
                "missing_documents": missing, "ready_to_import": not any(x["stage"] == "draft" for x in missing),
                "next_tool": "import_patent_package", **workflow_plan()}

    def import_package(self, project: str, filename: str | None) -> dict:
        package, path, missing, sources = self.manifest(project, filename)
        if any(item["stage"] == "draft" for item in missing):
            return {"ok": False, "code": "incomplete_package", "missing_documents": missing}
        if len({assay.name for assay in package.assays.values()}) != len(package.assays):
            raise ValueError("Имена анализов в манифесте должны быть уникальны.")
        if any(key != key.strip().lower() or not key for key in package.assays):
            raise ValueError("Ключи assays — непустые названия колонок в нижнем регистре.")
        hashes = {}
        drawings = {}
        files = {}
        total = 0
        with TemporaryDirectory() as folder:
            for index, (name, source) in enumerate(sources.items()):
                data = bounded_read(source)
                total += len(data)
                if total > MAX_PACKAGE:
                    raise ValueError("Пакет превышает 50 МиБ.")
                hashes[name] = hashlib.sha256(data).hexdigest()
                local = Path(folder) / f"source-{index}{source.suffix.lower()}"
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
        manifest = path.relative_to(self.workspace.input_dir).as_posix()
        snapshot = dict(package=package.model_dump(mode="json"), manifest=manifest, source_hashes=hashes,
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
                with self.workspace.temporary_docx(target) as temporary:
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

    def select(self, project, version, variant, reason):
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
                raise ValueError(f"Колонка не описана в манифесте: {name}.")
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

    def build(self, project, version, expert_claims=None):
        snapshot = self.snapshot(project, version)
        review = self.review(project, version)
        if review["pending"]:
            return {"ok": False, "code": "pending_review", "pending": review["pending"], "missing_documents": []}
        package = Package.model_validate(snapshot["package"])
        options = self.options(project, version)
        scope = options.get("scope")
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
        payload = dict(sections=sections, figures=figures, scope=scope, options=options, records=review["records"])
        return {**self.store_draft(project, version, payload), "next_tool": "validate_patent_draft"}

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
        payload["sections"].update(sections)
        return self.store_draft(project, version, payload)

    def validate(self, project, version, draft):
        snapshot = self.snapshot(project, version)
        payload = self.get_draft(project, version, draft)
        result = validate_sections(payload["sections"], set(payload["figures"]))
        package = Package.model_validate(snapshot["package"])
        cover_text = [package.title, *package.applicants, *package.inventors, package.filing.priority_details or "",
                      package.filing.representative or ""]
        if CYRILLIC.search(" ".join(cover_text)):
            result["errors"].append("Для титула нужны английские реквизиты или утверждённая транслитерация.")
        if any(INVALID_XML.search(value) for value in cover_text):
            result["errors"].append("В реквизитах титула есть управляющие символы.")
        for key, text in payload["sections"].items():
            lines = [line for line in text.splitlines() if line.startswith("|")]
            if not lines:
                continue
            rows = [_split_row(line) for line in lines]
            columns = len(rows[0])
            if (key == "claims" or len(lines) < 3 or not 2 <= columns <= 8
                    or any(len(row) != columns for row in rows) or any(not line.endswith("|") for line in lines)
                    or not all(re.fullmatch(r":?-{3,}:?", part) for part in rows[1])):
                result["errors"].append(f"Раздел {key}: некорректная или неподдерживаемая таблица.")
        for index, name in enumerate(package.filing.drawings, 1):
            path = self.assets(project, version) / f"drawing-{index}.png"
            if not path.is_file() or hashlib.sha256(bounded_read(path)).hexdigest() != snapshot["source_hashes"][name]:
                result["errors"].append(f"Лист чертежей {index} отсутствует или изменён.")
        result["missing_documents"] = self.filing_documents(snapshot)
        for index, _ in enumerate(package.filing.drawings, 1):
            description = payload["sections"].get("detailed_description", "")
            if not re.search(rf"\bFig\.\s+{index}\b", description, re.I):
                result["errors"].append(f"В описании нет ссылки на Fig. {index}.")
        result["ok"] = not result["errors"]
        return result

    def filing_documents(self, snapshot):
        package = Package.model_validate(snapshot["package"])
        root = self.workspace.input_dir
        missing, _ = checklist(package, (root / snapshot["manifest"]).parent, root)
        return [entry for entry in missing if entry["stage"] == "filing"]

    def export(self, project, version, draft):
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
                        for index in range(1, len(package.filing.drawings) + 1)]
            with self.workspace.temporary_docx(target) as temporary:
                export_docx({key: payload["sections"][key] for key in SECTIONS}, None, temporary, figures=figures,
                            title=package.title, pct_cover=cover, drawings=drawings)
        evidence = target.with_suffix(".evidence.json")
        with self.workspace.temporary_docx(evidence) as temporary:
            temporary.write_text(json.dumps(dict(project=project, version=version, draft=draft,
                manifest=snapshot["manifest"], source_hashes=snapshot["source_hashes"], compounds=snapshot["compounds"],
                records=payload["records"], protocols=snapshot["protocols"],
                options={key: value if key != "markush" else value["comparison"]
                         for key, value in payload["options"].items()},
                validation=validation), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {**validation, "kind": "pct_review_draft", "path": target.relative_to(self.workspace.export_dir).as_posix(),
                "evidence_path": evidence.relative_to(self.workspace.export_dir).as_posix()}


def make_sections(package, snapshot, chosen, options, expert_claims):
    by_compound = defaultdict(list)
    rules = {key: ActivityRule.model_validate(value) for key, value in options.get("activity", {}).items()}
    for row in chosen:
        by_compound[row["resolution"]["compound"]].append(row)
    figures = {f"formula-{index}.png": item["smiles"] for index, item in enumerate(snapshot["compounds"], 1)}
    formula_lines = [f"![Chemical structure of Compound {index}.]({name})" for index, name in enumerate(figures, 1)]
    description = ["The chemical structures of the disclosed compounds are identified below.", *formula_lines]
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
    for item in snapshot["compounds"]:
        for row in by_compound[item["id"]]:
            if row["kind"] == "synthesis":
                examples.extend([f"### Experimental example for {item['id']}", *text_lines(row["text"])])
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

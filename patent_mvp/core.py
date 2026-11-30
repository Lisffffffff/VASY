"""Хранение версий, сверка связей и пробный экспорт."""
import hashlib
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from src.export.docx_generator import export_docx


class Compound(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)


class Example(Compound):
    candidates: list[str] = Field(min_length=2, max_length=10)


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    compounds: list[Compound] = Field(min_length=2, max_length=100)
    examples: list[Example] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_links(self):
        compound_ids = {compound.id for compound in self.compounds}
        example_ids = {example.id for example in self.examples}
        if len(compound_ids) != len(self.compounds) or len(example_ids) != len(self.examples):
            raise ValueError("Идентификаторы записей должны быть уникальны в каждом списке.")
        for example in self.examples:
            candidates = set(example.candidates)
            if len(candidates) != len(example.candidates) or not candidates <= compound_ids:
                raise ValueError("Кандидаты должны ссылаться на разные существующие образцы.")
        for entry in [*self.compounds, *self.examples]:
            if re.search(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]", entry.id + entry.label):
                raise ValueError("Управляющие символы в записях запрещены.")
        return self


class ReviewedDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,119}\.docx$")
    title: str = Field(min_length=1, max_length=200)
    decisions: dict[str, str] = Field(min_length=1)
    sections: dict[str, str]
    figures: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_layout(self):
        required = ("technical_field", "background", "summary", "detailed_description",
                    "examples", "claims", "abstract")
        if tuple(self.sections) != required or any(
            not section.startswith("## ") or len(section.splitlines()) < 2
            for section in self.sections.values()
        ):
            raise ValueError("Нужны все разделы проверенного черновика в установленном порядке.")
        linked = set(re.findall(r"(?m)^!\[[^\]]+\]\(([^)]+)\)$", "\n".join(self.sections.values())))
        if set(self.figures) != linked or len(self.figures) != len(linked) or any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*\.png", figure) for figure in self.figures
        ):
            raise ValueError("Все схемы должны иметь однозначные ссылки на локальные PNG.")
        return self


class Workspace:
    def __init__(self, input_dir: Path, state_dir: Path, export_dir: Path):
        self.input_dir = input_dir.resolve()
        self.export_dir = export_dir
        state_dir.mkdir(parents=True, exist_ok=True)
        self.database = state_dir / "projects.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS imports (
                    project TEXT, version TEXT, filename TEXT, source TEXT,
                    PRIMARY KEY (project, version)
                );
                CREATE TABLE IF NOT EXISTS decisions (
                    project TEXT, version TEXT, example TEXT, compound TEXT,
                    PRIMARY KEY (project, version, example),
                    FOREIGN KEY (project, version) REFERENCES imports(project, version)
                );
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def import_source(self, project: str, filename: str) -> dict:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", project):
            raise ValueError("ID проекта должен содержать 1–64 латинские буквы, цифры, дефисы или подчёркивания.")
        path = (self.input_dir / filename).resolve()
        if not path.is_relative_to(self.input_dir) or path.suffix.lower() != ".json" or not path.is_file():
            raise ValueError("Укажите существующий JSON-файл внутри папки импорта.")
        try:
            with path.open("rb") as file:
                payload = file.read(1_000_001)
            if len(payload) > 1_000_000:
                raise ValueError("Максимальный размер пробного файла — 1 МБ.")
            source = Source.model_validate_json(payload)
        except ValidationError as exc:
            locations = ", ".join(".".join(map(str, issue["loc"])) or "корень" for issue in exc.errors())
            raise ValueError(f"Проверьте формат JSON. Ошибки в полях {locations}.") from exc
        except OSError as exc:
            raise ValueError("Не удалось прочитать исходный файл.") from exc
        filename = path.relative_to(self.input_dir).as_posix()
        version = hashlib.sha256(filename.encode() + b"\0" + payload).hexdigest()
        with self.connect() as db:
            db.execute("INSERT OR IGNORE INTO imports VALUES (?, ?, ?, ?)",
                       (project, version, filename, source.model_dump_json()))
        return {"project": project, "version": version, "source": filename,
                "compounds": len(source.compounds), "pending": len(self.review(project, version)["matches_pending"])}

    def review(self, project: str, version: str) -> dict:
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute(
                "SELECT filename, source FROM imports WHERE project = ? AND version = ?",
                (project, version),
            ).fetchone()
            if row is None:
                raise ValueError("Версия импорта не найдена в этом проекте.")
            decisions = {decision["example"]: decision["compound"] for decision in db.execute(
                "SELECT example, compound FROM decisions WHERE project = ? AND version = ?",
                (project, version),
            )}
        source = Source.model_validate_json(row["source"])
        compounds = {
            entry.id: {**entry.model_dump(), "source_ref": f"{row['filename']}#/compounds/{index}"}
            for index, entry in enumerate(source.compounds)
        }
        matches = [
            {"example": entry.id, "label": entry.label,
             "source_ref": f"{row['filename']}#/examples/{index}",
             "candidates": [compounds[candidate] for candidate in entry.candidates],
             "selected": decisions.get(entry.id)}
            for index, entry in enumerate(source.examples)
        ]
        return {"source": row["filename"], "matches": matches,
                "matches_pending": [match["example"] for match in matches if match["selected"] is None]}

    def decide(self, project: str, version: str, example: str, compound: str) -> dict:
        matches = self.review(project, version)["matches"]
        match = next((entry for entry in matches if entry["example"] == example), None)
        if match is None or compound not in {candidate["id"] for candidate in match["candidates"]}:
            raise ValueError("Укажите пример и одного из его кандидатов по результатам сверки.")
        with self.connect() as db:
            key = (project, version, example)
            db.execute("INSERT OR IGNORE INTO decisions VALUES (?, ?, ?, ?)", (*key, compound))
            saved = db.execute(
                "SELECT compound FROM decisions WHERE project = ? AND version = ? AND example = ?",
                key,
            ).fetchone()["compound"]
            if saved != compound:
                raise ValueError("Для примера в этой версии уже зафиксирован другой выбор.")
        return {"example": example, "selected": saved}

    def export(self, project: str, version: str) -> dict:
        review = self.review(project, version)
        if review["matches_pending"]:
            return {"ok": False, "message": "Подтвердите спорные связи перед экспортом.",
                    "matches_pending": review["matches_pending"]}
        folder = self.input_dir / "reviewed_drafts" / project
        manifest = folder / f"{version}.json"
        if not manifest.is_file():
            return {"ok": False, "code": "reviewed_draft_missing", "project": project, "version": version,
                    "message": "Для этой версии нет проверенного текста заявки. "
                               "Для отчёта о связях используйте export_review_report."}
        if not manifest.resolve().is_relative_to(self.input_dir):
            raise ValueError("Манифест черновика должен находиться в папке импорта.")
        draft = ReviewedDraft.model_validate_json(manifest.read_bytes())
        selections = {match["example"]: match["selected"] for match in review["matches"]}
        if draft.version != version or draft.decisions != selections:
            return {"ok": False, "code": "reviewed_draft_mismatch", "project": project, "version": version,
                    "message": "Черновик подготовлен для другой версии или других подтверждённых связей."}
        figures = {name: (folder / name).resolve() for name in draft.figures}
        if any(not path.is_relative_to(self.input_dir) or not path.is_file() for path in figures.values()):
            return {"ok": False, "code": "reviewed_figure_missing",
                    "message": "Одна из структурных схем проверенного черновика недоступна."}
        target = self.export_dir / project / draft.filename
        with self.temporary_docx(target) as temp_path:
            export_docx(draft.sections, None, temp_path, title=draft.title, figures=figures,
                        review_label="DRAFT FOR REVIEW", number_prose_only=True,
                        font_name="Times New Roman", paragraph_gap=3, line_height_pt=18)
        return {"ok": True, "kind": "reviewed_patent_draft", "version": version,
                "path": target.relative_to(self.export_dir).as_posix()}

    @contextmanager
    def temporary_docx(self, target: Path):
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, suffix=".docx", delete=False) as temporary:
            temp_path = Path(temporary.name)
        try:
            yield temp_path
            temp_path.chmod(0o644)
            temp_path.replace(target)
        finally:
            temp_path.unlink(missing_ok=True)

    def export_review_report(self, project: str, version: str) -> dict:
        review = self.review(project, version)
        if review["matches_pending"]:
            return {"ok": False, "message": "Подтвердите все спорные связи перед экспортом.",
                    "matches_pending": review["matches_pending"]}
        document = Document()
        document.core_properties.language = "en"
        section = document.sections[0]
        section.page_width = Cm(21)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2)
        section.bottom_margin = Cm(3)
        section.footer_distance = Cm(2.2)
        for name in ("Normal", "Title", "Heading 1", "Footer"):
            style = document.styles[name]
            style.font.name = "Times New Roman"
            style.font.size = Pt(13)
            style.font.color.rgb = RGBColor(0, 0, 0)
            style.paragraph_format.line_spacing = 1.5
        document.styles["Title"].font.bold = True
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        page_number = OxmlElement("w:fldSimple")
        page_number.set(qn("w:instr"), "PAGE")
        footer._p.append(page_number)
        title_properties = document.styles["Title"].element.get_or_add_pPr()
        border = title_properties.find(qn("w:pBdr"))
        if border is not None:
            title_properties.remove(border)
        document.add_heading("Compound and Example Records", 0)
        document.add_heading("SUMMARY", 1)
        document.add_paragraph(
            f"[0001] This document records confirmed links between examples and samples for project {project}."
        )
        document.add_heading("DETAILED DESCRIPTION", 1)
        document.add_paragraph(f"[0002] The source file is {review['source']}. JSON pointers identify individual records.")
        document.add_heading("EXAMPLES", 1)
        for number, match in enumerate(review["matches"], start=3):
            selected = next(candidate for candidate in match["candidates"]
                            if candidate["id"] == match["selected"])
            document.add_paragraph(
                f"[{number:04d}] Example {match['example']} ({match['label']}, {match['source_ref']}). "
                f"Confirmed sample {selected['id']} ({selected['label']}, {selected['source_ref']})."
            )
        document.add_heading("CLAIMS", 1).paragraph_format.page_break_before = True
        document.add_paragraph("Compound claims are pending review.")
        document.add_heading("ABSTRACT", 1).paragraph_format.page_break_before = True
        document.add_paragraph("The abstract is pending completion of the description and claims.")
        target = self.export_dir / project / f"{version}_review_report.docx"
        with self.temporary_docx(target) as temp_path:
            document.save(temp_path)
        return {"ok": True, "kind": "review_report", "path": target.relative_to(self.export_dir).as_posix()}

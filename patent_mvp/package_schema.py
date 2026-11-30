"""Input contract and the checklist shown before a project exists."""
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

STRUCTURE_FILES = {".sdf"}
MEASUREMENT_FILES = {".csv", ".xls", ".xlsx", ".xlsm"}
NOTE_FILES = {".txt", ".docx"}
SOURCE_TYPES = {
    **dict.fromkeys(STRUCTURE_FILES, "structures"),
    **dict.fromkeys(MEASUREMENT_FILES, "measurements"),
    **dict.fromkeys(NOTE_FILES, "notes"),
    ".png": "drawings", ".pdf": "filing", ".xml": "filing",
}

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Assay(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=32)
    protocol: str | None = None


class DraftIssue(StrictModel):
    source: str = Field(min_length=1, max_length=1000)
    discrepancy: str = Field(min_length=1, max_length=2000)
    decision: str | None = Field(default=None, min_length=1, max_length=2000)


class DraftReview(StrictModel):
    precision: str | None = Field(default=None, min_length=1, max_length=1000)
    issues: dict[str, DraftIssue] = Field(default_factory=dict, max_length=100)


class ReviewStructure(StrictModel):
    label: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 -]{0,59}$")
    smiles: str = Field(min_length=1, max_length=3000)
    source: str = Field(min_length=1, max_length=200)
    locator: str = Field(min_length=1, max_length=150)


class ReviewScheme(StrictModel):
    title: str = Field(min_length=1, max_length=150)
    source: str = Field(min_length=1, max_length=200)
    locator: str = Field(min_length=1, max_length=150)
    steps: list[str] = Field(default_factory=list, max_length=8)
    reaction_smiles: str | None = Field(default=None, max_length=4000)


ARTIFACT_OFFER = {
    "structural_formulae": "Встроенные 2D-структуры и расчётные молекулярные формулы; для Маркуша — схема каркаса при наличии опоры.",
    "schemes": "Встроенные схемы реакций по структурным исходникам или схемы документированных этапов, если структуры не установлены.",
    "sdf": "Отдельный SDF при необходимости; предполагаемые структуры помечаются и не считаются подтверждёнными исходниками.",
    "claims": "Предложить поддержанные варианты формулы притязаний; не выбирать объём без согласования.",
}


class Filing(StrictModel):
    request: str | None = None
    priority_claimed: bool = False
    priority_details: str | None = None
    priority_document: str | None = None
    drawings_required: bool = False
    drawings: list[str] = Field(default_factory=list, max_length=20)
    representative_appointed: bool = False
    representative: str | None = None
    power_of_attorney: str | None = None
    sequence_listing_required: bool = False
    sequence_listing: str | None = None


class Package(StrictModel):
    title: str = Field(default="", max_length=200)
    applicants: list[str] = Field(default_factory=list, max_length=30)
    inventors: list[str] = Field(default_factory=list, max_length=50)
    technical_field: str = ""
    background: str = ""
    industrial_applicability: str = ""
    structures: list[str] = Field(default_factory=list, max_length=20)
    measurements: list[str] = Field(default_factory=list, max_length=20)
    synthesis: list[str] = Field(default_factory=list, max_length=20)
    assays: dict[str, Assay] = Field(default_factory=dict, max_length=20)
    filing: Filing = Field(default_factory=Filing)


def source_name(name: str) -> bool:
    return (0 < len(name.encode("utf-8", errors="replace")) <= 200 and name == name.strip()
            and not name.startswith((".", "~$")) and not any(char in name for char in '/\\:')
            and all(ord(char) >= 32 and ord(char) != 127 and not 0xD800 <= ord(char) <= 0xDFFF for char in name))


def checklist(package: Package, available: dict[str, Path]) -> tuple[list[dict], dict[str, Path]]:
    documents: list[dict] = []
    sources: dict[str, Path] = {}

    def missing(code, label, *, stage="draft", path=None, status="missing"):
        documents.append(dict(code=code, document=label, stage=stage, path=path, status=status))

    def files(code, label, names, extensions, *, stage="draft"):
        if not names:
            missing(code, label, stage=stage)
        for name in dict.fromkeys(names):
            path = available.get(name)
            if not source_name(name):
                missing(code, label, stage=stage, path=name, status="invalid_path")
            elif Path(name).suffix.lower() not in extensions:
                missing(code, label, stage=stage, path=name, status="invalid_format")
            elif path is None or not path.is_file() or not path.stat().st_size:
                missing(code, label, stage=stage, path=name)
            elif stage == "draft":
                sources[name] = path

    for field, label in {
        "title": "Английское название изобретения",
        "applicants": "Сведения о заявителях",
        "inventors": "Сведения об изобретателях",
        "technical_field": "Английский текст о технической области",
        "background": "Английский текст об уровне техники",
        "industrial_applicability": "Английский текст о промышленной применимости",
    }.items():
        value = getattr(package, field)
        if not value or isinstance(value, list) and not all(item.strip() for item in value):
            missing(field, label)

    files("structures", "Структуры соединений (SDF)", package.structures, STRUCTURE_FILES)
    files("measurements", "Таблица измерений (XLSX, XLS, XLSM или CSV)", package.measurements,
          MEASUREMENT_FILES)
    files("synthesis", "Англоязычные экспериментальные примеры с идентификаторами (DOCX или TXT)",
          package.synthesis, NOTE_FILES)
    if not package.assays:
        missing("assays", "Сопоставление колонок измерений с анализами и единицами")
        missing("protocols", "Англоязычная методика для каждого анализа (DOCX или TXT)")
    for column, assay in package.assays.items():
        files(f"protocol:{column}", f"Англоязычная методика: {assay.name}",
              [assay.protocol] if assay.protocol else [], NOTE_FILES)

    filing = package.filing
    files("pct_request", "Международное заявление PCT/RO/101 или эквивалент в ePCT",
          [filing.request] if filing.request else [], {".pdf", ".xml"}, stage="filing")
    if filing.drawings_required or filing.drawings:
        files("drawings", "Листы чертежей (чёрно-белые PNG)", filing.drawings, {".png"})
    if filing.priority_claimed:
        if not filing.priority_details:
            missing("priority_details", "Реквизиты приоритета", stage="filing")
        files("priority_document", "Документы о приоритете или подтверждение доступа через DAS",
              [filing.priority_document] if filing.priority_document else [], {".pdf", ".txt"}, stage="filing")
    if filing.representative_appointed:
        if not filing.representative:
            missing("representative", "Сведения о представителе", stage="filing")
        if not filing.power_of_attorney:
            missing("power_of_attorney", "Проверить, требуется ли доверенность у выбранного ведомства",
                    stage="filing", status="check_applicability")
        else:
            files("power_of_attorney", "Доверенность представителя", [filing.power_of_attorney],
                  {".pdf"}, stage="filing")
    if filing.sequence_listing_required:
        files("sequence_listing", "Перечень последовательностей ST.26 XML",
              [filing.sequence_listing] if filing.sequence_listing else [], {".xml"}, stage="filing")
    return documents, sources


STEPS = (
    ("start_patent", "Получить план и список недостающих материалов."),
    ("attach_patent_files, set_patent_details, set_patent_sources, set_patent_assay, import_patent_sources",
     "Прикрепить исходники, уточнить назначение таблиц и методик, затем импортировать материалы."),
    ("read_patent_source, patent_draft_review, review_patent_records, resolve_patent_record",
     "Сверить исходники, спросить о точности и каждом расхождении, сохранить ответы и проверить связи. "
     "При неполных данных подготовить черновик для ревью с явными оговорками."),
    ("compare_markush_variants, select_markush_variant", "Сравнить охват вариантов и подтвердить объём притязаний."),
    ("set_activity_rules", "При необходимости задать категории по анализам; исходные результаты сохраняются."),
    ("build_patent_draft, build_patent_review_draft, save_patent_draft", "Собрать английский черновик с формулами, встроенными схемами и отдельными подробными примерами; при неполном импорте использовать режим ревью."),
    ("validate_patent_draft, export_patent_draft", "Проверить DOCX со встроенными рисунками и предложить отдельный SDF, если есть представимые структуры."),
    (None, "С патентным специалистом проверить текст, комплект подачи и требования принимающего ведомства."),
)


def workflow_plan() -> dict:
    return {
        "artifact_offer": ARTIFACT_OFFER,
        "steps": [{"number": index, "tool": tool, "action": action}
                  for index, (tool, action) in enumerate(STEPS, 1)],
        "plan": "\n".join(f"{index}. {action}" for index, (_, action) in enumerate(STEPS, 1)),
    }

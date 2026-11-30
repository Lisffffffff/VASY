"""Инструменты MCP для локального сценария сверки."""
import os
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .core import Workspace
from .activity import ActivityRule
from .package_schema import workflow_plan
from .package_workflow import PatentPackages

workspace = Workspace(
    Path(os.getenv("PATENT_INPUT", "input")),
    Path(os.getenv("PATENT_STATE", "state")),
    Path(os.getenv("PATENT_EXPORT", "exports")),
)
packages = PatentPackages(workspace)
server = FastMCP(
    "Патентные черновики",
    instructions=("Новый проект начинайте с start_patent. Покажите пользователю plan целиком и список "
                  "missing_documents с этапами draft и filing. Не подтверждайте спорную связь и не "
                  "выбирайте объём притязаний без решения пользователя."),
    host=os.getenv("PATENT_HOST", "127.0.0.1"),
    json_response=True,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"],
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
    ),
)


def respond(fn, *args):
    try:
        return {**workflow_plan(), **fn(*args)}
    except ValueError as error:
        return {**workflow_plan(), "ok": False, "code": "invalid_request", "message": str(error)}


@server.tool()
def start_patent(project: str | None = None, filename: str | None = None) -> dict[str, Any]:
    """Первый вызов: вернуть нумерованный план и список недостающих материалов для черновика и подачи PCT."""
    return respond(packages.start, project, filename)


@server.tool()
def import_patent_package(project: str, filename: str | None = None) -> dict[str, Any]:
    """Проверить и импортировать пакет из input/<project>/package.json или указанного JSON-манифеста."""
    return respond(packages.import_package, project, filename)


@server.tool()
def review_patent_records(project: str, version: str) -> dict[str, Any]:
    """Показать связи, кандидатов, исходные значения и позиции в документах."""
    return respond(packages.review, project, version)


@server.tool()
def resolve_patent_record(project: str, version: str, record: str, compound: str | None, reason: str) -> dict[str, Any]:
    """После явного выбора пользователя зафиксировать Compound N или исключить запись (compound=null) с причиной."""
    return respond(packages.resolve, project, version, record, compound, reason)


@server.tool()
def compare_markush_variants(project: str, version: str) -> dict[str, Any]:
    """Сравнить Exact и доступные варианты Маркуша: покрытие, R-группы и наблюдавшиеся комбинации."""
    return respond(packages.compare, project, version)


@server.tool()
def select_markush_variant(project: str, version: str, variant: Literal["Exact", "Narrow", "Medium", "Broad"],
                           reason: str) -> dict[str, Any]:
    """Зафиксировать выбранный пользователем объём, указав причину."""
    return respond(packages.select, project, version, variant, reason)


@server.tool()
def set_activity_rules(project: str, version: str, rules: dict[str, ActivityRule]) -> dict[str, Any]:
    """Заменить правила категорий по колонкам assays; пустой словарь отключает категории."""
    return respond(packages.set_rules, project, version, rules)


@server.tool()
def build_patent_draft(project: str, version: str, expert_claims: str | None = None) -> dict[str, Any]:
    """Собрать ревизию английского черновика. Для Medium/Broad передать согласованный английский текст формулы."""
    return respond(packages.build, project, version, expert_claims)


@server.tool()
def get_patent_draft_section(project: str, version: str, draft: str, section: str) -> dict[str, Any]:
    """Прочитать один раздел сохранённого черновика и получить список доступных разделов."""
    def get():
        sections = packages.get_draft(project, version, draft)["sections"]
        if section not in sections:
            return {"ok": False, "code": "unknown_section", "sections": list(sections)}
        return {"ok": True, "section": section, "text": sections[section], "sections": list(sections)}
    return respond(get)


@server.tool()
def save_patent_draft(project: str, version: str, draft: str, sections: dict[str, str]) -> dict[str, Any]:
    """Сохранить правки в новой ревизии. Передайте только изменённые разделы с Markdown-заголовками."""
    return respond(packages.save, project, version, draft, sections)


@server.tool()
def validate_patent_draft(project: str, version: str, draft: str) -> dict[str, Any]:
    """Проверить ревизию, вернуть ошибки, правила WIPO и перечень отсутствующих материалов для подачи."""
    return respond(packages.validate, project, version, draft)


@server.tool()
def export_patent_draft(project: str, version: str, draft: str) -> dict[str, Any]:
    """Выгрузить проверенный DOCX и JSON-отчёт о происхождении данных. Результат предназначен для ревью."""
    return respond(packages.export, project, version, draft)


@server.tool()
def import_sources(project: str, filename: str) -> dict[str, Any]:
    """Импортировать пробный JSON из входной папки и получить ID версии."""
    return respond(workspace.import_source, project, filename)


@server.tool()
def review_matches(project: str, version: str) -> dict[str, Any]:
    """Показать кандидатов сопоставления, позиции в источнике и сохранённые решения."""
    return respond(workspace.review, project, version)


@server.tool()
def record_match_decision(project: str, version: str, example: str, compound: str) -> dict[str, Any]:
    """Зафиксировать выбор только после того, как пользователь явно выбрал кандидата."""
    return respond(workspace.decide, project, version, example, compound)


@server.tool()
def export_docx(project: str, version: str) -> dict[str, Any]:
    """Экспортировать проверенный патентный DOCX для конкретной версии и подтверждённых связей."""
    return respond(workspace.export, project, version)


@server.tool()
def export_review_report(project: str, version: str) -> dict[str, Any]:
    """Экспортировать отчёт о сопоставлении образцов и примеров."""
    return respond(workspace.export_review_report, project, version)


if __name__ == "__main__":
    server.run(transport="streamable-http")

"""Инструменты MCP для локального сценария сверки."""
import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .core import Workspace

workspace = Workspace(
    Path(os.getenv("PATENT_INPUT", "input")),
    Path(os.getenv("PATENT_STATE", "state")),
    Path(os.getenv("PATENT_EXPORT", "exports")),
)
server = FastMCP(
    "Патентные черновики",
    host=os.getenv("PATENT_HOST", "127.0.0.1"),
    json_response=True,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"],
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
    ),
)


@server.tool()
def import_sources(project: str, filename: str) -> dict[str, Any]:
    """Импортировать пробный JSON из входной папки и получить ID версии."""
    return workspace.import_source(project, filename)


@server.tool()
def review_matches(project: str, version: str) -> dict[str, Any]:
    """Показать кандидатов сопоставления, позиции в источнике и сохранённые решения."""
    return workspace.review(project, version)


@server.tool()
def record_match_decision(project: str, version: str, example: str, compound: str) -> dict[str, Any]:
    """Зафиксировать выбор только после того, как пользователь явно выбрал кандидата."""
    return workspace.decide(project, version, example, compound)


@server.tool()
def export_docx(project: str, version: str) -> dict[str, Any]:
    """Экспортировать проверенный патентный DOCX для конкретной версии и подтверждённых связей."""
    return workspace.export(project, version)


@server.tool()
def export_review_report(project: str, version: str) -> dict[str, Any]:
    """Экспортировать отчёт о сопоставлении образцов и примеров."""
    return workspace.export_review_report(project, version)


if __name__ == "__main__":
    server.run(transport="streamable-http")

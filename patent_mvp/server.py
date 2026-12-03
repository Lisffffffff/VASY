"""Инструменты MCP для локального сценария сверки."""
import json
import os
from html import escape
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from .core import Workspace
from .activity import ActivityRule
from .package_schema import DraftReview, Filing, ReviewScheme, ReviewStructure, StrictModel, workflow_plan
from .package_workflow import MAX_FILE, PatentPackages
from .upload import UploadPage


SERVER_NAME = "VASY"


class BrowserHelp:
    def __init__(self, app: ASGIApp, path: str):
        self.app = app
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"] == self.path:
            accept = ",".join(Headers(scope=scope).getlist("accept"))
            media_types = {item.split(";", 1)[0].strip().lower() for item in accept.split(",")}
            if "text/html" in media_types and "text/event-stream" not in media_types:
                base_url = os.getenv("PATENT_PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")
                url = base_url + self.path
                config = {
                    "mcpServers": {SERVER_NAME: {"type": "http", "url": url}},
                }
                config_text = escape(json.dumps(config, indent=2))
                response = UploadPage.page(
                    f"<h1>{SERVER_NAME}</h1>"
                    "<h2>Подключение к MCP</h2>"
                    f"<p>Адрес сервера: <code>{escape(url)}</code><br>Транспорт: Streamable HTTP</p>"
                    "<p>Вставьте адрес в настройки MCP вашего ИИ-клиента. "
                    "Если клиент использует формат <code>mcpServers</code>, скопируйте этот JSON:</p>"
                    f"<pre><code>{config_text}</code></pre>"
                    "<p>Чтобы загрузить материалы, попросите ассистента в чате дать ссылку на форму загрузки для вашего проекта.</p>"
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class PatentMCP(FastMCP):
    def streamable_http_app(self):
        app = super().streamable_http_app()
        app.add_middleware(BrowserHelp, path=self.settings.streamable_http_path)
        return app


def configured_workspace() -> Workspace:
    root = Path(os.environ.get("VASY_DATA_DIR", "")).expanduser()
    if not root.is_absolute():
        raise ValueError("Set VASY_DATA_DIR to an existing absolute path outside the application")
    root = root.resolve()
    application = Path(__file__).resolve().parents[1]
    if root.is_relative_to(application) or not root.is_dir():
        raise ValueError("VASY_DATA_DIR must be an existing directory outside the application")
    paths = [root / name for name in ("input", "state", "exports")]
    for path in paths:
        if path.is_symlink():
            raise ValueError(f"Storage directory must not be a symbolic link: {path}")
        path.mkdir(exist_ok=True)
    return Workspace(*paths)


workspace = configured_workspace()
packages = PatentPackages(workspace)
upload_page = UploadPage(packages)
server = PatentMCP(
    SERVER_NAME,
    instructions=("Начните с start_patent. Покажите нумерованный план и список недостающих материалов. "
                  "Предложите прикрепить исходники прямо в чат. Если клиент предоставляет оригиналы вложений, "
                  "передайте их через attach_patent_files. Не просите пользователя вводить Base64 и не "
                  "восстанавливайте файлы из пересказа, OCR или названий. Если клиент не отдаёт оригиналы или "
                  "превышен лимит вызова, дайте ссылку из get_patent_upload_link. После сообщения об окончании "
                  "загрузки обновите start_patent и покажите список принятых файлов. "
                  "Общайтесь как с химиком или биологом: спросите название проекта, какие файлы использовать, "
                  "какой столбец содержит результат, в каких он единицах и где методика. "
                  "Если файлов несколько, попросите уточнить назначение. Сами вызовите нужные инструменты "
                  "для сохранения ответов; не просите вводить код, команды или готовить настройки. "
                  "До написания прочитайте исходники через read_patent_source, даже если пакет неполный. "
                  "Всегда спросите, с какой точностью выводить исходные и расчётные числа и как их округлять. "
                  "Спросите про каждое обнаруженное расхождение, приведите значения и места в источниках. "
                  "Сверяйте коды, названия, формулы, расчётные и измеренные массы, аналитические данные, "
                  "единицы, названия показателей и границы измерений. Не объясняйте расхождение округлением без проверки. "
                  "Сохраните вопросы и согласованные ответы через patent_draft_review, пересмотрите их при смене исходников. "
                  "Не исправляйте исходные данные: отдельно помечайте расчёты и интерпретации. "
                  "Не ждите новых экспериментов: соберите черновик для ревью из доступных материалов, даже если "
                  "полный импорт не проходит. В таком случае покажите ограничения и статус предполагаемых структур. "
                  "Спросите: «Нужно ли включить обобщённую химическую формулу Маркуша?» После импорта сохраните явный ответ "
                  "через set_markush_preference. При ответе да вызовите compare_markush_variants, покажите схему и "
                  "варианты и сохраните выбор пользователя. При ответе нет не формируйте Маркуш. При неполном импорте вызовите "
                  "build_patent_review_draft: передайте полные английские разделы, предполагаемые SMILES со ссылками "
                  "на источники и документированные схемы; при неизвестной структуре промежуточного продукта используйте подпись, "
                  "не придумывайте структуру. Проверьте, что рисунки встроены в DOCX, а не только перечислены. "
                  "На каждый образец дайте свой пример: идентификатор, источник, все записанные условия, выход и "
                  "аналитику (включая сигналы ЯМР), а при отсутствии деталей так и напишите. "
                  "Не подтверждайте спорные связи и не выбирайте объём притязаний без решения пользователя."),
    host=os.getenv("PATENT_HOST", "127.0.0.1"),
    json_response=True,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"],
        allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
    ),
)


@server.custom_route("/upload", methods=["GET", "POST"], include_in_schema=False)
async def upload(request: Request):
    return await upload_page(request)


class ChatAttachment(StrictModel):
    filename: str = Field(min_length=1, max_length=200, description="Исходное имя вложения с расширением")
    content_base64: str = Field(min_length=1, max_length=((MAX_FILE + 2) // 3) * 4,
                               description="Оригинальные байты файла в Base64 без префикса data:; для клиента, не для пользователя")


def respond(fn, *args):
    try:
        return {**workflow_plan(), **fn(*args)}
    except ValueError as error:
        return {**workflow_plan(), "ok": False, "code": "invalid_request", "message": str(error)}


@server.tool()
def start_patent(project: str | None = None) -> dict[str, Any]:
    """Показать нумерованный план, доступные проекты или файлы выбранного проекта и недостающие материалы."""
    return {**respond(packages.start, project), "markush_question": MARKUSH_QUESTION}


@server.tool()
def attach_patent_files(project: str, files: list[ChatAttachment] = Field(min_length=1, max_length=20)) -> dict[str, Any]:
    """Передать оригинальные файлы, прикреплённые к чату. Если клиент не передаёт байты, вызовите get_patent_upload_link."""
    return respond(packages.attach_encoded, project, [(item.filename, item.content_base64) for item in files])


@server.tool()
def get_patent_upload_link(project: str) -> dict[str, Any]:
    """Дать ссылку на форму загрузки материалов, если MCP-клиент не может передать оригиналы вложений."""
    return respond(upload_page.link, project)


@server.tool()
def set_patent_details(project: str, title: str | None = None, applicants: list[str] | None = None,
                       inventors: list[str] | None = None, technical_field: str | None = None,
                       background: str | None = None, industrial_applicability: str | None = None) -> dict[str, Any]:
    """Сохранить английское название, заявителей, изобретателей и полученные от пользователя сведения об изобретении."""
    return respond(packages.setup, project, dict(title=title, applicants=applicants, inventors=inventors,
                   technical_field=technical_field, background=background, industrial_applicability=industrial_applicability))


@server.tool()
def set_patent_sources(project: str, structures: list[str] | None = None,
                       measurements: list[str] | None = None, synthesis: list[str] | None = None) -> dict[str, Any]:
    """Уточнить по названиям файлов проекта, где структуры, таблицы измерений и примеры синтеза."""
    return respond(packages.setup, project, dict(structures=structures, measurements=measurements, synthesis=synthesis))


@server.tool()
def inspect_patent_measurements(project: str, file: str) -> dict[str, Any]:
    """Показать заголовки и примеры значений из выбранной таблицы измерений, чтобы уточнить анализ и единицы."""
    return respond(packages.inspect, project, file)


@server.tool()
def read_patent_source(project: str, file: str, offset: int = Field(default=0, ge=0)) -> dict[str, Any]:
    """Прочитать текстовый исходник или строки таблицы до импорта. Продолжить с next_offset."""
    return respond(packages.read_source, project, file, offset)


@server.tool()
def patent_draft_review(project: str, review: DraftReview | None = None) -> dict[str, Any]:
    """Прочитать или заменить сверку проекта: согласованная точность, расхождения с источниками и решения пользователя. Открытый вопрос: decision=null."""
    return respond(packages.draft_review, project, review)


@server.tool()
def set_patent_assay(project: str, column: str, name: str | None = None, unit: str | None = None,
                     protocol: str | None = None, remove: bool = False) -> dict[str, Any]:
    """Сохранить для столбца название анализа, единицу и имя файла с методикой; remove удаляет ошибочную настройку."""
    return respond(packages.set_assay, project, column, name, unit, protocol, remove)


@server.tool()
def set_patent_filing(project: str, request: str | None = None, priority_claimed: bool | None = None,
                      priority_details: str | None = None, priority_document: str | None = None,
                      drawings_required: bool | None = None, drawings: list[str] | None = None,
                      representative_appointed: bool | None = None, representative: str | None = None,
                      power_of_attorney: str | None = None, sequence_listing_required: bool | None = None,
                      sequence_listing: str | None = None) -> dict[str, Any]:
    """Уточнить применимость и названия дополнительных документов для подачи PCT. Передать только изменённые сведения."""
    fields = {key: value for key, value in locals().items() if key != "project" and value is not None}
    return respond(lambda: packages.setup(project, {"filing": Filing(**fields)}))


@server.tool()
def import_patent_sources(project: str) -> dict[str, Any]:
    """Импортировать файлы выбранного проекта с сохранёнными в диалоге сведениями об исходниках и анализах."""
    return respond(packages.import_package, project)


@server.tool()
def review_patent_records(project: str, version: str) -> dict[str, Any]:
    """Показать связи, кандидатов, исходные значения и позиции в документах."""
    return respond(packages.review, project, version)


@server.tool()
def resolve_patent_record(project: str, version: str, record: str, compound: str | None, reason: str) -> dict[str, Any]:
    """После явного выбора пользователя зафиксировать Compound N или исключить запись (compound=null) с причиной."""
    return respond(packages.resolve, project, version, record, compound, reason)


@server.tool()
def set_markush_preference(project: str, version: str, required: bool) -> dict[str, Any]:
    """Сохранить явный ответ пользователя на вопрос о формуле Маркуша."""
    return respond(packages.set_markush_preference, project, version, required)


MARKUSH_QUESTION = "Нужно ли включить обобщённую химическую формулу Маркуша?"


def with_markush_preference(fn, project, version, *args, require_formula=False):
    required = packages.options(project, version).get("markush_required")
    if required is None:
        return {"ok": False, "code": "markush_preference_required", "question": MARKUSH_QUESTION,
                "next_tool": "set_markush_preference"}
    if require_formula and not required:
        return {"ok": False, "code": "markush_not_requested", "next_tool": "build_patent_draft"}
    return fn(project, version, *args)


@server.tool()
def compare_markush_variants(project: str, version: str) -> dict[str, Any]:
    """Сравнить Exact и доступные варианты Маркуша: покрытие, R-группы и наблюдавшиеся комбинации."""
    return respond(lambda: with_markush_preference(packages.compare, project, version, require_formula=True))


@server.tool()
def select_markush_variant(project: str, version: str, variant: Literal["Exact", "Narrow", "Medium", "Broad"],
                           reason: str) -> dict[str, Any]:
    """Зафиксировать выбранный пользователем объём, указав причину."""
    return respond(lambda: with_markush_preference(packages.select, project, version, variant, reason, require_formula=True))


@server.tool()
def set_activity_rules(project: str, version: str, rules: dict[str, ActivityRule]) -> dict[str, Any]:
    """Заменить правила категорий по колонкам assays; пустой словарь отключает категории."""
    return respond(packages.set_rules, project, version, rules)


@server.tool()
def build_patent_draft(project: str, version: str, expert_claims: str | None = None,
                       schemes: list[ReviewScheme] = Field(default_factory=list, max_length=20)) -> dict[str, Any]:
    """Собрать ревизию английского черновика. Для Medium/Broad передать согласованный английский текст формулы."""
    return respond(with_markush_preference, packages.build, project, version, expert_claims, schemes)


@server.tool()
def build_patent_review_draft(project: str, sections: dict[str, str],
                              structures: list[ReviewStructure] = Field(default_factory=list, max_length=100),
                              schemes: list[ReviewScheme] = Field(default_factory=list, max_length=20),
                              markush_required: bool | None = None) -> dict[str, Any]:
    """Собрать предварительный DOCX-черновик при неполном импорте. Передайте все английские разделы кроме claims, предполагаемые структуры и документированные схемы со ссылками на файлы проекта."""
    if markush_required is None:
        return {"ok": False, "code": "markush_preference_required", "question": MARKUSH_QUESTION}
    result = respond(packages.build_review, project, sections, structures, schemes)
    if result.get("ok") and markush_required:
        result["markush_warning"] = "Маркуш не включён в предварительный черновик: сначала подтвердите структуры и выполните полный импорт."
    return result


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
def export_patent_draft(project: str, version: str, draft: str, include_sdf: bool = False) -> dict[str, Any]:
    """Выгрузить DOCX со встроенными схемами и отчёт JSON. include_sdf выгружает отдельный SDF при наличии структур."""
    return respond(packages.export, project, version, draft, include_sdf)


if __name__ == "__main__":
    server.run(transport="streamable-http")

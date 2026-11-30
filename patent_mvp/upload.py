"""Browser handoff for MCP clients that cannot pass chat attachment bytes."""
import hmac
import os
import secrets
import time
from html import escape
from urllib.parse import urlencode

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse

from .package_schema import SOURCE_TYPES
from .package_workflow import MAX_FILE, MAX_PACKAGE, PatentPackages


class UploadPage:
    def __init__(self, packages: PatentPackages):
        self.packages = packages
        self.secret = secrets.token_bytes(32)

    def signature(self, project: str, expires: int) -> str:
        return hmac.digest(self.secret, f"{project}\n{expires}".encode(), "sha256").hex()

    def link(self, project: str) -> dict:
        self.packages.folder(project)
        expires = int(time.time()) + 15 * 60
        query = urlencode(dict(project=project, expires=expires, token=self.signature(project, expires)))
        base = os.getenv("PATENT_PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")
        return {"ok": True, "upload_url": f"{base}/upload?{query}", "expires_in_minutes": 15,
                "message": "Откройте ссылку, выберите файлы и вернитесь в чат после загрузки."}

    @staticmethod
    def page(body: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Материалы проекта</title>
<style>body{{font:1rem/1.5 system-ui,sans-serif;max-width:38rem;margin:3rem auto;padding:0 1rem;color:#17233c}}
input,button{{font:inherit;margin:.5rem 0 1rem}}button{{padding:.5rem 1rem}}li{{overflow-wrap:anywhere}}</style></head>
<body><main>{body}</main></body></html>""", status_code=status, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
        })

    async def __call__(self, request: Request) -> HTMLResponse:
        project = request.query_params.get("project", "")
        token = request.query_params.get("token", "")
        try:
            self.packages.folder(project)
            expires = int(request.query_params.get("expires", ""))
            valid = (expires >= time.time() and token.isascii()
                     and hmac.compare_digest(token, self.signature(project, expires)))
        except ValueError:
            valid = False
        if not valid:
            return self.page("<h1>Ссылка недействительна</h1><p>Попросите ассистента дать новую ссылку.</p>", 403)
        title = f"<h1>Добавить файлы</h1><p>Проект: <strong>{escape(project)}</strong></p>"
        action = escape(request.url.path + "?" + request.url.query, quote=True)
        extensions = ",".join(sorted(SOURCE_TYPES))
        form = (f'<form method="post" action="{action}" enctype="multipart/form-data">'
                f'<label for="files">Выберите файлы</label><br><input id="files" type="file" name="files" '
                f'accept="{extensions}" multiple required><br><button type="submit">Добавить в проект</button></form>'
                '<p>До 20 файлов за раз, до 10 МиБ на файл. После загрузки вернитесь в чат.</p>')
        if request.method == "GET":
            return self.page(title + form)
        length = request.headers.get("content-length", "")
        if not length.isascii() or not length.isdecimal() or len(length) > 9 or int(length) > MAX_PACKAGE + 1024**2:
            return self.page(title + "<p>Объём загрузки слишком велик.</p>" + form, 413)
        if not request.headers.get("content-type", "").startswith("multipart/form-data;"):
            return self.page(title + "<p>Выберите файлы через форму.</p>" + form, 400)
        try:
            async with request.form(max_files=20, max_fields=0) as fields:
                files = []
                total = 0
                for item in fields.getlist("files"):
                    if not isinstance(item, UploadFile) or not item.filename:
                        raise ValueError("Выберите один или несколько файлов.")
                    data = await item.read(MAX_FILE + 1)
                    total += len(data)
                    if total > MAX_PACKAGE:
                        raise ValueError("Общий размер файлов превышает 50 МиБ.")
                    files.append((item.filename, data))
            result = await run_in_threadpool(self.packages.attach, project, files)
        except (HTTPException, ValueError) as error:
            message = str(error) if isinstance(error, ValueError) else "Не удалось прочитать загрузку. Проверьте число файлов."
            return self.page(title + f'<p role="alert">{escape(message)}</p>' + form, 400)
        names = "".join(f"<li>{escape(item['name'])}</li>" for item in result["received_files"])
        return self.page(title + f"<p>Файлы добавлены:</p><ul>{names}</ul>"
                         "<p>Вернитесь в чат и напишите <strong>«Файлы загружены»</strong>.</p>" + form)

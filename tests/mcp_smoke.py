"""Проверка работающего MCP-сервера без модели и без доступа к его базе."""
import argparse
import asyncio
from uuid import uuid4

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def call(session, name, **arguments):
    response = await session.call_tool(name, arguments)
    if response.isError or response.structuredContent is None:
        raise RuntimeError(f"Ошибка инструмента {name}: {response.content}")
    return response.structuredContent


async def check(url, project, version):
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if version is None:
                imported = await call(session, "import_sources", project=project, filename="demo.json")
                version = imported["version"]
                identifiers = {"project": project, "version": version}
                review = await call(session, "review_matches", **identifiers)
                assert review["matches_pending"] == ["E1"], review
                assert not (await call(session, "export_review_report", **identifiers))["ok"]
                await call(session, "record_match_decision", **identifiers, example="E1", compound="C1")

            identifiers = {"project": project, "version": version}
            review = await call(session, "review_matches", **identifiers)
            assert review["matches"][0]["selected"] == "C1", review
            exported = await call(session, "export_review_report", **identifiers)
            assert exported["ok"], exported
            print(project, version, exported["path"], sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000/mcp")
    parser.add_argument("--project")
    parser.add_argument("--version", help="Только проверить сохранённое решение")
    arguments = parser.parse_args()
    if arguments.version and not arguments.project:
        parser.error("--version требует --project")
    asyncio.run(check(arguments.url, arguments.project or f"smoke-{uuid4().hex[:12]}", arguments.version))

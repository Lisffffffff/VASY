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


async def check_package(url, project, version):
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            start = await call(session, "start_patent", project=project, filename="pct-demo/package.json")
            assert start["ready_to_import"] and [step["number"] for step in start["steps"]] == list(range(1, 9)), start
            assert "pct_request" in {item["code"] for item in start["missing_documents"]}, start
            if version is None:
                imported = await call(session, "import_patent_package", project=project, filename="pct-demo/package.json")
                assert imported["ok"], imported
                version = imported["version"]
                key = dict(project=project, version=version)
                review = await call(session, "review_patent_records", **key)
                assert review["pending"] == ["R4"], review
                blocked = await call(session, "build_patent_draft", **key)
                assert blocked["code"] == "pending_review", blocked
                resolved = await call(session, "resolve_patent_record", **key, record="R4", compound=None,
                                      reason="No verified structure for X99")
                assert resolved["ok"], resolved
                comparison = await call(session, "compare_markush_variants", **key)
                assert "Narrow" in {item["scope_level"] for item in comparison["variants"]}, comparison
                selected = await call(session, "select_markush_variant", **key, variant="Narrow",
                                      reason="Observed structures")
                assert selected["ok"], selected
            key = dict(project=project, version=version)
            review = await call(session, "review_patent_records", **key)
            assert not review["pending"] and review["records"][3]["resolution"]["compound"] is None, review
            draft = await call(session, "build_patent_draft", **key)
            assert draft["ok"], draft
            exported = await call(session, "export_patent_draft", **key, draft=draft["draft"])
            assert exported["ok"] and exported["style_profile"] == "wipo-pct-en-v1", exported
            print(project, version, draft["draft"], exported["path"], exported["evidence_path"], sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000/mcp")
    parser.add_argument("--project")
    parser.add_argument("--version", help="Только проверить сохранённое решение")
    parser.add_argument("--package", action="store_true", help="Пройти полный сценарий с пакетом PCT")
    arguments = parser.parse_args()
    if arguments.version and not arguments.project:
        parser.error("--version требует --project")
    run = check_package if arguments.package else check
    asyncio.run(run(arguments.url, arguments.project or f"smoke-{uuid4().hex[:12]}", arguments.version))

"""Run the built UI against an isolated PostgreSQL schema and a local model stub."""
import json
import os
import re
import socket
import tempfile
import threading
import time
import uuid
from pathlib import Path

import psycopg
import uvicorn
from fastapi import Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

dist = Path(__file__).resolve().parents[1] / "dist"


def exercise(url, backend):
    from backend import document_search, document_wiki

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("TASKLINE_BROWSER_CHROMIUM"))
        page = browser.new_page(base_url=url, locale="ko-KR", viewport={"width": 1366, "height": 768})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        client = page.request
        email = "manager@example.test"
        assert client.post("/api/auth/register", data={
            "email": email, "name": "Manager", "password": uuid.uuid4().hex}).ok
        with backend.connect() as db:
            db.execute("UPDATE users SET is_admin=true WHERE email=%s", (email,))
        # A single Markdown file indexed before AI was enabled, with no worker left running.
        solo = client.post("/api/projects", data={"name": "Markdown"}).json()["id"]
        backend.app.state.solo = solo
        base = f"/api/projects/{solo}"
        assert client.put(base + "/features", data={"documents_enabled": True, "roster_enabled": False}).ok
        upload_result = client.post(base + "/documents", multipart={
            "file": {"name": "프로젝트 개요.md", "mimeType": "text/markdown", "buffer": b"# Project overview"},
            "request_key": uuid.uuid4().hex, "access_level": "developer"})
        assert upload_result.ok
        doc = upload_result.json()
        assert document_search.process_one()
        assert client.put(base + "/ai-settings", data={"document_ai_enabled": True, "wiki_enabled": True}).ok
        page.goto(f"/projects/{solo}")
        page.get_by_role("button", name="프로젝트 설정", exact=True).click(timeout=5000)
        page.get_by_role("button", name="기능관리", exact=True).click(timeout=5000)
        page.get_by_role("button", name="모델 연결 테스트", exact=True).click(timeout=5000)
        expect(page.get_by_text(re.compile(r"^연결 성공 · \d+ ms$"))).to_be_visible()
        page.get_by_role("button", name="도구 호출 테스트", exact=True).click(timeout=5000)
        expect(page.get_by_text(re.compile(r"^도구 호출 성공 · \d+ ms$"))).to_be_visible()
        page.get_by_role("dialog", name="프로젝트 설정").press("Escape")
        page.get_by_role("button", name="문서", exact=True).click()
        tabs = page.get_by_role("navigation", name="문서 보기")
        expect(tabs.locator("button")).to_have_text(["문서함", "위키"])
        tabs.get_by_role("button", name="위키", exact=True).click()
        expect(page.locator(".document-upload")).to_have_count(0)
        pinned = page.locator(".wiki-pages-overview button")
        expect(pinned).to_have_attribute("aria-current", "page")
        page.get_by_role("button", name="제안 생성").click(timeout=5000)
        expect(page.get_by_text("제안 상태: 대기 중", exact=False)).to_be_visible()
        expect(page.get_by_text("AI 제안 검토")).to_be_visible(timeout=20000)
        assert client.get(base + "/wiki").json()["page"]["generation_status"] == "done"

        expect(page.locator(".document-wiki .agent-markdown").first).to_contain_text("한국어 개요")
        # A new version triggers automatic generation in the uploader's language.
        assert client.post(f"{base}/documents/{doc['id']}/versions", headers={"Accept-Language": "ja-JP"},
                           multipart={"file": {"name": "overview.md", "mimeType": "text/markdown",
                                               "buffer": b"# Updated overview"},
                                      "request_key": uuid.uuid4().hex,
                                      "expected_current_version": str(doc["current_version"]["id"])}).ok
        assert document_search.process_one()
        assert document_wiki.process_one()
        assert "日本語の概要" in client.get(base + "/wiki").json()["page"]["suggestion"]

        tabs.get_by_role("button", name="문서함", exact=True).click()
        tabs.get_by_role("button", name="위키", exact=True).click()
        expect(pinned).to_have_count(1)
        expect(pinned).to_contain_text("AI 제안")
        pinned.click()
        expect(page.locator(".document-wiki .agent-markdown").first).to_contain_text("日本語の概要")
        reset = page.get_by_role("button", name="개요 초기화")
        page.once("dialog", lambda dialog: dialog.dismiss())
        reset.click()
        expect(reset).to_be_visible()
        page.once("dialog", lambda dialog: dialog.accept())
        reset.click()
        expect(page.get_by_text("프로젝트 개요를 초기화했습니다.")).to_be_visible()
        expect(reset).to_have_count(0)
        expect(pinned).to_contain_text("미게시")
        expect(page.get_by_role("button", name="제안 생성")).to_be_visible()

        # Search an indexed file, compare retained versions and trace its downstream work.
        tabs.get_by_role("button", name="문서함", exact=True).click()
        expect(page.locator(".document-stats button strong").first).to_have_text("1")
        rows = page.locator(".document-row")
        expect(rows).to_have_count(1)
        page.locator(".document-stats button").filter(has_text="본문 추출 실패").click()
        expect(rows).to_have_count(0)
        page.locator(".document-stats button").filter(has_text="본문 검색 가능").click()
        expect(rows).to_have_count(1)
        names = page.locator(".library-search input")
        names.fill("missing.txt")
        names.press("Enter")
        expect(rows).to_have_count(0)
        names.fill("overview.md")
        names.press("Enter")
        expect(rows).to_have_count(1)
        search = page.locator("form.document-search input")
        search.fill("Updated")
        search.press("Enter")
        page.locator(".knowledge-hits a").first.click(timeout=5000)
        reader = page.locator(".document-reader")
        reader.locator("select").select_option("1")
        expect(reader.locator(".description-markdown h4")).to_have_text("Project overview")
        expect(page.locator(".load-error")).to_have_count(0)
        reader.locator("select").select_option("2")
        expect(reader.locator(".document-text")).to_contain_text("Updated overview")
        # The file preview has a revision but no passage. Explicitly open the
        # indexed text before testing the agent's passage-specific context.
        reader.get_by_role("button", name="추출된 본문 보기").click()
        expect(reader.locator(".document-cited-passage")).to_contain_text("Updated overview")
        actions = page.locator(".document-actions")
        actions.get_by_role("button", name="버전 비교").click(timeout=5000)
        expect(actions.locator(".knowledge-before")).to_contain_text("Project overview")
        expect(actions.locator(".knowledge-after")).to_contain_text("Updated overview")
        actions.get_by_role("button", name="문서에서 만들기").click()
        form = actions.locator(".knowledge-create")
        form.locator("input[name=title]").fill("Follow-up")
        form.locator("button[type=submit]").click()
        expect(form.locator("a")).to_contain_text("Follow-up")
        form.get_by_role("button", name="닫기").click()
        actions.get_by_role("button", name="변경 영향").click()
        expect(actions.locator(".knowledge-panel")).to_contain_text("Follow-up")
        actions.get_by_role("button", name="문서에서 만들기").click()
        form.get_by_role("button", name="위키 초안", exact=True).click()
        form.locator("input[name=title]").fill("Review notes")
        form.locator("textarea").fill("Review document")
        form.locator("button[type=submit]").click()
        expect(form.locator("a")).to_contain_text("Review notes")
        form.get_by_role("button", name="닫기").click()
        actions.get_by_role("button", name="AI에게 질문").click(timeout=5000)
        actions.get_by_role("button", name="태스크 제안").click()
        agent_input = page.locator(".agent-composer textarea")
        expect(agent_input).to_have_value(re.compile(".*revision=2.*"))
        expect(agent_input).to_be_enabled()
        agent_input.press("Enter")
        proposal = page.locator(".agent-proposal")
        expect(proposal).to_contain_text("Agent follow-up", timeout=10000)
        page.once("dialog", lambda dialog: dialog.accept())
        with page.expect_response("**/apply", timeout=10000) as applied:
            proposal.locator("button").first.click()
        assert applied.value.ok, applied.value.text()
        expect(proposal.locator("a")).to_have_attribute("href", f"/projects/{solo}?task={applied.value.json()['id']}")
        actions.get_by_role("button", name="변경 영향").click()
        expect(actions.locator(".knowledge-panel")).to_contain_text("Agent follow-up")
        page.locator(".knowledge-links summary").first.click()
        expect(page.locator(".knowledge-links ul").first).to_contain_text("Follow-up")

        # Explicit UI preferences override the Korean browser locale for automatic generation.
        page.evaluate("localStorage.setItem('taskline.language', 'en')")
        pid = client.post("/api/projects", data={"name": "QA"}).json()["id"]
        backend.app.state.browser_project_id = pid
        path = f"/api/projects/{pid}"
        assert client.put(path + "/features", data={"documents_enabled": True, "roster_enabled": True}).ok
        assert client.put(path + "/ai-settings", data={"document_ai_enabled": True, "wiki_enabled": True}).ok
        page.goto(f"/projects/{pid}")
        page.get_by_role("button", name="Documents", exact=True).click()

        page.locator(".upload-trigger").click()
        page.locator(".document-upload input[name=title]").fill("Discard me")
        page.keyboard.press("Escape")
        expect(page.locator(".upload-dialog")).not_to_be_visible()

        def upload(name):
            page.locator(".upload-trigger").click()
            expect(page.locator(".document-upload input[name=title]")).to_have_value("")
            page.locator(".document-upload input[type=file]").set_input_files({
                "name": name, "mimeType": "text/plain", "buffer": name.encode()})
            with page.expect_response("**/documents") as response:
                page.locator(".document-upload button").last.click()
            expect(page.locator(".upload-dialog")).not_to_be_visible()
            expect(page.locator(".document-detail h3")).to_have_text(name)
            return response.value.json()["id"]

        upload("Planning.txt")
        assert document_search.process_one()
        latest = upload("Release.txt")
        page.locator(".agent-launch").first.click()
        header = page.locator(".agent-panel header")
        expect(header).to_contain_text("Release.txt")
        assert document_search.process_one()
        expect(header).to_contain_text("Searchable", timeout=10000)
        expect(page.locator(".document-layout li").filter(has_text="Release.txt").first).to_contain_text("Searchable")

        # Drop the POST before delivery, then switch views while the client reconciles history.
        page.route("**/api/agent/chat", lambda route: route.abort(), times=1)
        composer = page.locator(".agent-composer textarea")
        composer.fill("Summarize the selected file")
        with page.expect_request("**/api/agent/chat") as first:
            composer.press("Enter")
        original = first.value.post_data_json
        assert original["screen"]["document_id"] == latest and original["screen"]["document_revision"] == 1
        page.get_by_role("button", name="Wiki", exact=True).click()
        expect(page.get_by_text("Sources have changed", exact=False)).to_have_count(0)
        expect(page.get_by_role("button", name="Generate suggestion")).to_be_disabled()
        body = page.locator(".document-wiki textarea")
        body.fill("Keep this draft")
        assert document_wiki.process_one()
        expect(page.get_by_text("Review AI suggestion")).to_be_visible(timeout=10000)
        expect(body).to_have_value("Keep this draft")
        assert backend.app.state.overview_languages == ["Korean", "Japanese", "English"]
        expect(page.get_by_text("Sources have changed", exact=False)).to_have_count(0)
        retry = page.get_by_role("button", name="Retry original request")
        expect(retry).to_be_visible(timeout=16000)
        expect(composer).to_have_value(original["message"])
        with page.expect_request("**/api/agent/chat") as second:
            retry.click()
        assert second.value.post_data_json == original
        expect(page.locator(".agent-sources a")).to_have_text("Release.txt", timeout=10000)
        # A token-only external client should see the same working days without
        # needing the browser's session cookie or knowledge of the REST default.
        token = client.post("/api/auth/token", data={"scope": "read", "allowed_tools": ["monthly_roster"]})
        assert token.ok
        external = pw.request.new_context(base_url=url, extra_http_headers={
            "Authorization": "Bearer " + token.json()["token"]})
        for options in ({}, {"effective": False}):
            rpc = external.post("/api/mcp", data={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "monthly_roster", "arguments": {
                    "project_id": pid, "month": "2026-05-01", **options}}})
            result = rpc.json()["result"]
            assert not result["isError"]
            roster = json.loads(result["content"][0]["text"])
            if options:
                assert roster == []
            else:
                assert len(roster["members"][0]["working_days"]) == 21
        external.dispose()

        # A fresh request and an answer to a follow-up use independent controls.
        composer.fill("Ask for a choice")
        composer.press("Enter")
        clarification = page.locator(".agent-clarification")
        expect(clarification).to_be_visible()
        with page.expect_request("**/api/agent/chat") as answer:
            clarification.get_by_role("button", name="First option").click()
        assert answer.value.post_data_json["answer_to"] > 0
        expect(page.get_by_text("Option accepted", exact=True)).to_be_visible()
        composer.fill("Ask for a choice")
        composer.press("Enter")
        expect(clarification).to_be_visible()
        clarification.get_by_role("button", name="Dismiss question").click()
        expect(clarification).to_have_count(0)
        assert client.get("/api/agent/history", params={"project_id": pid}).json()[-1]["question"] is None
        page.locator(".agent-scope > summary").click()
        expect(page.locator(".agent-scope")).to_contain_text("Available tools")
        page.locator(".agent-scope > summary").click()

        # Verify the real server preserves an allowlist across rotation and discovery.
        page.locator(".account-trigger").click()
        page.locator(".account-menu").get_by_text("API token", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.locator(".token-tool-toggle input")).to_be_checked()
        with page.expect_response("**/api/auth/token") as rotated:
            dialog.get_by_role("button", name="Reissue token").click()
        assert rotated.value.json()["allowed_tools"] == ["monthly_roster"]
        with page.expect_response("**/api/auth/token/test") as discovery:
            dialog.get_by_role("button", name="Test Taskline connection").click()
        assert discovery.value.json() == {"tools": ["monthly_roster"]}
        page.keyboard.press("Escape")

        # A guest must not see even the pinned title. A member sees the publication only.
        overview = client.get(base + "/wiki").json()["page"]
        version = overview["edit_version"] if overview else 0
        assert client.patch(base + "/wiki", data={
            "title": "Reviewed", "body": "Member introduction", "expected_version": version}).ok
        assert client.post(base + "/wiki/publish", data={"expected_version": version + 1}).ok
        reader_page = browser.new_page(base_url=url, locale="en-US")
        reader_email = "reader@example.test"
        assert reader_page.request.post("/api/auth/register", data={
            "email": reader_email, "name": "Reader", "password": uuid.uuid4().hex}).ok
        with backend.connect() as db:
            db.execute("UPDATE projects SET public_intake=true WHERE id=%s", (solo,))
        for member in (False, True):
            if member:
                with backend.connect() as db:
                    db.execute("""INSERT INTO project_members(project_id,user_id,role)
                        SELECT %s,id,'developer' FROM users WHERE email=%s""", (solo, reader_email))
            reader_page.goto(f"/projects/{solo}")
            reader_page.get_by_role("button", name="Documents", exact=True).click()
            views = reader_page.get_by_role("navigation", name="Documents views")
            expect(views.locator("button")).to_have_text(["Library", "Wiki"])
            expect(reader_page.locator(".document-stats")).to_have_count(0)
            expect(reader_page.locator(".upload-trigger")).to_have_count(int(member))
            with reader_page.expect_response("**/wiki/pages") as listing:
                views.get_by_role("button", name="Wiki", exact=True).click()
            assert listing.value.ok
            expect(reader_page.locator(".wiki-pages-overview")).to_have_count(int(member))
            if member:
                expect(reader_page.locator(".document-wiki")).to_contain_text("Member introduction")
                expect(reader_page.locator(".document-wiki textarea")).to_have_count(0)
            else:
                expect(reader_page.locator(".wiki-pages-content")).to_be_empty()
        reader_page.close()

        with backend.connect() as db:
            db.execute("""UPDATE document_jobs SET status='failed', error='processing_interrupted'
                WHERE version_id=(SELECT current_version_id FROM project_documents WHERE id=%s)""", (doc["id"],))
        manager = browser.new_page(base_url=url, locale="ko-KR")
        manager.context.add_cookies(page.context.cookies())
        manager.goto(f"/projects/{solo}")
        manager.get_by_role("button", name="문서", exact=True).click()
        manager.locator(".document-stats button").filter(has_text="본문 추출 실패").click()
        manager.locator(".document-row").click(timeout=5000)
        manager.get_by_role("button", name="처리 재시도").click(timeout=5000)
        expect(manager.locator(".document-stats button").filter(has_text="처리 중").locator("strong")).to_have_text("1")
        expect(manager.locator(".document-row")).to_have_count(0)
        manager.locator(".document-stats button").filter(has_text="본문 검색 가능").click()
        with backend.connect() as db:
            db.execute("""UPDATE document_jobs SET status='ready'
                WHERE version_id=(SELECT current_version_id FROM project_documents WHERE id=%s)""", (doc["id"],))
        expect(manager.locator(".document-row")).to_have_count(1, timeout=10000)
        manager.close()
        image = client.post(path + "/documents", multipart={
            "file": {"name": "preview.png", "mimeType": "image/png",
                     "buffer": page.screenshot(clip={"x": 0, "y": 0, "width": 24, "height": 24})},
            "request_key": uuid.uuid4().hex})
        assert image.ok
        page.goto(f"/projects/{pid}?document={image.json()['id']}")
        expect(page.locator(".document-image-preview img")).to_have_js_property("naturalWidth", 24)
        assert not errors, errors
        browser.close()


def run():
    from backend import app as backend

    api = backend.app
    api.mount("/assets", StaticFiles(directory=dist / "assets"))

    @api.get("/mark.svg", include_in_schema=False)
    def logo():
        return FileResponse(dist / "mark.svg")

    @api.get("/theme.js", include_in_schema=False)
    def theme():
        return FileResponse(dist / "theme.js")

    @api.get("/projects/{project_id}", include_in_schema=False)
    def ui(project_id: int):
        return FileResponse(dist / "index.html")

    api.state.overview_languages = []

    @api.post("/v1/chat/completions", include_in_schema=False)
    async def model(request: Request):
        data = await request.json()
        messages = data["messages"]
        if messages == [{"role": "user", "content": "Reply only with OK."}]:
            assert "tools" not in data
            return {"choices": [{"message": {"content": "OK"}}]}
        if messages == [{"role": "user", "content": "Call the taskline_probe function with value ready."}]:
            tool, = data["tools"]
            assert tool["function"]["name"] == "taskline_probe"
            assert "tool_choice" not in data
            return {"choices": [{"message": {"tool_calls": [{
                "id": "diagnostic", "type": "function", "function": {
                    "name": "taskline_probe", "arguments": json.dumps({"value": "ready"}),
                },
            }]}}]}
        if messages[-1].get("content") == "Ask for a choice":
            message = {"tool_calls": [{"type": "function", "id": "choice", "function": {
                "name": "ask_user", "arguments": json.dumps({"question": "Which option?", "options": ["First option"]})}}]}
        elif messages[-1].get("content") == "First option":
            message = {"content": "Option accepted"}
        elif "tools" not in data:
            prompt = messages[0]["content"]
            language = next(lang for lang in ("Korean", "English", "Japanese") if f"in {lang}" in prompt)
            api.state.overview_languages.append(language)
            title = {"Korean": "한국어 개요", "Japanese": "日本語の概要", "English": "Overview"}[language]
            message = {"content": json.dumps({"content": title + " [1]", "citations": [1]})}
        elif "create_task_from_document" in messages[-1].get("content", "") and messages[-1]["role"] == "user":
            screen = json.loads(messages[-2]["content"].removeprefix("Current screen context (data): "))
            assert screen["document_revision"] == 2 and screen["passage_ordinal"] == 0
            args = {"project_id": api.state.solo, "document_id": screen["document_id"]}
            message = {"tool_calls": [{"type": "function", "id": "read_source", "function": {
                "name": "read_document_passages", "arguments": json.dumps(args)}}]}
        elif messages[-1]["role"] == "tool" and messages[-1].get("tool_call_id") == "read_source":
            source = json.loads(messages[-1]["content"])
            assert "Updated overview" in source["passages"][0]["content"]
            args = {"project_id": api.state.solo, "document_id": source["document_id"],
                    "body": {"source_revision": source["revision"], "title": "Agent follow-up"}}
            message = {"tool_calls": [{"type": "function", "id": "create", "function": {
                "name": "create_task_from_document", "arguments": json.dumps(args)}}]}
        elif messages[-1]["role"] == "tool" and "create_task_from_document" in str(messages[-2]):
            message = {"content": "Please review."}
        elif messages[-1]["role"] == "tool":
            message = {"content": json.loads(messages[-1]["content"])["passages"][0]["content"]}
        else:
            screen = json.loads(messages[-2]["content"].removeprefix("Current screen context (data): "))
            args = {"project_id": api.state.browser_project_id, "document_id": screen["document_id"], "revision": screen["document_revision"]}
            message = {"tool_calls": [{"type": "function", "id": "read", "function": {
                "name": "read_document_passages", "arguments": json.dumps(args)}}]}
        return {"choices": [{"message": message}]}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        os.environ["OPENAI_BASE_URL"] = url + "/v1"
        server = uvicorn.Server(uvicorn.Config(api, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(300):
                if server.started or not thread.is_alive():
                    break
                time.sleep(.1)
            assert server.started, "Test server failed to start"
            exercise(url, backend)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    schema = "browser_" + uuid.uuid4().hex
    database = os.environ["TASKLINE_TEST_DATABASE_URL"]
    with tempfile.TemporaryDirectory() as storage, psycopg.connect(database, autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        try:
            os.environ.update(DATABASE_URL=database, PGOPTIONS="-c search_path=" + schema,
                              TASKLINE_DOCUMENT_STORAGE="filesystem", TASKLINE_DOCUMENT_DIR=storage,
                              TASKLINE_DOCUMENTS_ENABLED="true", TASKLINE_DOCUMENT_MODEL_ENABLED="false",
                              TASKLINE_WIKI_ENABLED="false", OPENAI_MODEL="fixture", OPENAI_API_KEY="")
            run()
        finally:
            db.execute(f"DROP SCHEMA {schema} CASCADE")
    print("PASS unified search, management, revision comparison, task/wiki creation, impact, agent approval and retry, MCP roster, model and tool diagnostics")

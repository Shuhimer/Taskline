"""Run against Vite. All API responses are local fixtures."""
import os
import re
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

project = dict(id=1, name="Sample", role="admin", owner_id=1, description="",
               roster_enabled=False, documents_enabled=True, documents_available=True)
user = dict(id=1, name="Alex", email="alex@example.test")
ai = dict(model_configured=True, mcp_global_enabled=True, document_mcp_enabled=False, worker_last_seen=None, mcp_enabled=False,
          index_counts=dict(ready=2, pending=3, failed=4, storage_only=5),
          can_manage_wiki=True, wiki_enabled=False, document_ai_enabled=True)
published = dict(title="Published", body="Public", revision=1, visibility="members")
wiki = dict(id=5, author_id=1, draft=dict(title="Title", body="Draft", edit_version=1),
            published=published)
writes = []
model_checks = []
tool_check_responses = iter([dict(ok=False, latency_ms=75, reason="rate_limited"),
                             dict(ok=True, latency_ms=98, reason=None)])


def handle(route):
    url = urlparse(route.request.url)
    path = url.path.removeprefix("/api")
    if path == "/admin/document-mcp":
        if route.request.method == "PUT":
            ai["mcp_global_enabled"] = route.request.post_data_json["enabled"]
        return route.fulfill(json={"enabled": ai["mcp_global_enabled"]})
    if path == "/projects/1/ai-settings/test":
        assert route.request.method == "POST"
        mode = parse_qs(url.query)["mode"][0]
        model_checks.append(mode)
        return route.fulfill(json=(next(tool_check_responses) if mode == "tools"
                                  else dict(ok=True, latency_ms=123, reason=None)))
    if route.request.method == "PUT":
        writes.append(path)
        if path == "/projects/1/features":
            project.update(route.request.post_data_json)
            return route.fulfill(status=204)
        assert path == "/projects/1/ai-settings"
        ai.update(route.request.post_data_json)
        ai["mcp_enabled"] = ai["document_mcp_enabled"] and ai["mcp_global_enabled"]
    if route.request.method == "PATCH":
        assert path == "/projects/1/wiki/pages/5"
        wiki["draft"].update(body=route.request.post_data_json["body"], edit_version=2)
        return route.fulfill(status=204)
    data = {
        "/auth/me": user, "/projects": [project],
        "/projects/1": dict(project=project, totals=dict(progress=0), tasks=[], tags=[], members=[user]),
        "/projects/1/ai-settings": ai,
        "/projects/1/wiki/pages": dict(items=[wiki]),
        "/projects/1/wiki/pages/5": wiki,
        "/projects/1/wiki/pages/5/revisions": dict(items=[published]),
        "/projects/1/wiki/pages/5/revisions/1": published,
    }
    route.fulfill(json=data.get(path, []))


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=os.getenv("TASKLINE_BROWSER_CHROMIUM"))
    page = browser.new_page(base_url=os.getenv("TASKLINE_BROWSER_BASE_URL", "http://127.0.0.1:5173"),
                            locale="en-US", viewport=dict(width=1800, height=1000))
    page.route("**/api/**", handle)
    errors = []
    page.on("pageerror", lambda exc: errors.append(exc))
    page.set_default_timeout(5000)

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    # An old tab may request a settings module removed by a deployment.
    missing = re.compile(r"/(?:assets|src)/member-settings(?:-[^/?]+)?\.jsx?(?:\?.*)?$")
    page.route(missing, lambda route: route.fulfill(status=404))
    # Production bundles use hashed entry points. Simulate a new release at the origin.
    home = re.compile(r"^https?://[^/]+/$")
    page.route(home, lambda route: route.fulfill(
        content_type="text/html", body='<script type="module" src="/assets/index-new.js"></script>'))
    page.goto("/projects/1")
    button("Project settings").click()
    expect(page.get_by_role("alert")).to_contain_text("This screen could not load")
    if page.locator('script[type="module"][src^="/assets/"]').count():
        expect(page.get_by_text("A new version of Taskline is available.")).to_be_visible()
    page.unroute(home)
    button("Retry").click()
    expect(button("Reload page")).to_be_visible()
    button("Close").click()
    expect(button("Project settings")).to_be_visible()
    button("Project settings").click()
    expect(button("Reload page")).to_be_visible()
    page.unroute(missing)
    # Browsers can cache a rejected module until the document reloads.
    with page.expect_navigation():
        button("Reload page").click()
    button("Project settings").click()
    page.get_by_text("Features", exact=True).click()
    expect(page.get_by_text("AI service status")).to_be_visible()
    expect(page.get_by_text("Model configured")).to_be_visible()
    expect(page.get_by_text("Access is off for this project.")).to_be_visible()
    button("Test model connection").click()
    expect(page.get_by_text("Connection successful · 123 ms")).to_be_visible()
    button("Test tool calling").click()
    expect(page.get_by_text("Rate limit reached.", exact=False)).to_be_visible()
    expect(page.get_by_text("Connection successful · 123 ms")).to_be_visible()
    button("Test tool calling").click()
    expect(page.get_by_text("Tool call succeeded · 98 ms")).to_be_visible()
    assert model_checks == ["connection", "tools", "tools"]
    page.locator('input[name="document_mcp_enabled"]').check()
    expect(page.get_by_text("No check-in recorded", exact=False)).to_be_visible()
    expect(page.get_by_text("Ready 2 · Pending 3 · Failed 4 · Storage only 5")).to_be_visible()
    roster = page.locator('input[name="roster"]')
    overview = page.locator('input[name="wiki_enabled"]')
    roster.check()
    overview.check()
    page.route("**/api/projects/1?include_closed=true", lambda r: r.fulfill(status=503), times=1)
    button("Save feature settings").click()
    expect(page.get_by_text("Features were updated", exact=False)).to_be_visible()
    expect(roster).to_be_checked()
    expect(overview).to_be_checked()
    button("Retry").click()
    expect(page.get_by_text("Feature settings saved.")).to_be_visible()
    expect(page.get_by_text("Active for authorized tokens and documents.")).to_be_visible()
    assert writes == ["/projects/1/features", "/projects/1/ai-settings"]

    page.goto("/projects/1?wiki_page=5")
    button("Edit draft").click()
    editor = page.locator(".wiki-pages-editor textarea")
    editor.fill("Updated")
    button("Read").click()
    page.get_by_role("dialog").get_by_role("button", name="Save draft").click()
    publish = button("Publish saved draft")
    expect(publish).to_be_enabled()
    button("Edit draft").click()
    expect(editor).to_have_value("Updated")
    editor.fill("Discard this text")
    page.get_by_text("Published history").click()
    button("Published · Version 1").click()
    button("Discard changes").click()
    expect(button("Current published page")).to_be_visible()
    expect(publish).to_be_enabled()
    button("Edit draft").click()
    expect(editor).to_have_value("Updated")

    project["role"] = "viewer"
    page.goto("/projects/1")
    button("Work schedule").click()
    expect(button("View mode")).to_be_visible()
    expect(button("Edit mode")).to_have_count(0)
    expect(button("Project settings")).to_have_count(0)
    user["is_admin"] = True
    project["role"] = "admin"
    page.goto("/")
    button("Global permissions").click()
    page.once("dialog", lambda dialog: dialog.accept())
    button("Block external MCP").click()
    expect(button("Allow external MCP")).to_be_visible()
    assert not ai["mcp_global_enabled"]
    page.goto("/projects/1")
    button("Project settings").click()
    page.get_by_text("Features", exact=True).click()
    expect(page.get_by_text("Blocked globally.", exact=False)).to_be_visible()
    prerequisites = page.get_by_role("list", name="External MCP prerequisites")
    expect(prerequisites).to_contain_text("Server document storage")
    expect(prerequisites).to_contain_text("Global permission · Blocked")
    expect(prerequisites).to_contain_text("Project permission · Allowed")
    page.locator('input[name="roster"]').uncheck()
    button("Open global MCP settings").click()
    expect(page.get_by_role("dialog", name="Unsaved settings")).to_be_visible()
    button("Continue editing").click()
    expect(page.locator('input[name="roster"]')).not_to_be_checked()
    button("Open global MCP settings").click()
    button("Discard changes").click()
    expect(page.get_by_role("dialog", name="Global permissions")).to_be_visible()
    expect(button("Allow external MCP")).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())
    button("Allow external MCP").click()
    expect(button("Block external MCP")).to_be_visible()
    button("Close").click()
    expect(page.get_by_role("dialog", name="Project settings")).to_be_visible()
    expect(prerequisites).to_contain_text("Global permission · Allowed")
    expect(page.locator('input[name="roster"]')).to_be_checked()
    project["documents_enabled"] = False
    page.reload()
    button("Project settings").click()
    page.get_by_text("Features", exact=True).click()
    button("Go to document setting").click()
    expect(page.locator('input[name="documents"]')).to_be_focused()
    assert not errors, errors
    browser.close()

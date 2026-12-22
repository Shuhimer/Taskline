"""Exercise token rotation and discovery UI with local API fixtures and Vite."""
import os
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright


user = {"id": 1, "name": "Alex", "email": "alex@example.test"}
current = {"expires_at": "2030-01-01T00:00:00Z", "scope": "read", "allowed_tools": ["search_tasks"]}
catalog = [{"name": name, "method": method} for name, method in
           [("projects", "GET"), ("search_tasks", "GET"), ("create_task", "POST")]]
issued = []
token = "tl_" + "x" * 43


def handle(route):
    path = urlparse(route.request.url).path.removeprefix("/api")
    if path == "/auth/token":
        if route.request.method == "POST":
            issued.append(route.request.post_data_json)
            return route.fulfill(json={**current, **issued[-1], "token": token}, status=201)
        return route.fulfill(json=current)
    if path == "/auth/token/test":
        assert route.request.headers.get("x-taskline-test-token") == "Bearer " + token
        return route.fulfill(json={"tools": issued[-1]["allowed_tools"]})
    route.fulfill(json={"/auth/me": user, "/auth/token/tools": catalog}.get(path, []))


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=os.getenv("TASKLINE_BROWSER_CHROMIUM"))
    page = browser.new_page(base_url=os.getenv("TASKLINE_BROWSER_BASE_URL", "http://127.0.0.1:5173"),
                            locale="en-US", viewport={"width": 1280, "height": 900})
    page.route("**/api/**", handle)
    page.goto("/")
    page.locator(".account-trigger").click()
    page.get_by_text("API token", exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_label("Read only", exact=True)).to_be_checked()
    expect(dialog.get_by_role("checkbox", name="Limit this token to selected tools")).to_be_checked()
    expect(dialog.get_by_role("checkbox", name="search_tasks")).to_be_checked()
    expect(dialog.get_by_role("button", name="Copy MCP server URL")).to_be_visible()
    dialog.get_by_role("button", name="Reissue token").click()
    expect(dialog.get_by_role("button", name="Test Taskline connection")).to_be_visible()
    assert issued == [{"scope": "read", "allowed_tools": ["search_tasks"]}]
    dialog.get_by_role("button", name="Test Taskline connection").click()
    expect(dialog.get_by_text("Taskline MCP responded. Available tools: 1.")).to_be_visible()
    expect(dialog.get_by_text("Try an available tool")).to_contain_text("search_tasks")
    expect(dialog.get_by_text("Try an available tool")).not_to_contain_text("projects")
    dialog.get_by_role("button", name="Read tasks (2)").click()
    page.once("dialog", lambda prompt: prompt.dismiss())
    dialog.get_by_role("button", name="Reissue token").click()
    assert len(issued) == 1
    page.once("dialog", lambda prompt: prompt.accept())
    dialog.get_by_role("button", name="Reissue token").click()
    expect(dialog.get_by_text("2 / 128")).to_be_visible()
    assert issued[-1] == {"scope": "read", "allowed_tools": ["projects", "search_tasks"]}
    browser.close()

"""Accessibility regression check: run axe on the main screens in light and dark themes, desktop and phone.

Serves the built UI with the real API on an isolated PostgreSQL schema, seeds a small project through the API
and fails on any axe violation. Run from the repository root after `npm run build --prefix frontend`:

    PYTHONPATH=. python frontend/browser-tests/accessibility.py
"""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import psycopg
import uvicorn
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
dist = root / "dist"
AXE = (root / "node_modules" / "axe-core" / "axe.min.js").read_text()
PASSWORD = "password-" + uuid.uuid4().hex[:12]
VIEWPORTS = {"desktop": {"width": 1280, "height": 900}, "phone": {"width": 390, "height": 844}}


def seed(request, backend):
    """An administrator with one active project (tasks in every state, tags, a comment) and one archived project."""
    for email, name in (("admin@example.test", "Admin"), ("dev@example.test", "Dev")):
        assert request.post("/api/auth/register", data={"email": email, "name": name, "password": PASSWORD}).ok
    with backend.connect() as db:
        db.execute("UPDATE users SET is_admin=true WHERE email='admin@example.test'")
    assert request.post("/api/auth/login", data={"email": "admin@example.test", "password": PASSWORD}).ok
    project = request.post("/api/projects", data={"name": "Launch plan", "description": "Accessibility fixture",
                                                     "labels": ["Web", "Q1", "Customer", "Core"]}).json()["id"]
    base = f"/api/projects/{project}"
    assert request.post(base + "/members", data={"email": "dev@example.test", "role": "developer"}).ok
    tag = request.post(base + "/tags", data={"name": "frontend"}).json()["id"]
    today = date.today()

    def task(title, days, **extra):
        body = {"title": title, "planned_start": str(today + timedelta(days=days - 3)),
                "due_date": str(today + timedelta(days=days)), **extra}
        response = request.post(base + "/tasks", data=body)
        assert response.ok, response.text()
        return response.json()["id"]

    parent = task("Release", 10)
    task("Write notes", -2, parent_id=parent, tag_ids=[tag], priority="high")  # overdue
    doing = task("Build page", 4, parent_id=parent)
    done = task("Pick a date", 1, parent_id=parent)
    rejected = task("Old idea", 3)
    for task_id, actions in ((doing, ["claim"]), (done, ["claim", "complete"]), (rejected, ["reject"])):
        for action in actions:
            response = request.patch(f"{base}/tasks/{task_id}", data={"action": action})
            assert response.ok, (action, response.text())
    assert request.post(f"{base}/tasks/{doing}/comments", data={"body": "Started on the layout."}).ok
    archived = request.post("/api/projects", data={"name": "Last year", "description": "", "labels": ["Legacy"]}).json()["id"]
    assert request.put(f"/api/projects/{archived}/archive").ok
    assert request.put(base + "/features", data={"documents_enabled": True, "roster_enabled": False}).ok
    document = request.post(base + "/documents", multipart={
        "file": {"name": "release.md", "mimeType": "text/markdown", "buffer": b"# Release checklist"},
        "request_key": uuid.uuid4().hex,
    })
    assert document.ok, document.text()
    assert backend.document_search.process_one()
    return project, doing, archived, document.json()["id"]


def screens(project, task, archived, document):
    """(name, path, action) — action prepares the screen after the page has loaded."""
    def tab(label):
        return lambda page: page.get_by_role("button", name=label, exact=True).click()

    def detail(page):
        page.goto(f"/projects/{project}?task={task}")
        page.wait_for_selector("dialog[open]")

    def settings(page):
        button = page.get_by_role("button", name="Project settings", exact=True)
        if not button.is_visible():  # phones keep secondary header actions under "More"
            page.get_by_role("button", name="More", exact=True).click()
        button.click()
        page.wait_for_selector('#project-general-settings input[name="name"]')

    library_path = f"/projects/{project}?document={document}"

    def library(page):
        page.wait_for_selector(".document-stats")
        page.wait_for_selector(".document-actions .knowledge-toolbar button")

    def upload(page):
        library(page)
        page.locator(".upload-trigger").click()
        page.wait_for_selector(".upload-dialog[open] input[type=file]")

    def overview(page):
        tab("Wiki")(page)
        page.wait_for_selector(".document-wiki textarea")

    def wiki_editor(page):
        overview(page)
        tab("New page")(page)
        page.wait_for_selector(".wiki-pages-editor textarea")

    def account(page):
        trigger = page.locator(".account-trigger")
        if not trigger.is_visible():  # on phones the sidebar opens from the header
            page.get_by_role("button", name="Open project navigation").click()
        page.locator(".account-trigger").click()
        page.wait_for_selector(".account-menu")

    def token_settings(page):
        account(page)
        tab("API token")(page)
        page.wait_for_selector(".token-scope")

    def filter_projects(page):
        page.locator(".label-filter summary").click()
        page.locator(".nav-tag-options").get_by_text("Web", exact=True).click()
        page.wait_for_selector(".label-filter .label-chip.selected")
        page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('taskline.project-filter')).forEach(k => localStorage.removeItem(k))")

    def features(page):
        settings(page)
        tab("Features")(page)
        page.wait_for_selector(".mcp-readiness")

    def system_status(page):
        account(page)
        tab("System status")(page)
        page.wait_for_selector(".document-queues tbody tr")
        page.locator(".backup-summary").get_by_text("SHA-256 verified").wait_for()
        page.get_by_text("The latest backup failed.").wait_for()

    return [
        ("home", "/", None),
        ("home filtered by tag", "/", filter_projects),
        ("dashboard", "/dashboard", None),
        ("dashboard filtered by tag", "/dashboard", filter_projects),
        ("board", f"/projects/{project}", None),
        ("overview", f"/projects/{project}", tab("Overview")),
        ("tree", f"/projects/{project}", tab("Task tree")),
        ("wbs", f"/projects/{project}", tab("Gantt chart (WBS)")),
        ("team", f"/projects/{project}", tab("Team workload")),
        ("all tasks", f"/projects/{project}", tab("All tasks")),
        ("task detail", f"/projects/{project}", detail),
        ("project settings", f"/projects/{project}", settings),
        ("document library", library_path, library),
        ("document upload", library_path, upload),
        ("project overview", library_path, overview),
        ("new wiki page", library_path, wiki_editor),
        ("account menu", f"/projects/{project}", account),
        ("API token", "/", token_settings),
        ("features", f"/projects/{project}", features),
        ("system status", "/", system_status),
        ("archived project", f"/projects/{archived}", None),
    ]


def audit(page):
    page.evaluate(AXE)
    result = page.evaluate("() => axe.run(document, {resultTypes: ['violations']})")
    return [f"{v['id']} ({v['impact']}): " + "; ".join(" ".join(n["target"]) for n in v["nodes"][:3])
            for v in result["violations"]]


def check_workspace_layout(page, project):
    page.goto(f"/projects/{project}")
    page.wait_for_selector(".doing .task-card")
    for width, columns in ((1920, 4), (1180, 2)):
        page.set_viewport_size({"width": width, "height": 757})
        assert page.locator(".doing .column-items").evaluate(
            "e => getComputedStyle(e).gridTemplateColumns.split(' ').length") == columns
        todo = page.locator(".todo .task-card").first.bounding_box()
        doing = page.locator(".doing .task-card").first.bounding_box()
        assert abs(todo["width"] - doing["width"]) < 2
    page.get_by_role("button", name="New task", exact=True).click()
    page.wait_for_selector('.task-entry-form input[name=title]:focus')
    page.keyboard.press("Escape")
    page.get_by_role("button", name="All tasks", exact=True).click()
    for status in ("Done", "Rejected"):
        page.locator(".task-filters").get_by_role("button", name=status, exact=True).click()
        action = page.locator(".task-list-table button.date-link")
        assert action.evaluate("""button => {
            const cell = button.closest('td')
            const box = button.getBoundingClientRect()
            const bounds = cell.getBoundingClientRect()
            return cell.cellIndex === 5 && box.left >= bounds.left && box.right <= bounds.right
        }""")
    page.get_by_role("button", name="Overview", exact=True).click()
    page.wait_for_selector(".trend > div:nth-child(13)")
    assert page.locator(".trend").evaluate("e => e.scrollWidth <= e.clientWidth")


def check_project_filter(page, project):
    """Tag a project, then filter home and both dashboard tabs with one remembered filter."""
    page.set_default_timeout(8000)
    def cards():
        return page.locator(".home-project strong").all_inner_texts()

    page.goto(f"/projects/{project}")
    page.get_by_role("button", name="Project settings", exact=True).click()
    save = page.locator('button[form="project-general-settings"], #project-general-settings button[type=submit]').first
    field = page.locator("#project-general-settings").get_by_label("Project tags", exact=True)
    field.fill("mobile")
    field.press("Enter")
    page.get_by_role("button", name="Remove tag mobile").wait_for()
    field.fill("typed only")  # never added explicitly, but still saved
    writes = []
    page.on("request", lambda req: writes.append(req.url) if req.method == "PUT" and req.url.endswith("/labels") else None)
    page.route("**/api/projects", lambda route: route.fulfill(status=503, json={"detail": "Unavailable"}), times=1)
    save.click()
    page.get_by_text("General settings were saved.", exact=False).wait_for()
    assert field.is_disabled()
    page.get_by_role("button", name="Remove tag typed only").wait_for()
    page.get_by_role("button", name="Retry", exact=True).click()
    page.get_by_role("button", name="Remove tag typed only").wait_for()
    assert len(writes) == 1, writes
    page.get_by_role("button", name="Remove tag mobile").click()
    settings_writes = []
    page.on("request", lambda req: settings_writes.append(req.url) if req.method == "PUT" and req.url.endswith("/settings") else None)
    page.locator("#project-general-settings textarea").fill("Updated fixture")
    page.route("**/api/projects/*/labels", lambda route: route.fulfill(status=503, json={"detail": "Unavailable"}), times=1)
    save.click()
    page.get_by_text("Project details were saved.", exact=False).wait_for()
    save.click()
    page.get_by_text("General settings saved.").wait_for()
    assert len(settings_writes) == 1 and len(writes) == 3, (settings_writes, writes)

    page.goto("/")
    page.wait_for_selector(".home-project")
    assert len(cards()) == 2
    page.locator(".label-filter summary").click()
    options = page.locator(".nav-tag-options label").all_inner_texts()
    assert "typed only" in options and "mobile" not in options, options
    page.locator(".nav-tag-options").get_by_text("Legacy", exact=True).click()
    page.get_by_text("1 of 2 projects").wait_for()
    assert "Last year" in cards()[0]
    page.locator(".nav-tag-options").get_by_text("Web", exact=True).click()  # the menu stays open; any tag matches
    page.get_by_text("2 of 2 projects").wait_for()
    page.get_by_role("button", name="Remove filter Web").click()
    page.reload()
    page.get_by_text("1 of 2 projects").wait_for()
    assert len(cards()) == 1
    assert page.locator(".project-nav .project-link").count() == 2  # navigation is never filtered

    page.route("**/api/projects", lambda route: route.fulfill(status=503, json={"detail": "Unavailable"}), times=1)
    page.goto("/dashboard")
    page.get_by_text("Could not load your saved project filter.", exact=False).wait_for()
    assert page.locator(".dashboard-metrics").count() == 0
    page.get_by_role("button", name="Try again", exact=True).click()
    # The archived project is not on the dashboard, so nothing matches.
    page.get_by_text("No projects match the selected tags.").wait_for()
    page.locator(".empty, .empty-state, .workspace").get_by_role("button", name="Clear all tag filters").last.click()
    page.wait_for_selector(".dashboard-table-wrap tbody tr")
    page.reload()
    page.wait_for_selector(".dashboard-table-wrap tbody tr")
    assert page.locator(".label-chip.selected").count() == 0
    page.locator(".label-filter summary").click()
    page.locator(".nav-tag-options").get_by_text("Legacy", exact=True).click()
    page.get_by_role("button", name="Developer workload").click()
    page.get_by_text("No projects match the selected tags.").wait_for()
    page.locator(".label-clear").click()
    page.wait_for_selector(".developer-card")


def exercise(url, backend):
    failures = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("TASKLINE_BROWSER_CHROMIUM"))
        setup = browser.new_context(base_url=url)
        project, task, archived, document = seed(setup.request, backend)
        # Simulate a verified snapshot in this disposable schema, including the
        # separate S3 warning and the last successful report after a failed run.
        with backend.connect() as db:
            db.execute("""INSERT INTO job_heartbeats(name,interval_seconds,last_success_at,last_error,last_error_at,details)
                VALUES('backup',86400,now()-interval '1 day','backup failed',now(),
                '{"version":2,"document_count":1250,"database_bytes":134217728,"document_bytes":2576980377,
                  "backup_count":7,"storage":"s3"}')""")
        state = setup.storage_state()
        check_workspace_layout(setup.new_page(), project)
        check_project_filter(setup.new_page(), project)
        setup.close()
        for theme in ("light", "dark"):
            for viewport_name, viewport in VIEWPORTS.items():
                context = browser.new_context(base_url=url, viewport=viewport, locale="en-US", storage_state=state,
                                              color_scheme=theme, reduced_motion="reduce")
                context.add_init_script(f"localStorage.setItem('taskline.theme', '{theme}')")
                page = context.new_page()
                page.set_default_timeout(8000)
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                # Signed-out screen first, in a separate context without the session.
                signed_out = browser.new_context(base_url=url, viewport=viewport, locale="en-US", color_scheme=theme)
                signed_out.add_init_script(f"localStorage.setItem('taskline.theme', '{theme}')")
                sign_in = signed_out.new_page()
                sign_in.goto("/")
                sign_in.wait_for_selector("input[name=email]")
                failures += [f"[{theme}/{viewport_name}] sign-in: {v}" for v in audit(sign_in)]
                signed_out.close()
                for name, path, action in screens(project, task, archived, document):
                    page.goto(path)
                    page.wait_for_selector(".main-area, .workspace", timeout=10000)
                    page.wait_for_load_state("networkidle")
                    try:
                        if action:
                            action(page)
                            page.wait_for_load_state("networkidle")
                    except Exception as error:  # a missing control is a failure too, but keep auditing the rest
                        failures.append(f"[{theme}/{viewport_name}] {name}: could not open ({str(error).splitlines()[0]})")
                        continue
                    if name in ("system status", "API token", "features"):
                        overflow = page.locator("dialog[open], .system-status, .account-content, .roster-feature").evaluate_all(
                            "els => els.filter(e => e.scrollWidth > e.clientWidth).map(e => e.className || e.tagName)")
                        if overflow:
                            failures.append(f"[{theme}/{viewport_name}] {name}: horizontal overflow in {overflow}")
                    failures += [f"[{theme}/{viewport_name}] {name}: {v}" for v in audit(page)]
                failures += [f"[{theme}/{viewport_name}] page error: {e}" for e in errors]
                context.close()
        browser.close()
    # Run draft recovery tests only against this local disposable fixture.
    if os.getenv("TASKLINE_TEST_DRAFTS") == "true":
        env = dict(os.environ, TASKLINE_BROWSER_BASE_URL=url, TASKLINE_BROWSER_PROJECT_ID=str(project),
                   TASKLINE_BROWSER_EMAIL="admin@example.test", TASKLINE_BROWSER_PASSWORD=PASSWORD)
        for script in ("task_drafts.py", "overview_draft.py"):
            subprocess.run([sys.executable, str(Path(__file__).with_name(script))], env=env, check=True, timeout=100)
    assert not failures, "Accessibility violations:\n" + "\n".join(failures)


def run():
    from backend import app as backend

    api = backend.app
    api.mount("/assets", StaticFiles(directory=dist / "assets"))
    for name in ("mark.svg", "theme.js"):
        api.add_api_route("/" + name, lambda name=name: FileResponse(dist / name), include_in_schema=False)
    api.add_api_route("/", lambda: FileResponse(dist / "index.html"), include_in_schema=False)
    api.add_api_route("/dashboard", lambda: FileResponse(dist / "index.html"), include_in_schema=False)
    api.add_api_route("/projects/{project_id}", lambda project_id: FileResponse(dist / "index.html"), include_in_schema=False)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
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
    schema = "a11y_" + uuid.uuid4().hex
    database = os.environ["TASKLINE_TEST_DATABASE_URL"]
    with tempfile.TemporaryDirectory() as storage, psycopg.connect(database, autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        try:
            os.environ.update(DATABASE_URL=database, PGOPTIONS="-c search_path=" + schema,
                              TASKLINE_DOCUMENT_STORAGE="filesystem", TASKLINE_DOCUMENT_DIR=storage,
                              TASKLINE_DOCUMENTS_ENABLED="true", TASKLINE_BACKUP_ENABLED="true", OPENAI_MODEL="", OPENAI_API_KEY="")
            run()
        finally:
            db.execute(f"DROP SCHEMA {schema} CASCADE")
    print("PASS axe: sign-in, home, project views, task detail, settings, documents, wiki, account menu, archived project "
          "in light and dark at desktop and phone sizes")

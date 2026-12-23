"""Exercise project links and consolidated views against disposable PostgreSQL data."""
import os
import tempfile
import uuid

import psycopg
from playwright.sync_api import expect, sync_playwright

import accessibility


def check_groups(page, request):
    from datetime import date, timedelta

    pid = request.post("/api/projects", data={"name": "Grouped work"}).json()["id"]
    page.goto(f"/projects/{pid}")
    button = lambda name: page.get_by_role("button", name=name, exact=True)
    button("New task").click()
    page.get_by_role("radio", name="Group", exact=True).check()
    expect(page.locator("input[name=due_date]")).to_be_hidden()
    page.locator("input[name=title]").fill("Identity services")
    with page.expect_response(lambda r: r.url.endswith(f"/projects/{pid}/tasks") and r.request.method == "POST") as save:
        button("Create group").click()
    assert save.value.status == 201, save.value.text()
    gid = save.value.json()["id"]
    expect(page.locator(".task-entry-form")).to_have_count(0)
    expect(button("Convert to task")).to_be_visible()
    page.keyboard.press("Escape")
    expect(button("Identity services")).to_have_count(0)
    button("Task tree").click()
    button("Identity services").click()
    expect(button("Convert to task")).to_be_visible()
    expect(page.locator(".group-badge")).to_be_visible()
    errors = accessibility.audit(page)
    button("Convert to task").click()
    button("Confirm conversion").click()
    expect(button("Convert to group")).to_be_visible()
    expect(page.locator("input[name=planned_start]")).to_have_value("")
    expect(page.locator("input[name=due_date]")).to_have_value("")
    # Start the conversion while a schedule save is still pending.
    page.locator("input[name=planned_start]").fill("2026-01-02")
    button("Convert to group").click()
    expect(page.locator(".kind-review")).to_contain_text("2026-01-02")
    button("Confirm conversion").click()
    expect(button("Convert to task")).to_be_visible()
    expect(page.locator(".detail-schedule, .schedule-summary")).to_have_count(0)
    saved = request.get(f"/api/projects/{pid}/tasks/{gid}").json()
    assert saved["task_kind"] == "group"
    assert all(saved[key] is None for key in ("planned_start", "due_date", "started_at", "ended_at"))
    page.keyboard.press("Escape")
    yesterday = str(date.today() - timedelta(days=1))
    base = f"/api/projects/{pid}/tasks"
    result = request.post(base, data={"title": "Identity review", "parent_id": gid,
                                     "planned_start": yesterday, "due_date": yesterday})
    assert result.status == 201, result.text()
    assert request.get(f"{base}/{gid}").json()["due_date"] is None
    page.reload()
    expect(page.locator('.tree-row[data-overdue=true]')).to_have_count(1)
    expect(page.locator('.tree-row[data-overdue=true]')).to_contain_text("Identity review")
    button("Identity services").click()
    expect(button("Convert to task")).to_be_visible()
    expect(page.locator(".detail-schedule, .schedule-summary")).to_have_count(0)
    expect(page.locator(".group-facts")).not_to_contain_text(yesterday)
    page.keyboard.press("Escape")
    button("Gantt chart (WBS)").click()
    page.locator("select:has(option[value=auto])").select_option("auto")
    expect(page.locator('.cal-bar[data-group=true]')).to_have_count(1)
    button("Kanban board").click()
    expect(button("Identity review")).to_be_visible()
    expect(button("Identity services")).to_have_count(0)
    assert not errors, errors


def exercise(url, backend):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("TASKLINE_BROWSER_CHROMIUM"))
        ctx = browser.new_context(base_url=url, locale="en-US", viewport={"width": 1440, "height": 900})
        request = ctx.request
        root, *_ = accessibility.seed(request, backend)
        child = request.post("/api/projects", data={"name": "Mobile release"}).json()["id"]
        base = f"/api/projects/{child}"
        assert request.put(base + "/features", data={"documents_enabled": True, "roster_enabled": True}).ok
        task = request.post(base + "/tasks", data={"title": "Build Android"}).json()["id"]
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", lambda response: errors.append((response.status, response.url)) if response.status >= 400 else None)
        page.set_default_timeout(8000)
        page.on("dialog", lambda dialog: dialog.accept())
        button = lambda name: page.get_by_role("button", name=name, exact=True)

        def settings():
            page.goto(f"/projects/{root}")
            button("Project settings").click()
            button("Relationships").click()

        settings()
        page.get_by_label("Choose a child project").select_option(str(child))
        button("Link child project").click()
        expect(button("Unlink Mobile release")).to_be_visible()
        errors.extend(accessibility.audit(page))
        page.goto("/")
        button("Hierarchy").click()
        expect(page.locator(".project-hierarchy-list")).to_contain_text("Under Launch plan")
        page.goto("/dashboard")
        page.locator(".dashboard-project-scope select").select_option(str(root))
        page.get_by_label("Include descendant projects").check()
        page.wait_for_load_state("networkidle")
        expect(page.locator(".workspace").get_by_text("Mobile release", exact=True).last).to_be_visible()
        page.goto(f"/projects/{root}")
        switch = page.locator(".project-scope-switch input")
        expect(switch).not_to_be_checked()
        switch.check()
        rollup = page.locator(".project-rollup")
        expect(rollup).to_contain_text("Build Android")
        for name in ("Overview", "Task tree", "Gantt chart (WBS)", "Team workload", "Documents",
                     "Work schedule", "All tasks", "Kanban board"):
            page.locator(".view-tabs").get_by_role("button", name=name, exact=True).click()
            page.wait_for_load_state("networkidle")
            expect(rollup).to_be_visible()
            if name == "Documents":
                search = rollup.get_by_role("searchbox")
                search.fill("checklist")
                search.press("Enter")
                expect(rollup).to_contain_text("Release checklist")
            if name == "All tasks":
                rollup.locator("select").first.select_option(str(child))
                expect(rollup).to_contain_text("Build Android")
                expect(rollup).not_to_contain_text("Build page")
            expect(rollup.get_by_role("alert")).to_have_count(0)
            errors.extend((name, error) for error in accessibility.audit(page))
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name
        rollup.get_by_text("Build Android", exact=True).first.click()
        expect(page).to_have_url(f"{url}/projects/{child}?task={task}")
        expect(page.locator("dialog[open]")).to_be_visible()
        settings()
        button("Unlink Mobile release").click()
        expect(page.get_by_label("Choose a child project")).to_be_visible()
        assert request.get(base + "/tasks/" + str(task)).ok
        page.goto(f"/projects/{root}")
        expect(button("Kanban board")).to_be_visible()
        expect(switch).to_have_count(0)
        # Two parents share one child, which has a child of its own.
        second = request.post("/api/projects", data={"name": "Security"}).json()["id"]
        leaf = request.post("/api/projects", data={"name": "Sign in"}).json()["id"]
        for parent, target in [(root, child), (second, child), (child, leaf)]:
            assert request.put(f"/api/projects/{parent}/children/{target}").ok
        page.goto("/")
        button("Hierarchy").click()
        button("Collapse Launch plan").click()
        expect(page.get_by_title("Open Sign in")).to_be_visible()
        search = page.locator(".home-toolbar input[type=search]")
        search.fill("Sign in")
        page.get_by_label("Show parent paths").check()
        expect(page.locator(".project-hierarchy-list li")).to_have_count(5)
        search.fill("")
        expect(button("Expand Launch plan")).to_be_visible()
        button("Collapse all").click()
        expect(page.locator(".project-hierarchy-list li")).to_have_count(3)  # includes archived project
        button("Expand all").click()
        errors.extend(accessibility.audit(page))
        button("Graph").click()
        expect(page.locator(".map-card")).to_have_count(4)
        # Layout paths begin at the parent. Both normal and highlighted arrows point back to it.
        expect(page.locator('.map-edge[marker-start="url(#map-normal)"]:not([marker-end])')).to_have_count(3)
        expect(page.locator('.map-scene marker[orient="auto-start-reverse"]')).to_have_count(2)
        search.fill("Sign in")
        expect(page.locator(".map-card")).to_have_count(0)
        page.get_by_label("Show parent paths").check()
        expect(page.locator('.map-card[data-context="true"]')).to_have_count(3)
        with page.expect_download() as export:
            button("SVG").click()
        assert export.value.path().read_bytes().count(b"stroke-dasharray") == 3
        search.fill("")
        shared = page.locator(".map-select").filter(has_text="Mobile release")
        shared.click()
        expect(page.locator('.map-edge[marker-start="url(#map-active)"]')).to_have_count(3)
        expect(page.locator(".map-card[data-state=direct]")).to_have_count(3)
        for name in ("SVG", "PNG"):
            with page.expect_download() as result:
                button(name).click()
            content = result.value.path().read_bytes()
            if name == "SVG":
                assert b"Mobile release" in content and content.count(b'marker-start="url(#arrow-active)"') == 3
                assert b"<script" not in content and b"<foreignObject" not in content
            else:
                assert content.startswith(b"\x89PNG") and int.from_bytes(content[16:20], "big") > 500
        button("Zoom in").click()
        button("Center selection").click()
        button("Fit all").click()
        errors.extend(accessibility.audit(page))
        page.keyboard.press("Escape")
        expect(page.locator(".map-card[data-state=selected]")).to_have_count(0)
        shared.dblclick()
        expect(page).to_have_url(f"{url}/projects/{child}")
        # History navigation reuses the current document. Its networkidle
        # state may already be satisfied before the graph refresh has started.
        with page.expect_response("**/api/projects?include_metrics=true") as refreshed:
            page.go_back()
        assert refreshed.value.ok
        assert any(row["id"] == child for row in refreshed.value.json())
        expect(page.locator(".map-card[data-state=selected]")).to_have_count(1)
        expect(button("SVG")).to_be_enabled()
        page.wait_for_load_state("networkidle")
        downloads = []
        page.on("download", lambda file: downloads.append(file))
        def unlink_before_validation(route):
            assert request.delete(f"/api/projects/{second}/children/{child}").ok
            route.continue_()

        page.route("**/api/projects?include_metrics=true", unlink_before_validation, times=1)
        button("SVG").click()
        expect(page.locator(".map-error")).to_contain_text("Project data or access changed")
        expect(page.locator(".map-card")).to_have_count(3)
        assert not downloads
        check_groups(page, request)
        browser.close()
        assert not errors, errors


if __name__ == "__main__":
    schema = "hierarchy_" + uuid.uuid4().hex
    database = os.environ["TASKLINE_TEST_DATABASE_URL"]
    with tempfile.TemporaryDirectory() as storage, psycopg.connect(database, autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        try:
            os.environ.update(DATABASE_URL=database, PGOPTIONS="-c search_path=" + schema,
                              TASKLINE_DOCUMENT_STORAGE="filesystem", TASKLINE_DOCUMENT_DIR=storage,
                              TASKLINE_DOCUMENTS_ENABLED="true", OPENAI_MODEL="", OPENAI_API_KEY="")
            accessibility.exercise = exercise
            accessibility.run()
        finally:
            db.execute(f"DROP SCHEMA {schema} CASCADE")
    print("PASS task groups, project relationships, hierarchy, dashboard, eight combined views, task navigation and independent unlink")

"""Exercise project links and consolidated views against disposable PostgreSQL data."""
import os
import tempfile
import uuid

import psycopg
from playwright.sync_api import expect, sync_playwright

import accessibility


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
    print("PASS project relationships, hierarchy, dashboard, eight combined views, task navigation and independent unlink")

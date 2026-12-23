# Browser regression tests

Run `overview_draft.py` against a disposable, English-language Taskline environment. Enable project documents and create a project with no existing overview. The account must be a project administrator. This test writes an overview draft to that project and intercepts one response, so do not use production data.

Install Python Playwright and its Chromium browser separately, start the application and PostgreSQL, then run:

```sh
export TASKLINE_BROWSER_BASE_URL=http://127.0.0.1:5173
export TASKLINE_BROWSER_EMAIL=admin@example.test
export TASKLINE_BROWSER_PASSWORD='test-password'
export TASKLINE_BROWSER_PROJECT_ID=1
python frontend/browser-tests/overview_draft.py
```

Set `TASKLINE_BROWSER_CHROMIUM` to a Chromium executable path when using a system browser. The default is the browser installed by Playwright. The test covers retaining an unsaved overview when leaving and recovering from a failed refresh after saving without issuing a second PATCH.

Run `python frontend/browser-tests/task_drafts.py` with the same environment variables to check task draft protection and failure recovery. The account needs permission to create tasks in the disposable project. The script creates a uniquely named task and leaves it there, so use a project dedicated to tests. It intercepts save and reload responses to test failure handling.

## Automated assistant and project checks

The main CI job runs these after the production build. These checks use disposable data. The assistant test creates and drops a private schema in the test database, serves the built UI on loopback and uses a local model stub. The project settings test intercepts API calls in Chromium and verifies recovery from a missing settings module. Run it against a production preview to also check new release detection.

From the repository root, with the backend dependencies installed and `TASKLINE_TEST_DATABASE_URL` pointing to a test database, run

```sh
python -m pip install playwright==1.56.0
python -m playwright install chromium
npm run build --prefix frontend
PYTHONPATH=. python frontend/browser-tests/agent_documents.py
PYTHONPATH=. python frontend/browser-tests/accessibility.py
```

`accessibility.py` seeds a small project in its own schema and runs axe on the sign-in page, home, every project view, task details, project settings, the document library and upload dialog, project overview, wiki editor, the account menu, system status and an archived project, in the light and dark themes at desktop (1280px) and phone (390px) widths. Any violation fails the run and lists the screen, theme and size.

For the settings test, start `npm run dev --prefix frontend` and run `python frontend/browser-tests/project_features.py` in another terminal. Set `TASKLINE_BROWSER_BASE_URL` if Vite uses a port other than 5173.

Run `python frontend/browser-tests/token_lifecycle.py` against the same preview to check token reissue, tool restrictions, permission expansion and connection feedback. The assistant scenario also checks token discovery against the local MCP endpoint and handles follow-up questions.

Run `PYTHONPATH=. python frontend/browser-tests/project_relations.py` after the production build with the same PostgreSQL and Chromium settings. The test links two independent projects, checks the hierarchy and dashboard, runs axe on all eight combined views, searches document contents, filters tasks by project, opens a task in its original project and verifies it survives unlinking. It covers classification group creation and conversion, overdue work, board visibility and WBS ranges. It also checks shared paths, parent-pointing arrows, filtered SVG and PNG downloads, and cancellation when a link disappears before export.

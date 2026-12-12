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

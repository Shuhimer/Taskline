"""Exercise task draft protection against the disposable audit fixture.

Run using the disposable fixture documented in frontend/browser-tests/README.md.
"""
import os
import uuid
from playwright.sync_api import expect, sync_playwright
base = os.environ['TASKLINE_BROWSER_BASE_URL']
project_id = int(os.environ['TASKLINE_BROWSER_PROJECT_ID'])
title = 'Draft protection ' + uuid.uuid4().hex
with sync_playwright() as w:
 b=w.chromium.launch(executable_path=os.getenv('TASKLINE_BROWSER_CHROMIUM'),args=['--no-sandbox'])
 c=b.new_context(base_url=base,viewport={'width':1366,'height':768},locale='en-US')
 assert c.request.post('/api/auth/login',data={'email':os.environ['TASKLINE_BROWSER_EMAIL'],'password':os.environ['TASKLINE_BROWSER_PASSWORD']}).ok
 created = c.request.post(f'/api/projects/{project_id}/tasks',data={'title':title}); assert created.status == 201, created.text()
 task_id = created.json()['id']
 text_route = f'**/api/projects/{project_id}/tasks/{task_id}/text'
 p=c.new_page();p.set_default_timeout(5000);p.goto(f'/projects/{project_id}');p.get_by_role('button',name='New task',exact=True).click()
 p.locator('input[name=title]').fill('Draft title')
 p.locator('input[name=attachments]').set_input_files({'name':'test.txt','mimeType':'text/plain','buffer':b'test'})
 p.once('dialog',lambda d:d.dismiss());p.keyboard.press('Escape')
 assert p.locator('input[name=title]').input_value()=='Draft title'
 assert p.get_by_text('test.txt').count()==1
 p.once('dialog',lambda d:d.accept());p.keyboard.press('Escape');assert p.locator('input[name=title]').count()==0
 p.get_by_role('button',name=title,exact=True).click()
 p.locator('.comment-form textarea').fill('Draft comment')
 p.once('dialog',lambda d:d.dismiss());p.keyboard.press('Escape');assert p.locator('.comment-form textarea').input_value()=='Draft comment'
 p.once('dialog',lambda d:d.accept());p.keyboard.press('Escape')
 p.get_by_role('button',name=title,exact=True).click();p.get_by_text('Edit title and description').click()
 p.route(text_route,lambda r:r.fulfill(status=500,content_type='application/json',body='{ "detail":"save failed" }'))
 p.locator('input[name=title]').fill('Unsaved modified title')
 p.get_by_role('button',name='Add subtask').click()
 # Wait for the asynchronous save failure before checking that navigation was blocked.
 expect(p.get_by_text('save failed').first).to_be_visible()
 expect(p.locator('input[name=title]')).to_have_value('Unsaved modified title')
 p.unroute(text_route)
 p.route(text_route,lambda r:r.fulfill(status=409,content_type='application/json',body='{ \"detail\":\"conflict\" }'))
 p.get_by_role('button',name='Retry',exact=True).click()
 p.get_by_role('button',name='Use latest',exact=True).wait_for()
 p.route(f'**/api/projects/{project_id}?include_closed=true',lambda r:r.fulfill(status=500,content_type='application/json',body='{ \"detail\":\"reload failed\" }'))
 p.get_by_role('button',name='Use latest',exact=True).click()
 p.get_by_text('reload failed',exact=True).first.wait_for()
 assert p.locator('input[name=title]').input_value()=='Unsaved modified title'
 assert p.get_by_role('button',name='Use latest',exact=True).count()==1
 print('PASS create draft, file, comment, failed autosave and conflict reload')
 b.close()

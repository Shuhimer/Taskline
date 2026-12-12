import os
import uuid
from playwright.sync_api import sync_playwright

base_url = os.environ["TASKLINE_BROWSER_BASE_URL"]
email = os.environ["TASKLINE_BROWSER_EMAIL"]
password = os.environ["TASKLINE_BROWSER_PASSWORD"]
project_id = int(os.environ["TASKLINE_BROWSER_PROJECT_ID"])
content = 'Content ' + uuid.uuid4().hex
chromium = os.getenv("TASKLINE_BROWSER_CHROMIUM")
with sync_playwright() as w:
 b=w.chromium.launch(executable_path=chromium, args=['--no-sandbox'])
 c=b.new_context(base_url=base_url,locale='en-US')
 assert c.request.post('/api/auth/login',data={'email':email,'password':password}).ok
 p=c.new_page(); p.goto(f'/projects/{project_id}'); p.get_by_role('button',name='Documents',exact=True).click(); p.get_by_role('button',name='Project overview',exact=True).click()
 p.locator('.document-wiki input').fill('Audit');p.locator('.document-wiki textarea').fill(content)
 p.get_by_role('button',name='Library',exact=True).click(); assert p.get_by_text('Unsaved wiki changes').is_visible();p.get_by_role('button',name='Keep editing').click();assert p.locator('.document-wiki textarea').input_value()==content
 counts={'patch':0,'fail':True}
 def handle(route):
  if route.request.method=='PATCH': counts['patch']+=1; route.continue_()
  elif route.request.method=='GET' and counts['patch'] and counts['fail']: counts['fail']=False;route.fulfill(status=503,body='failed')
  else: route.continue_()
 p.route(f'**/api/projects/{project_id}/wiki',handle)
 p.get_by_role('button',name='Save draft',exact=True).click();p.get_by_text('Draft saved, but refresh failed.',exact=False).wait_for();assert p.locator('.document-wiki textarea').is_disabled()
 p.get_by_role('button',name='Save draft',exact=True).click();p.get_by_text('Saved.',exact=True).wait_for();assert counts['patch']==1;assert p.locator('.document-wiki textarea').is_enabled()
 print('PASS unsaved guard and retry GET without duplicate PATCH');b.close()

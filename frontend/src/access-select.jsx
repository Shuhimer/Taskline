import React, { useState } from 'react'
import { t as tr } from './i18n'

export function AccessSelect({ value }) {
  const [mode, setMode] = useState(String(!!value))
  return <label>{tr("Project visibility")}<select name="public_intake" value={mode} onChange={e => setMode(e.target.value)}>
    <option value="false">{tr("Approved members only")}</option><option value="true">{tr("Public intake · All signed-in users can view and submit")}</option>
  </select>{mode === 'true' && <small className="muted">{tr("Existing tasks, comments and attachments will also be visible to signed-in users.")}</small>}</label>
}

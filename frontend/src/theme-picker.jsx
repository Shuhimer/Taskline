import React, { useState } from 'react'
import { Moon } from 'lucide-react'
import { t } from './i18n'

const stored = () => { try { return localStorage.getItem('taskline.theme') || 'auto' } catch { return 'auto' } }

export function ThemePicker() {
  const [value, setValue] = useState(stored)
  function change(event) {
    const next = event.target.value
    setValue(next)
    try { next === 'auto' ? localStorage.removeItem('taskline.theme') : localStorage.setItem('taskline.theme', next) } catch { /* private mode */ }
    if (next === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = next
  }
  return <label className="language-picker"><Moon size={16} aria-hidden="true" />
    <select aria-label={t('Color theme', '색상 테마', 'カラーテーマ')} value={value} onChange={change}>
      <option value="auto">{t('System theme', '시스템 설정', 'システム設定')}</option>
      <option value="light">{t('Light', '라이트', 'ライト')}</option>
      <option value="dark">{t('Dark', '다크', 'ダーク')}</option>
    </select>
  </label>
}

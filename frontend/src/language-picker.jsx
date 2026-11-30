import React from 'react'
import { Languages } from 'lucide-react'
import { preference, setLanguage, t } from './i18n'

export function LanguagePicker() {
  return <label className="language-picker"><Languages size={16} aria-hidden="true" />
    <select aria-label={t('Display language')} defaultValue={preference}
      onChange={event => setLanguage(event.target.value)}>
      <option value="auto">{t('Browser language')}</option>
      <option value="en" lang="en">English</option>
      <option value="ko" lang="ko">한국어</option>
      <option value="ja" lang="ja">日本語</option>
    </select>
  </label>
}

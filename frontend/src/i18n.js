import koreanMessages from './locales/ko.js'
import japaneseMessages from './locales/ja.js'

const supported = { en: 'en-US', ko: 'ko-KR', ja: 'ja-JP' }
const preferenceKey = 'taskline.language'

export function resolveLocale(language) {
  const primary = String(language || '').toLowerCase().split('-')[0]
  return Object.hasOwn(supported, primary) ? supported[primary] : supported.en
}

function storedPreference() {
  try {
    return localStorage.getItem(preferenceKey)
  } catch {
    return null
  }
}

export const preference = storedPreference() || 'auto'
const browserLanguage = globalThis.navigator?.languages?.[0] || globalThis.navigator?.language
export const locale = resolveLocale(Object.hasOwn(supported, preference) ? preference : browserLanguage)
export const isKorean = locale === supported.ko
const messages = { 'ko-KR': koreanMessages, 'ja-JP': japaneseMessages }

// English UI copy is the key. Inline variants handle grammatical or contextual differences.
export function t(english, korean, japanese) {
  if (locale === supported.en) return english
  const override = isKorean ? korean : japanese
  const catalog = messages[locale]
  return override ?? (Object.hasOwn(catalog, english) ? catalog[english] : english)
}

export function setLanguage(value) {
  if (value === 'auto') localStorage.removeItem(preferenceKey)
  else if (Object.hasOwn(supported, value)) localStorage.setItem(preferenceKey, value)
  else return
  window.location.reload()
}

const monthFormatter = new Intl.DateTimeFormat(locale, {month: 'short'})
export const monthLabel = number => monthFormatter.format(new Date(2000, number - 1, 1))

if (typeof document !== 'undefined') {
  document.documentElement.lang = locale.split('-')[0]
  document.title = t('Taskline · Project task management')
  document.querySelector('meta[name="description"]')?.setAttribute('content', t(
    'Manage project task trees and track team progress in one place.'))
}

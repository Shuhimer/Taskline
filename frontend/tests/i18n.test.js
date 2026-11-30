import test from 'node:test'
import assert from 'node:assert/strict'
import {resolveLocale} from '../src/i18n.js'
import korean from '../src/locales/ko.js'
import japanese from '../src/locales/ja.js'

test('supported regional language tags resolve consistently and other languages use English', () => {
  for (const [language, expected] of [['ko', 'ko-KR'], ['KO-kr', 'ko-KR'], ['ja', 'ja-JP'],
    ['ja-JP', 'ja-JP'], ['en-GB', 'en-US'], ['fr', 'en-US'], [undefined, 'en-US']]) {
    assert.equal(resolveLocale(language), expected)
  }
})

test('both translation catalogs cover the same English UI messages', () => {
  assert.deepEqual(Object.keys(korean).sort(), Object.keys(japanese).sort())
  assert.ok(Object.keys(korean).every(key => typeof korean[key] === 'string' && typeof japanese[key] === 'string'))
})

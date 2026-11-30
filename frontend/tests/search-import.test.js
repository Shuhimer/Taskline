import test from 'node:test'
import assert from 'node:assert/strict'
import { textMatcher } from '../src/search.js'
import { validateImport } from '../src/api.js'

test('search combines words across fields with normalized Korean and mixed-case task codes', () => {
  const fields = ['결제 확인'.normalize('NFD'), null, '김서윤', 'TASK-031']
  assert.ok(textMatcher(' 서윤   task-03 결제 ')(...fields))
  assert.ok(!textMatcher('결제 배송')(...fields))
  assert.ok(textMatcher(' ')())
})

test('import validation identifies rows and accepts children before parents', () => {
  const child = {key:'b',title:'개발',parent_key:'a'}
  const parent = {key:'a',title:'프로젝트'}
  assert.doesNotThrow(() => validateImport([child,parent]))
  assert.throws(() => validateImport([child]), /Row 1.*parent key/)
  assert.throws(() => validateImport([parent,{...parent,key:' a '}]), /Row 2.*duplicates row 1/)
  assert.throws(() => validateImport([null]), /row 1/)
})

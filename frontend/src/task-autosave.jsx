import React, { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { t } from './i18n'

const TaskSaveContext = createContext(null)

export function TaskSaveProvider({ registry, children }) {
  return <TaskSaveContext.Provider value={registry}>{children}</TaskSaveContext.Provider>
}

// Each task editor keeps its own latest values and serializes writes. A close
// waits for all writes, including changes made while a request was pending.
export function TaskAutoSaveForm({ children, submit }) {
  const registry = useContext(TaskSaveContext)
  const form = useRef(null)
  const dirty = useRef(false)
  const revision = useRef(0)
  const pending = useRef(null)
  const submitRef = useRef(submit)
  submitRef.current = submit
  const [note, setNote] = useState(null)
  const [resetVersion, setResetVersion] = useState(0)
  const saved = useRef(null)
  useLayoutEffect(() => {
    if (!saved.current) saved.current = Object.fromEntries(new FormData(form.current))
    else if (resetVersion) {
      for (const [name, value] of Object.entries(saved.current)) {
        const field = form.current.elements.namedItem(name)
        if (field) field.value = value
      }
    }
  }, [resetVersion])
  const flushRef = useRef(null)
  flushRef.current = async () => {
    while (pending.current) {
      const current = pending.current
      const success = await current
      if (pending.current === current) pending.current = null
      if (!success) return false
    }
    if (!dirty.current) return true
    const element = form.current
    if (!element) return false
    if (!element.reportValidity()) {
      setNote({ error: true, text: t('Please correct the invalid fields before saving.', '저장하기 전에 잘못된 입력을 수정해 주세요.', '保存する前に入力内容を修正してください。') })
      return false
    }
    const values = Object.fromEntries(new FormData(element))
    if (values.planned_start && values.due_date && values.planned_start > values.due_date) {
      setNote({ error: true, text: t('The due date cannot be before the start date.') })
      return false
    }
    const version = revision.current
    setNote({ text: t('Saving…') })
    pending.current = (async () => {
      try {
        await submitRef.current(values)
        saved.current = values
        if (revision.current === version) dirty.current = false
        setNote({ text: t('Saved.') })
        return true
      } catch (failure) {
        setNote({ error: true, text: failure.message })
        return false
      }
    })()
    const current = pending.current
    const success = await current
    if (pending.current === current) pending.current = null
    if (!success) return false
    return dirty.current ? flushRef.current() : true
  }
  useEffect(() => {
    const flush = () => flushRef.current()
    registry.add(flush)
    return () => registry.delete(flush)
  }, [registry])
  return <form ref={form} className="form settings-form" onChange={event => {
    dirty.current = true
    revision.current += 1
    if (event.target.type === 'date') void flushRef.current()
  }} onBlur={event => {
    if (!event.relatedTarget?.closest('[data-task-save-action]')) void flushRef.current()
  }} onSubmit={event => {
    event.preventDefault()
    void flushRef.current()
  }}>
    <React.Fragment key={resetVersion}>{children}</React.Fragment>
    {note && <small role={note.error ? 'alert' : 'status'}>{note.text}{note.error && <>
      <button type="submit" data-task-save-action className="date-link">{t('Retry', '다시 시도', '再試行')}</button>
      <button type="button" data-task-save-action className="date-link" onClick={() => {
        dirty.current = false
        revision.current += 1
        setNote(null)
        setResetVersion(version => version + 1)
      }}>{t('Discard edits', '수정 내용 버리기', '変更を破棄')}</button>
    </>}</small>}
  </form>
}

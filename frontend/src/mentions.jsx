import React, { useEffect, useId, useRef, useState } from 'react'
import { api } from './api'
import { t } from './i18n'

const TOKEN = /@\[([^\]\n]{1,120})\]\(mention:(\d+)\)/g

// Comment text with @[Name](mention:ID) tokens shown as highlighted names.
export function CommentBody({ body }) {
  const parts = []
  let last = 0
  for (const match of body.matchAll(TOKEN)) {
    if (match.index > last) parts.push(body.slice(last, match.index))
    parts.push(<span key={match.index} className="mention">@{match[1]}</span>)
    last = match.index + match[0].length
  }
  if (last < body.length) parts.push(body.slice(last))
  return <p>{parts}</p>
}

// A textarea that suggests people when typing "@". `base` is the task API path.
export function MentionTextarea({ base, ...props }) {
  const area = useRef(null)
  const listId = useId()
  const [options, setOptions] = useState([])
  const [active, setActive] = useState(0)
  const [query, setQuery] = useState(null)
  const latest = useRef(0)

  useEffect(() => {
    if (query === null) { setOptions([]); return }
    const request = ++latest.current
    const timer = setTimeout(async () => {
      try {
        const people = await api(base + '/mentionable?q=' + encodeURIComponent(query))
        if (request === latest.current) { setOptions(people); setActive(0) }
      } catch { if (request === latest.current) setOptions([]) }
    }, 150)
    return () => clearTimeout(timer)
  }, [query, base])

  const detect = () => {
    const field = area.current
    const before = field.value.slice(0, field.selectionStart)
    const match = /(?:^|\s)@([^\s@\[\]]{0,40})$/.exec(before)
    setQuery(match ? match[1] : null)
  }
  const choose = person => {
    const field = area.current
    const caret = field.selectionStart
    const before = field.value.slice(0, caret).replace(/@([^\s@\[\]]{0,40})$/, '')
    const insert = `@[${person.name}](mention:${person.id}) `
    const next = before + insert + field.value.slice(caret)
    // Use the native setter and an input event so React-controlled forms (autosave) notice the change.
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(field, next)
    field.dispatchEvent(new Event('input', { bubbles: true }))
    field.selectionStart = field.selectionEnd = before.length + insert.length
    setQuery(null)
    field.focus()
  }
  const open = query !== null && options.length > 0
  return <div className="mention-field">
    <textarea ref={area} {...props} aria-controls={open ? listId : undefined}
      onInput={event => { props.onInput?.(event); detect() }}
      onClick={detect}
      onBlur={event => { props.onBlur?.(event); setTimeout(() => setQuery(null), 120) }}
      onKeyDown={event => {
        props.onKeyDown?.(event)
        if (!open) return
        if (event.key === 'ArrowDown') { event.preventDefault(); setActive((active + 1) % options.length) }
        else if (event.key === 'ArrowUp') { event.preventDefault(); setActive((active + options.length - 1) % options.length) }
        else if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); choose(options[active]) }
        else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setQuery(null) }
      }} />
    {/* A textarea cannot be an ARIA combobox, so the highlighted suggestion is announced through a status region. */}
    <span className="sr-only" role="status">{open ? `${options[active]?.name} (${active + 1}/${options.length}). ` + t('Use the arrow keys and Enter to mention.', '방향키와 Enter로 선택하세요.', '矢印キーと Enter で選択します。') : ''}</span>
    {open && <ul id={listId} className="mention-list" aria-label={t('Mention a person', '사람 언급', '人をメンション')}>
      {options.map((person, index) => <li key={person.id} aria-current={index === active ? 'true' : undefined}
        onMouseDown={event => { event.preventDefault(); choose(person) }}>{person.name}</li>)}
    </ul>}
  </div>
}

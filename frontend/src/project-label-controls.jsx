import { useId, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { t } from './i18n'
import { MAX_LABELS, addLabel } from './project-labels'
import './project-labels.css'

const label = () => t('Project tags', '프로젝트 태그', 'プロジェクトタグ')

export function TagMenu({ trigger, label, tags, selected, setSelected, showNames = true }) {
  const active = tags.filter(tag => selected.includes(tag.id))
  return <details className="nav-tags" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
  }} onKeyDown={event => {
    if (event.key === 'Escape') {
      event.currentTarget.open = false
      trigger.current.focus()
    }
  }}>
    <summary ref={trigger} data-active={active.length > 0} title={active.map(tag => tag.name).join(', ')}>
      {label}{showNames && active.length > 0 && <> · <span className="nav-tag-name">{active[0].name}</span>{active.length > 1 && ' +' + (active.length - 1)}</>}
    </summary>
    {/* Focusable, so pressing a tag name keeps focus inside and the menu open. */}
    <div className="nav-tag-options" tabIndex={-1}>
      <small>{t("Match any selected tag", "선택한 태그 중 하나라도 일치", "選択したタグのいずれかに一致")}</small>
      {tags.map(tag => <label key={tag.id}>
        <input type="checkbox" checked={selected.includes(tag.id)} onChange={() =>
          setSelected(prev => prev.includes(tag.id) ? prev.filter(id => id !== tag.id) : [...prev, tag.id])} />
        <span>{tag.name}</span>
      </label>)}
    </div>
  </details>
}

export function LabelInput({ initial, suggestions, onChange }) {
  const [names, setNames] = useState(initial)
  const [text, setText] = useState('')
  const input = useRef(null)
  const id = useId()
  const full = names.length >= MAX_LABELS
  // Text that was typed but not yet added is reported too, so saving never drops it.
  function update(next, draft = '') {
    setNames(next)
    setText(draft)
    onChange(addLabel(next, draft, suggestions))
  }
  const available = suggestions.filter(name => !names.some(item => item.toLowerCase() === name.toLowerCase()))
  return <div className="label-field">
    <label htmlFor={id}>{label()}</label>
    {names.length > 0 && <ul className="label-chips">{names.map(name => <li key={name} className="label-chip">
      <span>{name}</span>
      <button type="button" aria-label={t(`Remove tag ${name}`, `${name} 태그 제거`, `タグ「${name}」を外す`)} onClick={() => {
        update(names.filter(item => item !== name), text)
        input.current.focus()
      }}><X size={13} /></button>
    </li>)}</ul>}
    <div className="label-entry">
      <input ref={input} id={id} list={id + '-options'} aria-describedby={id + '-hint'} maxLength={50} value={text} autoComplete="off" readOnly={full}
        onChange={event => update(names, event.target.value)}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing || !text.trim() || !['Enter', ','].includes(event.key)) return
          event.preventDefault()
          update(addLabel(names, text, suggestions))
        }} />
      <datalist id={id + '-options'}>{available.map(name => <option key={name} value={name} />)}</datalist>
      <button type="button" className="button secondary" disabled={full || !text.trim()} onClick={() => {
        update(addLabel(names, text, suggestions))
        input.current.focus()
      }}>{t('Add', '추가', '追加')}</button>
    </div>
    <small id={id + '-hint'} className="muted">{full
      ? t(`Up to ${MAX_LABELS} tags per project.`, `프로젝트당 태그는 최대 ${MAX_LABELS}개입니다.`, `タグは1プロジェクトにつき最大${MAX_LABELS}個です。`)
      : t('Group projects on the home and dashboard screens. Reuse an existing tag or type a new one.',
        '홈과 대시보드에서 프로젝트를 묶어 봅니다. 기존 태그를 고르거나 새로 입력하세요.',
        'ホームとダッシュボードでプロジェクトをまとめて表示します。既存のタグを選ぶか、新しく入力してください。')}</small>
  </div>
}

export function LabelList({ labels }) {
  if (!labels?.length) return null
  const rest = labels.slice(3)
  return <span className="label-chips">
    {labels.slice(0, 3).map(item => <span key={item.id} className="label-chip">{item.name}</span>)}
    {rest.length > 0 && <span className="label-chip" title={rest.map(item => item.name).join(', ')}>+{rest.length}</span>}
  </span>
}

export const clearFilterLabel = () => t('Clear all tag filters', '태그 필터 전체 해제', 'タグフィルターをすべて解除')

export function ProjectLabelFilter({ options, selected, setSelected, shown, total }) {
  const trigger = useRef(null)
  if (!options.length) return null
  const active = options.filter(item => selected.includes(item.id))
  function change(ids) {
    setSelected(ids)
    trigger.current.focus()
  }
  return <div className="label-filter" role="group" aria-label={t('Filter by project tag', '프로젝트 태그 필터', 'プロジェクトタグで絞り込み')}>
    <TagMenu showNames={false} trigger={trigger} label={label()} tags={options} selected={selected} setSelected={setSelected} />
    {active.length > 0 && <>
      <button type="button" className="button secondary label-clear" onClick={() => change([])}>{clearFilterLabel()}</button>
      {active.map(item => <span key={item.id} className="label-chip selected"><span>{item.name}</span>
        <button type="button" aria-label={t(`Remove filter ${item.name}`, `${item.name} 필터 해제`, `フィルター「${item.name}」を解除`)}
          onClick={() => change(selected.filter(id => id !== item.id))}><X size={13} /></button></span>)}
    </>}
    <small role="status" className="muted">{active.length > 0 && t(`${shown} of ${total} projects`, `전체 ${total}개 중 ${shown}개`, `${total}件中${shown}件`)}</small>
  </div>
}

import { isGroup } from './task-kind'
import React, { useCallback, useEffect, useId, useMemo, useState } from 'react'
import { Pause, Play, Plus, Repeat, Trash2 } from 'lucide-react'
import { api } from './api'
import { t } from './i18n'
import { Dialog } from './ui'
import { WEEKDAYS, buildCron, parseCron } from './recurrence'

const stamp = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const when = value => value ? stamp.format(new Date(value)) : '—'
const today = () => new Date().toLocaleDateString('en-CA')
const browserZone = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' } catch { return 'UTC' } }
const zones = () => { try { return Intl.supportedValuesOf('timeZone') } catch { return ['UTC'] } }
const weekdayName = day => new Date(2024, 0, 7 + day).toLocaleDateString(undefined, { weekday: 'long' })   // 2024-01-07 is a Sunday

function describe(expression) {
  const { frequency, time, weekday, monthDay } = parseCron(expression)
  if (frequency === 'daily') return t('Every day at ', '매일 ', '毎日 ') + time
  if (frequency === 'weekdays') return t('Every weekday at ', '평일마다 ', '平日 ') + time
  if (frequency === 'weekly') return t('Every ', '매주 ', '毎週 ') + weekdayName(weekday) + t(' at ', ' ', ' ') + time
  if (frequency === 'monthly') return t('Day ', '매월 ', '毎月') + monthDay + t(' of every month at ', '일 ', '日 ') + time
  return expression
}

// Stored reasons are codes so they can be shown in the reader's language.
const reasons = {
  project_archived: t('Skipped: the project is archived.', '건너뜀: 프로젝트가 보관되어 있습니다.', 'スキップ: プロジェクトがアーカイブされています。'),
  previous_open: t('Skipped: the previous task is not finished yet.', '건너뜀: 이전 작업이 아직 끝나지 않았습니다.', 'スキップ: 前回のタスクがまだ完了していません。'),
  author_missing: t('Stopped: the rule’s author no longer exists.', '중지됨: 규칙 작성자가 더 이상 없습니다.', '停止: ルールの作成者が存在しません。'),
  author_no_access: t('Stopped: the rule’s author no longer has developer access.', '중지됨: 규칙 작성자가 더 이상 개발자 권한이 없습니다.', '停止: ルールの作成者が開発者権限を失いました。'),
  template_missing: t('Stopped: the template was deleted.', '중지됨: 템플릿이 삭제되었습니다.', '停止: テンプレートが削除されました。'),
  create_retrying: t('Could not create the tasks. Trying again shortly.', '작업을 만들지 못했습니다. 잠시 후 다시 시도합니다.', 'タスクを作成できませんでした。まもなく再試行します。'),
  schedule_invalid: t('Stopped: the schedule or time zone is no longer valid.', '중지됨: 일정이나 시간대가 더 이상 유효하지 않습니다.', '停止: スケジュールまたはタイムゾーンが無効になりました。'),
  create_failed: t('The last run could not create its tasks.', '마지막 실행에서 작업을 만들지 못했습니다.', '前回の実行でタスクを作成できませんでした。'),
}

function Notice({ notice }) {
  if (!notice) return null
  return notice.error ? <p role="alert" className="error">{notice.text}</p> : <p role="status" className="rec-ok">{notice.text}</p>
}

function Templates({ path, tasks, onChanged, say, notice }) {
  const [list, setList] = useState(null)
  const [using, setUsing] = useState(null)
  const [startDate, setStartDate] = useState(today())
  const [source, setSource] = useState('')
  const sourceIsGroup = isGroup(tasks.find(task => String(task.id) === source))
  const [name, setName] = useState('')
  const [includeDates, setIncludeDates] = useState(true)
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => api(path + '/templates').then(setList).catch(e => say(e.message, true)), [path, say])
  useEffect(() => { load() }, [load])

  async function run(action, success) {
    setBusy(true)
    try { const result = await action(); say(success(result)); await load(); return result } catch (failure) { say(failure.message, true) } finally { setBusy(false) }
  }
  const create = event => { event.preventDefault(); run(async () => { const result = await api(path + '/templates/from-task', { method: 'POST', body: { name, task_id: +source, include_dates: includeDates } }); setName(''); setSource(''); return result },
    () => t('Template saved.', '템플릿을 저장했습니다.', 'テンプレートを保存しました。')) }
  const apply = (item, event) => { event.preventDefault(); run(async () => { const result = await api(path + '/templates/' + item.id + '/apply', { method: 'POST', body: { start_date: startDate } }); setUsing(null); onChanged(); return result },
    result => t('Items created ', '생성한 항목 ', '作成した項目 ') + item.item_count) }
  async function rename(item) {
    const next = window.prompt(t('New template name', '새 템플릿 이름', '新しいテンプレート名'), item.name)?.trim()
    if (!next || next === item.name) return
    run(async () => { const detail = await api(path + '/templates/' + item.id); await api(path + '/templates/' + item.id, { method: 'PUT', body: { name: next, items: detail.items } }) }, () => t('Template renamed.', '템플릿 이름을 바꿨습니다.', 'テンプレート名を変更しました。'))
  }
  const remove = item => { if (window.confirm(t('Delete this template?', '이 템플릿을 삭제할까요?', 'このテンプレートを削除しますか？'))) run(() => api(path + '/templates/' + item.id, { method: 'DELETE' }), () => t('Template deleted.', '템플릿을 삭제했습니다.', 'テンプレートを削除しました。')) }

  return <div className="rec-section">
    <Notice notice={notice} />
    {!list && !notice?.error && <p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}
    {list && !list.length && <p className="muted">{t('No templates yet. Save a task and its subtasks below to reuse them.', '아직 템플릿이 없습니다. 아래에서 작업과 하위 작업을 저장해 재사용하세요.', 'テンプレートはまだありません。下でタスクとサブタスクを保存して再利用できます。')}</p>}
    <ul className="rec-list">
      {list?.map(item => <li key={item.id} className="rec-item">
        <div className="rec-main"><strong>{item.name}</strong>
          <small>{item.item_count}{t(' items', '개 항목', '件の項目')}{item.created_by_name ? ' · ' + item.created_by_name : ''}</small></div>
        <div className="rec-actions">
          <button type="button" className="button secondary" disabled={busy} onClick={() => { setUsing(using === item.id ? null : item.id); setStartDate(today()) }} aria-expanded={using === item.id}>{t('Create tasks', '작업 만들기', 'タスクを作成')}</button>
          {item.can_edit && <><button type="button" className="button secondary" disabled={busy} onClick={() => rename(item)} aria-label={t('Rename ', '이름 변경: ', '名前変更: ') + item.name}>{t('Rename', '이름 변경', '名前変更')}</button>
            <button type="button" className="icon-button" disabled={busy} onClick={() => remove(item)} aria-label={t('Delete ', '삭제: ', '削除: ') + item.name}><Trash2 size={17} /></button></>}
        </div>
        {using === item.id && <form className="rec-inline form" onSubmit={event => apply(item, event)}>
          <label>{t('Start date', '시작일', '開始日')}<input type="date" required value={startDate} onChange={e => setStartDate(e.target.value)} /></label>
          <p className="muted">{t('Dates in the template are shifted from this day.', '템플릿의 날짜가 이 날을 기준으로 이동합니다.', 'テンプレートの日付はこの日を基準にずれます。')}</p>
          <button className="button primary" disabled={busy}>{t('Create', '만들기', '作成')}</button>
        </form>}
      </li>)}
    </ul>
    <form className="rec-card form" onSubmit={create}>
      <h3>{t('Save a task as a template', '작업을 템플릿으로 저장', 'タスクをテンプレートとして保存')}</h3>
      <label>{t('Task', '작업', 'タスク')}<select required value={source} onChange={e => { setSource(e.target.value); if (!name) setName(tasks.find(task => String(task.id) === e.target.value)?.title || '') }}>
        <option value="">{t('Choose a task', '작업 선택', 'タスクを選択')}</option>
        {tasks.map(task => <option key={task.id} value={task.id}>{(isGroup(task) ? t('[Group] ', '[그룹] ', '[グループ] ') : task.is_leaf ? '' : '▸ ') + task.title}</option>)}</select></label>
      <p className="muted">{t('Its subtasks are included. ▸ marks tasks that have subtasks.', '하위 작업도 함께 저장됩니다. ▸는 하위 작업이 있는 작업입니다.', 'サブタスクも含まれます。▸はサブタスクを持つタスクです。')}</p>
      <label>{t('Template name', '템플릿 이름', 'テンプレート名')}<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label>
      <label className="rec-check"><input type="checkbox" checked={includeDates} onChange={e => setIncludeDates(e.target.checked)} />{sourceIsGroup
        ? t('Keep offsets from the earliest subtask date', '가장 이른 하위 일정 기준으로 날짜 간격 유지', '最も早いサブタスクの日付を基準に日程を保持')
        : t('Keep the schedule as days from the top task’s start', '일정을 최상위 작업 시작일 기준 일수로 유지', 'スケジュールを最上位タスクの開始日からの日数で保持')}</label>
      <button className="button primary" disabled={busy || !source || !name.trim()}>{t('Save template', '템플릿 저장', 'テンプレートを保存')}</button>
    </form>
  </div>
}

const blank = { name: '', mode: 'task', title: '', description: '', priority: 'normal', due_offset_days: 0, template_id: '', skip_if_open: false,
  timezone: browserZone(), frequency: 'weekly', time: '09:00', weekday: 1, monthDay: 1, custom: '' }

function RuleForm({ path, rule, templates, onSaved, cancel }) {
  const id = useId()
  const [form, setForm] = useState(() => rule ? { ...blank, name: rule.name, mode: rule.template_id ? 'template' : 'task', title: rule.title || '', description: rule.description || '',
    priority: rule.priority, due_offset_days: rule.due_offset_days ?? 0, template_id: rule.template_id || '', skip_if_open: rule.skip_if_open, timezone: rule.timezone, ...parseCron(rule.cron) } : blank)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const set = (key, value) => setForm(current => ({ ...current, [key]: value }))
  const cron = useMemo(() => buildCron(form), [form.frequency, form.time, form.weekday, form.monthDay, form.custom])
  useEffect(() => {
    if (!cron) { setPreview(null); return }
    const controller = new AbortController()
    const timer = setTimeout(() => api(path + '/recurring/preview?cron=' + encodeURIComponent(cron) + '&timezone=' + encodeURIComponent(form.timezone), { signal: controller.signal })
      .then(result => setPreview({ runs: result.runs })).catch(failure => { if (failure.name !== 'AbortError') setPreview({ error: failure.message }) }), 350)
    return () => { clearTimeout(timer); controller.abort() }
  }, [cron, form.timezone, path])

  async function submit(event) {
    event.preventDefault(); setSaving(true); setError('')
    const body = { name: form.name, cron, timezone: form.timezone, skip_if_open: form.skip_if_open,
      ...(form.mode === 'template' ? { template_id: +form.template_id, title: null } : { template_id: null, title: form.title, description: form.description, priority: form.priority, due_offset_days: +form.due_offset_days || 0 }) }
    try {
      await api(path + '/recurring' + (rule ? '/' + rule.id : ''), { method: rule ? 'PATCH' : 'POST', body })
      onSaved(rule ? t('Rule saved.', '규칙을 저장했습니다.', 'ルールを保存しました。') : t('Rule created.', '규칙을 만들었습니다.', 'ルールを作成しました。'))
    } catch (failure) { setError(failure.message) } finally { setSaving(false) }
  }

  return <form className="rec-card form" onSubmit={submit} aria-labelledby={id + 'h'}>
    <h3 id={id + 'h'}>{rule ? t('Edit recurring rule', '반복 규칙 수정', '繰り返しルールを編集') : t('New recurring rule', '새 반복 규칙', '新しい繰り返しルール')}</h3>
    <label>{t('Rule name', '규칙 이름', 'ルール名')}<input required maxLength={120} value={form.name} onChange={e => set('name', e.target.value)} /></label>
    <fieldset className="rec-fieldset"><legend>{t('What to create', '만들 내용', '作成する内容')}</legend>
      <label className="rec-check"><input type="radio" name={id + 'mode'} checked={form.mode === 'task'} onChange={() => set('mode', 'task')} />{t('A single task', '작업 하나', 'タスク1件')}</label>
      <label className="rec-check"><input type="radio" name={id + 'mode'} checked={form.mode === 'template'} onChange={() => set('mode', 'template')} disabled={!templates.length} />{t('Tasks from a template', '템플릿의 작업들', 'テンプレートのタスク')}{!templates.length && <span className="muted"> ({t('no templates yet', '템플릿 없음', 'テンプレートなし')})</span>}</label>
    </fieldset>
    {form.mode === 'task' ? <>
      <label>{t('Task title', '작업 제목', 'タスク名')}<input required maxLength={120} value={form.title} onChange={e => set('title', e.target.value)} /></label>
      <label>{t('Description', '설명', '説明')}<textarea rows={2} maxLength={2000} value={form.description} onChange={e => set('description', e.target.value)} /></label>
      <div className="rec-row">
        <label>{t('Priority', '우선순위', '優先度')}<select value={form.priority} onChange={e => set('priority', e.target.value)}><option value="high">{t('High')}</option><option value="normal">{t('Normal')}</option><option value="low">{t('Low')}</option></select></label>
        <label>{t('Due after (days)', '마감까지 (일)', '期限までの日数')}<input type="number" min={0} max={3650} value={form.due_offset_days} onChange={e => set('due_offset_days', e.target.value)} /></label>
      </div>
      <p className="muted">{t('Starts on the day it is created; 0 means due the same day.', '생성된 날 시작하며 0이면 당일 마감입니다.', '作成した日に開始し、0なら当日が期限です。')}</p>
    </> : <label>{t('Template', '템플릿', 'テンプレート')}<select required value={form.template_id} onChange={e => set('template_id', e.target.value)}>
      <option value="">{t('Choose a template', '템플릿 선택', 'テンプレートを選択')}</option>{templates.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
    <fieldset className="rec-fieldset"><legend>{t('Schedule', '일정', 'スケジュール')}</legend>
      <div className="rec-row">
        <label>{t('Repeat', '반복', '繰り返し')}<select value={form.frequency} onChange={e => set('frequency', e.target.value)}>
          <option value="daily">{t('Every day', '매일', '毎日')}</option><option value="weekdays">{t('Every weekday', '평일마다', '平日')}</option>
          <option value="weekly">{t('Every week', '매주', '毎週')}</option><option value="monthly">{t('Every month', '매월', '毎月')}</option><option value="custom">{t('Cron expression', 'cron 표현식', 'cron 式')}</option></select></label>
        {form.frequency === 'weekly' && <label>{t('On', '요일', '曜日')}<select value={form.weekday} onChange={e => set('weekday', +e.target.value)}>{WEEKDAYS.map(day => <option key={day} value={day}>{weekdayName(day)}</option>)}</select></label>}
        {form.frequency === 'monthly' && <label>{t('Day of month', '날짜', '日付')}<input type="number" min={1} max={31} value={form.monthDay} onChange={e => set('monthDay', +e.target.value || 1)} /></label>}
        {form.frequency !== 'custom' && <label>{t('At', '시각', '時刻')}<input type="time" required value={form.time} onChange={e => set('time', e.target.value)} /></label>}
      </div>
      {form.frequency === 'custom' && <label>{t('Cron expression', 'cron 표현식', 'cron 式')}<input required className="rec-mono" maxLength={100} value={form.custom} onChange={e => set('custom', e.target.value)} placeholder="0 9 * * mon" aria-describedby={id + 'c'} />
        <small id={id + 'c'} className="muted">{t('Five fields: minute hour day-of-month month day-of-week. At most once an hour.', '다섯 칸: 분 시 일 월 요일. 한 시간에 한 번까지만 가능합니다.', '5項目: 分 時 日 月 曜日。1時間に1回まで。')}</small></label>}
      <label>{t('Time zone', '시간대', 'タイムゾーン')}<input required list={id + 'z'} maxLength={64} value={form.timezone} onChange={e => set('timezone', e.target.value)} /></label>
      <datalist id={id + 'z'}>{zones().map(zone => <option key={zone} value={zone} />)}</datalist>
      <div className="rec-preview" aria-live="polite">
        {preview?.error && <p role="alert" className="error">{preview.error}</p>}
        {preview?.runs && <><strong>{t('Next runs', '다음 실행', '次回の実行')}</strong><ul>{preview.runs.map(run => <li key={run}>{when(run)}</li>)}</ul>
          <small className="muted rec-mono">{cron} · {form.timezone}</small></>}
      </div>
    </fieldset>
    <label className="rec-check"><input type="checkbox" checked={form.skip_if_open} onChange={e => set('skip_if_open', e.target.checked)} /><span>{t('Skip a run while the previous task is still open', '이전 작업이 끝나지 않았으면 이번 실행 건너뛰기', '前回のタスクが未完了の間は実行をスキップ')}
      <small className="muted">{t('Off: a new task is created every time.', '끄면 매번 새 작업을 만듭니다.', 'オフの場合は毎回新しいタスクを作成します。')}</small></span></label>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="rec-form-actions"><button type="button" className="button secondary" onClick={cancel}>{t('Cancel', '취소', 'キャンセル')}</button>
      <button className="button primary" disabled={saving || preview?.error}>{rule ? t('Save', '저장', '保存') : t('Create rule', '규칙 만들기', 'ルールを作成')}</button></div>
  </form>
}

function Rules({ path, onChanged, say, notice }) {
  const [rules, setRules] = useState(null)
  const [templates, setTemplates] = useState([])
  const [editing, setEditing] = useState(null)     // null, 'new' or a rule
  const [busy, setBusy] = useState(false)
  const load = useCallback(() => Promise.all([api(path + '/recurring'), api(path + '/templates')]).then(([r, tpl]) => { setRules(r); setTemplates(tpl) }).catch(e => say(e.message, true)), [path, say])
  useEffect(() => { load() }, [load])
  async function run(action, success) {
    setBusy(true)
    try { await action(); say(success); await load() } catch (failure) { say(failure.message, true) } finally { setBusy(false) }
  }
  const toggle = rule => run(() => api(path + '/recurring/' + rule.id, { method: 'PATCH', body: { enabled: !rule.enabled } }), rule.enabled ? t('Rule paused.', '규칙을 일시 중지했습니다.', 'ルールを一時停止しました。') : t('Rule resumed.', '규칙을 다시 시작했습니다.', 'ルールを再開しました。'))
  const now = rule => run(async () => { await api(path + '/recurring/' + rule.id + '/run', { method: 'POST' }); onChanged() }, t('Tasks created.', '작업을 만들었습니다.', 'タスクを作成しました。'))
  const remove = rule => { if (window.confirm(t('Delete this rule? Tasks it already created stay.', '이 규칙을 삭제할까요? 이미 만든 작업은 남습니다.', 'このルールを削除しますか？作成済みのタスクは残ります。'))) run(() => api(path + '/recurring/' + rule.id, { method: 'DELETE' }), t('Rule deleted.', '규칙을 삭제했습니다.', 'ルールを削除しました。')) }
  const saved = message => { setEditing(null); say(message); load() }

  if (editing) return <div className="rec-section"><RuleForm path={path} rule={editing === 'new' ? null : editing} templates={templates} onSaved={saved} cancel={() => setEditing(null)} /></div>
  return <div className="rec-section">
    <div className="rec-toolbar"><button type="button" className="button primary" onClick={() => { say(''); setEditing('new') }}><Plus size={16} />{t('New rule', '새 규칙', '新しいルール')}</button></div>
    <Notice notice={notice} />
    {!rules && !notice?.error && <p role="status" className="muted">{t('Loading…', '불러오는 중…', '読み込み中…')}</p>}
    {rules && !rules.length && <p className="muted">{t('No recurring rules yet. Create one to have tasks added automatically, such as a weekly report.', '아직 반복 규칙이 없습니다. 주간 보고처럼 작업이 자동으로 추가되도록 규칙을 만드세요.', '繰り返しルールはまだありません。週次報告のようなタスクを自動作成するにはルールを作成してください。')}</p>}
    <ul className="rec-list">
      {rules?.map(rule => <li key={rule.id} className={'rec-item' + (rule.enabled ? '' : ' paused')}>
        <div className="rec-main">
          <strong>{rule.name} <span className={'rec-state ' + (rule.enabled ? 'on' : 'off')}>{rule.enabled ? t('Active', '사용 중', '有効') : t('Paused', '일시 중지', '一時停止')}</span></strong>
          <small>{rule.template_name ? t('Template: ', '템플릿: ', 'テンプレート: ') + rule.template_name : t('Task: ', '작업: ', 'タスク: ') + rule.title}{rule.skip_if_open ? ' · ' + t('skips while open', '미완료 시 건너뜀', '未完了ならスキップ') : ''}</small>
          <small title={rule.cron}>{describe(rule.cron)} · {rule.timezone}</small>
          <small>{rule.enabled ? t('Next run: ', '다음 실행: ', '次回: ') + when(rule.next_run_at) : ''}{rule.enabled ? ' · ' : ''}{t('Last run: ', '마지막 실행: ', '前回: ')}{when(rule.last_run_at)}{rule.created_by_name ? ' · ' + rule.created_by_name : ''}</small>
          {rule.last_error && <small role="status" className="rec-warning">{reasons[rule.last_error] || rule.last_error}</small>}
        </div>
        <div className="rec-actions">
          <button type="button" className="button secondary" disabled={busy} onClick={() => now(rule)} aria-label={t('Run now: ', '지금 실행: ', '今すぐ実行: ') + rule.name}><Play size={15} />{t('Run now', '지금 실행', '今すぐ実行')}</button>
          {rule.can_edit && <>
            <button type="button" className="button secondary" disabled={busy} onClick={() => toggle(rule)} aria-label={(rule.enabled ? t('Pause ', '일시 중지: ', '一時停止: ') : t('Resume ', '다시 시작: ', '再開: ')) + rule.name}>{rule.enabled ? <Pause size={15} /> : <Repeat size={15} />}{rule.enabled ? t('Pause', '일시 중지', '一時停止') : t('Resume', '다시 시작', '再開')}</button>
            <button type="button" className="button secondary" disabled={busy} onClick={() => { say(''); setEditing(rule) }} aria-label={t('Edit ', '수정: ', '編集: ') + rule.name}>{t('Edit', '수정', '編集')}</button>
            <button type="button" className="icon-button" disabled={busy} onClick={() => remove(rule)} aria-label={t('Delete ', '삭제: ', '削除: ') + rule.name}><Trash2 size={17} /></button></>}
        </div>
      </li>)}
    </ul>
  </div>
}

export function RecurringDialog({ path, tasks, close, onChanged }) {
  const [tab, setTab] = useState('rules')
  const [notice, setNotice] = useState(null)
  const say = useCallback((text, error = false) => setNotice(text ? { text, error } : null), [])
  const choose = next => { setNotice(null); setTab(next) }
  return <Dialog title={t('Recurring tasks & templates', '반복 작업·템플릿', '繰り返しタスク・テンプレート')} close={close}>
    <div className="recurring-panel">
      <nav className="rec-tabs" aria-label={t('Sections', '구역', 'セクション')}>
        <button type="button" aria-current={tab === 'rules' ? 'page' : undefined} onClick={() => choose('rules')}>{t('Recurring rules', '반복 규칙', '繰り返しルール')}</button>
        <button type="button" aria-current={tab === 'templates' ? 'page' : undefined} onClick={() => choose('templates')}>{t('Templates', '템플릿', 'テンプレート')}</button>
      </nav>
      {tab === 'rules' ? <Rules path={path} onChanged={onChanged} say={say} notice={notice} /> : <Templates path={path} tasks={tasks} onChanged={onChanged} say={say} notice={notice} />}
    </div>
  </Dialog>
}

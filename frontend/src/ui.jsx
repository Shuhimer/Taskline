import { t } from './i18n'
import { Circle, Clock3, CheckCircle2, Ban, X, MessageSquare } from 'lucide-react'
import { useId, useRef, useLayoutEffect } from 'react'

export const statuses = [
  { id: 'todo', label: t("To do"), icon: Circle },
  { id: 'doing', label: t("In progress"), icon: Clock3 },
  { id: 'done', label: t("Done"), icon: CheckCircle2 },
  { id: 'rejected', label: t("Rejected", "반려", "却下"), icon: Ban },
]

export const priorityLabels = { high: t("High"), normal: t("Normal"), low: t("Low") }

export const taskCode = (id) => 'TASK-' + String(id).padStart(3, '0')

export function Brand({ openHome }) {
  const content = <><img src="/mark.svg" alt="" /><span>Taskline</span></>
  return openHome ? <button className="brand brand-home" type="button" aria-label={t("Taskline home")} onClick={openHome}>{content}</button> : <div className="brand">{content}</div>
}

export function Avatar({ name, id }) {
  const initial = name?.trim().slice(0, 1).toUpperCase() || '?'
  return <span className={'avatar tone-' + ((id ?? 0) % 6)} aria-hidden="true">{initial}</span>
}

export function TaskStatus({ status }) {
  const item = statuses.find(({ id }) => id === status)
  return <span className={'status-pill ' + status}><item.icon size={13} />{item.label}</span>
}

export function Progress({ value, label }) {
  return <progress className="progress" value={value} max="100" aria-label={label} />
}

export function Dialog({ title, children, close, headerAction, agentAccessible = false }) {
  const titleId = useId()
  const ref = useRef(null)
  useLayoutEffect(() => {
    const dialog = ref.current
    const trigger = document.activeElement
    return () => {
      if (dialog.open) dialog.close()
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({ preventScroll: true })
    }
  }, [])
  useLayoutEffect(() => {
    const dialog = ref.current
    if (dialog.open) dialog.close()
    if (agentAccessible) dialog.show()
    else dialog.showModal()
  }, [agentAccessible])
  return (
    <dialog ref={ref} aria-labelledby={titleId} className={agentAccessible ? 'task-dialog-with-agent' : undefined}
      onKeyDown={event => { if (agentAccessible && event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); event.stopPropagation(); close() } }}
      onCancel={(event) => { event.preventDefault(); close() }}>
      <div className="dialog-heading">
        <h2 id={titleId}>{title}</h2>{headerAction}
        <button type="button" className="icon-button" onClick={close} aria-label={t("Close")}><X size={21} /></button>
      </div>
      {children}
    </dialog>
  )
}

export const isClosed = task => ['done', 'rejected'].includes(task.status)

export function IncludeClosed({ checked, change }) {
  return <label className="leaf-filter"><input type="checkbox" checked={checked} onChange={e => change(e.target.checked)} />{t("Include done and rejected")}</label>
}

export function Empty({ icon: Icon, title, text, action }) {
  return <div className="empty-state"><span className="empty-icon"><Icon size={28} /></span><h2>{title}</h2><p>{text}</p>{action}</div>
}

export function AgentButton({ openAgent, expanded }) {
  return <button className="button agent-launch" aria-controls="task-agent-panel" aria-expanded={!!expanded} onClick={openAgent}><MessageSquare size={17} />{t("AI agent")}</button>
}

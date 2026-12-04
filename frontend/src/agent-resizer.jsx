import './agent-layout.css'
import React, { useLayoutEffect, useRef, useState } from 'react'
import { t } from './i18n'

const preferenceKey = 'taskline.agentPanelWidth'

function savedWidth() {
  try {
    const value = Number(localStorage.getItem(preferenceKey))
    return Number.isFinite(value) && value > 0 ? value : null
  } catch {
    return null
  }
}

export function AgentResizer() {
  const handle = useRef(null)
  const drag = useRef(null)
  const [preferred, setPreferred] = useState(savedWidth)
  const [viewport, setViewport] = useState(() => document.documentElement.clientWidth)
  const desktop = viewport >= 1100
  const minimum = Math.min(320, viewport)
  const maximum = desktop ? Math.min(960, Math.floor(viewport * 0.52)) : viewport
  const initial = desktop ? Math.min(432, Math.round(viewport * 0.27)) : 384
  const clamp = value => Math.min(maximum, Math.max(minimum, value))
  const width = clamp(preferred ?? initial)

  useLayoutEffect(() => {
    const update = () => setViewport(document.documentElement.clientWidth)
    window.addEventListener('resize', update)
    update()
    return () => window.removeEventListener('resize', update)
  }, [])

  useLayoutEffect(() => {
    const shell = handle.current.closest('.app-shell')
    shell.style.setProperty('--agent-width', width + 'px')
    return () => shell.style.removeProperty('--agent-width')
  }, [width])

  function save(value) {
    setPreferred(value)
    try {
      localStorage.setItem(preferenceKey, String(value))
    } catch {
      // Resizing also works when browser storage is unavailable.
    }
  }

  function finish(event) {
    const start = drag.current
    if (!start || start.pointerId !== event.pointerId) return
    drag.current = null
    if (event.type === 'pointerup') save(clamp(start.width + start.x - event.clientX))
    else setPreferred(start.preferred)
  }

  const label = t('Resize AI panel', 'AI 패널 너비 조절', 'AI パネルの幅を変更')
  return <div ref={handle} className="agent-resizer" role="separator" tabIndex={0}
    aria-label={label} title={label} aria-orientation="vertical" aria-controls="task-agent-panel"
    aria-valuemin={minimum} aria-valuemax={maximum} aria-valuenow={width} aria-valuetext={width + ' px'}
    onPointerDown={event => {
      if (!event.isPrimary || event.button !== 0) return
      event.currentTarget.focus({ preventScroll: true })
      event.currentTarget.setPointerCapture(event.pointerId)
      drag.current = { pointerId: event.pointerId, x: event.clientX, width, preferred }
      event.preventDefault()
    }}
    onPointerMove={event => {
      const start = drag.current
      if (start?.pointerId === event.pointerId) setPreferred(clamp(start.width + start.x - event.clientX))
    }}
    onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish}
    onKeyDown={event => {
      const step = event.shiftKey ? 64 : 16
      const sizes = { ArrowLeft: width + step, ArrowRight: width - step, Home: minimum, End: maximum }
      if (!Object.hasOwn(sizes, event.key)) return
      event.preventDefault()
      save(clamp(sizes[event.key]))
    }} />
}

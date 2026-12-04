import { useCallback, useEffect, useRef, useState } from 'react'
import { t } from './i18n'

function protectDraft(event) {
  event.preventDefault()
  event.returnValue = ''
}

export function useWikiNavigation() {
  const saveDraft = useRef(null)
  const continuation = useRef(null)
  const [prompt, setPrompt] = useState(false)
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)

  const onDirtyChange = useCallback(save => {
    saveDraft.current = save
    if (save) window.addEventListener('beforeunload', protectDraft)
    else window.removeEventListener('beforeunload', protectDraft)
  }, [])
  useEffect(() => () => window.removeEventListener('beforeunload', protectDraft), [])
  const requestLeave = useCallback((proceed, cancel) => {
    if (!saveDraft.current) return proceed()
    continuation.current = { proceed, cancel }
    setPrompt(true)
  }, [])

  const confirmLeave = useCallback(() => new Promise(resolve => {
    requestLeave(() => resolve(true), () => resolve(false))
  }), [requestLeave])

  function finish(proceed) {
    if (savingRef.current) return
    const action = continuation.current
    continuation.current = null
    setPrompt(false)
    if (proceed) action?.proceed()
    else action?.cancel?.()
  }
  const dismiss = () => finish(false)
  const leave = () => finish(true)
  async function save() {
    if (savingRef.current) return
    savingRef.current = true
    setSaving(true)
    let success = false
    try {
      success = !saveDraft.current || await saveDraft.current()
    } finally {
      savingRef.current = false
      setSaving(false)
      if (success) leave()
      else dismiss() // The editor displays validation or conflict details.
    }
  }
  return { onDirtyChange, requestLeave, confirmLeave, saveDraft, prompt, saving, dismiss, leave, save }
}

export function WikiLeavePrompt({ navigation, Dialog }) {
  if (!navigation.prompt) return null
  return <Dialog title={t('Unsaved wiki changes', '저장하지 않은 위키 변경 사항', '未保存のWikiの変更')} close={navigation.dismiss}>
    <p>{t('Save your draft before leaving this page?', '이 페이지를 떠나기 전에 초안을 저장할까요?', 'このページを離れる前に下書きを保存しますか？')}</p>
    <div className="form-actions">
      <button className="button secondary" disabled={navigation.saving} onClick={navigation.dismiss} autoFocus>{t('Keep editing', '계속 편집', '編集を続ける')}</button>
      <button className="button secondary" disabled={navigation.saving} onClick={navigation.leave}>{t('Discard changes', '변경 사항 버리기', '変更を破棄')}</button>
      <button className="button primary" disabled={navigation.saving} onClick={navigation.save}>{t('Save draft', '초안 저장', '下書きを保存')}</button>
    </div>
  </Dialog>
}

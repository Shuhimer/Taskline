import { useEffect, useState } from 'react'
import { api } from './api.js'
import { t } from './i18n.js'

export function useProjectAI(path, active) {
  const [settings, setSettings] = useState(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    setSettings(null)
    setError('')
    if (!active) return
    const controller = new AbortController()
    const { signal } = controller
    api(path + '/ai-settings', { signal }).then(result => {
      if (!signal.aborted) setSettings(result)
    }).catch(failure => {
      if (!signal.aborted) setError(failure.message)
    })
    return () => controller.abort()
  }, [path, active, attempt])
  async function save(changes) {
    setSettings(await api(path + '/ai-settings', { method: 'PUT', body: changes }))
  }
  return { settings, error, save, retry: () => setAttempt(value => value + 1) }
}

export function aiChanges(settings, draft) {
  const changes = {}
  if (settings?.can_manage_document_ai && draft.document_ai_enabled !== undefined && draft.document_ai_enabled !== settings.document_ai_enabled) {
    changes.document_ai_enabled = draft.document_ai_enabled
  }
  if (settings?.can_manage_wiki && draft.wiki_enabled !== undefined && draft.wiki_enabled !== settings.wiki_enabled) {
    changes.wiki_enabled = draft.wiki_enabled
  }
  if (typeof settings?.document_mcp_enabled === 'boolean' && typeof draft.document_mcp_enabled === 'boolean' &&
      draft.document_mcp_enabled !== settings.document_mcp_enabled) {
    changes.document_mcp_enabled = draft.document_mcp_enabled
  }
  return changes
}

export function generationHint(settings, documentsEnabled) {
  if (!settings) return t('Checking AI settings…', 'AI 설정 확인 중…', 'AI 設定を確認中…')
  if (!documentsEnabled) return t('Enable project documents in Project settings → Features.', '프로젝트 설정 → 기능관리에서 프로젝트 문서를 켜세요.', 'プロジェクト設定 → 機能管理でプロジェクト文書を有効にしてください。')
  if (!settings.document_ai_enabled) return settings.can_manage_document_ai
    ? t('Enable AI access to documents in Project settings → Features.', '프로젝트 설정 → 기능관리에서 AI 문서 접근을 허용하세요.', 'プロジェクト設定 → 機能管理で AI の文書へのアクセスを許可してください。')
    : t('Ask a system administrator to allow AI access to documents in Project settings → Features.', '전체 관리자에게 프로젝트 설정 → 기능관리에서 AI 문서 접근을 허용해 달라고 요청하세요.', 'システム管理者にプロジェクト設定 → 機能管理で AI の文書へのアクセスを許可するよう依頼してください。')
  if (!settings.wiki_enabled) return t('Enable project overview generation in Project settings → Features.', '프로젝트 설정 → 기능관리에서 프로젝트 개요 생성을 켜세요.', 'プロジェクト設定 → 機能管理でプロジェクト概要の生成を有効にしてください。')
  if (!settings.model_configured) return t('Ask a server administrator to configure the AI model.', '서버 관리자에게 AI 모델 설정을 요청하세요.', 'サーバー管理者に AI モデルの設定を依頼してください。')
  return ''
}

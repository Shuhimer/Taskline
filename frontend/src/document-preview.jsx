import React, { useEffect, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { t } from './i18n'

const plugins = [remarkGfm]
const components = {
  // Never fetch embedded resources from an uploaded file.
  img: ({ alt }) => alt || null,
  a: ({ href, children }) => /^https?:\/\//i.test(href)
    ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : children,
  h1: ({ children }) => <h4>{children}</h4>,
  h2: ({ children }) => <h5>{children}</h5>,
}

export function previewKind(version) {
  const name = version?.filename || ''
  if (/\.(png|jpe?g|gif|webp)$/i.test(name)) return 'image'
  if (/\.(md|markdown)$/i.test(name)) return 'markdown'
  return null
}

export function DocumentPreview({ path, id, version, kind }) {
  const url = '/api' + path + '/documents/' + id + '/versions/' + version.id + '/download'
  const [failed, setFailed] = useState(false)
  const [body, setBody] = useState(null)
  const [attempt, setAttempt] = useState(0)
  // Bound main-thread GFM parsing. Larger files still have indexed passages and a download.
  const tooLarge = kind === 'markdown' && version.size_bytes > 256 * 1024
  useEffect(() => {
    if (kind !== 'markdown' || tooLarge) return
    const controller = new AbortController()
    fetch(url, { signal: controller.signal, redirect: 'error', cache: 'no-store' })
      .then(async response => {
        if (!response.ok) throw new Error()
        const data = await response.arrayBuffer()
        if (data.byteLength > 256 * 1024) throw new Error()
        return new TextDecoder('utf-8', { fatal: true }).decode(data)
      })
      .then(text => { if (!controller.signal.aborted) setBody(text) })
      .catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [url, kind, tooLarge, attempt])

  if (tooLarge || failed) return <div className="doc-inline" role="status">
    {tooLarge ? t('Markdown preview supports up to 256 KiB.', '마크다운 미리보기는 256 KiB까지 지원합니다.', 'Markdown プレビューは 256 KiB までです。')
      : t('Preview unavailable.', '미리보기를 불러올 수 없습니다.', 'プレビューを表示できません。')}
    {failed && <button type="button" className="date-link" onClick={() => { setFailed(false); setAttempt(n => n + 1) }}>{t('Retry', '다시 시도', '再試行')}</button>}
    <a href={url} download>{version.filename}</a>
  </div>
  if (kind === 'image') return <a className="document-image-preview" href={url + '?preview=true'} target="_blank" rel="noopener noreferrer"
    aria-label={t('Open full image', '원본 이미지 열기', '画像を原寸で開く') + ' · ' + version.filename}>
    <img key={attempt} src={url + '?preview=true'} alt={version.filename} onError={() => setFailed(true)} />
  </a>
  if (body === null) return <p role="status">{t('Loading preview…', '미리보기를 불러오는 중입니다…', 'プレビューを読み込み中…')}</p>
  return <div className="document-text description-markdown" tabIndex={0} role="region" aria-label={version.filename}>
    <Markdown skipHtml remarkPlugins={plugins} components={components}>{body}</Markdown>
  </div>
}

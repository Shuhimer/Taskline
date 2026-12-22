import { locale, t } from './i18n.js'
import {
  connector, pathsFrom,
  PROJECT_GRAPH_NODE_WIDTH as cardWidth, PROJECT_GRAPH_NODE_HEIGHT as cardHeight,
} from './project-graph-layout.js'

const padding = 32
const pngDimension = 8192
const pngPixels = 24_000_000
const font = `system-ui, "Noto Sans CJK ${locale === 'ja-JP' ? 'JP' : 'KR'}", sans-serif`
const segmenter = typeof Intl.Segmenter === 'function' && new Intl.Segmenter(locale, { granularity: 'grapheme' })
const titleSegments = text => segmenter ? Array.from(segmenter.segment(text), item => item.segment) : Array.from(text)
const accent = '#b93822'
const surface = '#f6f7fa'
const muted = '#53627a'
const line = '#8292ab'
const border = '#d6dfea'

const sizeOf = layout => ({
  width: Math.ceil(layout.width) + 2 * padding,
  height: Math.ceil(layout.height) + 2 * padding,
})

export function pngScale(layout) {
  const { width, height } = sizeOf(layout)
  const scale = Math.min(2, pngDimension / Math.max(width, height), Math.sqrt(pngPixels / (width * height)))
  if (scale < .82) throw new Error(t(
    'This graph is too large for a readable PNG. Download it as SVG.',
    '이 관계도는 읽을 수 있는 PNG로 저장하기에 너무 큽니다. SVG로 다운로드하세요.',
    'この関連図は読みやすいPNGにするには大きすぎます。SVGでダウンロードしてください。',
  ))
  return scale
}

function escapeXml(value) {
  return String(value).replace(/[^\u0009\u000A\u000D\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/gu, '\uFFFD')
    .replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;',
    })[character])
}

function wrapTitle(name, measure) {
  const maxWidth = cardWidth - 72
  const lines = ['']
  for (const segment of titleSegments(name.trim().replace(/\s+/g, ' '))) {
    const index = lines.length - 1
    if (measure(lines[index] + segment) <= maxWidth) {
      lines[index] += segment
    } else if (index === 0) {
      const space = lines[0].lastIndexOf(' ')
      const remainder = lines[0].slice(space + 1) + segment
      if (space > 0 && segment !== ' ' && measure(remainder) <= maxWidth) {
        lines[0] = lines[0].slice(0, space)
        lines.push(remainder)
      } else {
        lines.push(segment.trimStart())
      }
    } else {
      const last = titleSegments(lines[index].trimEnd())
      while (last.length && measure(last.join('') + '…') > maxWidth) last.pop()
      lines[index] = last.join('').trimEnd() + '…'
      break
    }
  }
  return lines
}

const label = (text, x, y, attrs = '') =>
  `<text x="${x}" y="${y}" ${attrs}>${escapeXml(text)}</text>`

const icons = {
  root: { tone: '#385bbe', background: '#edf1fb', path: 'M12 3 21 8 12 13 3 8Z M3 8v9l9 5 9-5V8 M12 13v9' },
  branch: { tone: '#027393', background: '#e9f5f8', path: 'M3 19V5a2 2 0 0 1 2-2h4l3 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z' },
  leaf: { tone: '#137265', background: '#ebf5f2', path: 'M3 19V5a2 2 0 0 1 2-2h4l3 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z' },
  shared: { tone: '#7843b2', background: '#f4edf9', path: 'm12 2 10 5-10 5L2 7Z M2 12l10 5 10-5 M2 17l10 5 10-5' },
}

function graphCard(node, selectedId, focus, measure) {
  const { id, x, y, project, parents, children } = node
  const kind = parents.length > 1 ? 'shared' : !parents.length ? 'root' : children.length ? 'branch' : 'leaf'
  const { tone, background, path } = icons[kind]
  const state = !focus ? 'normal' : id === selectedId ? 'selected' : focus.direct.has(id) ? 'direct'
    : focus.related.has(id) ? 'related' : 'dim'
  const name = String(project.name ?? '')
  const titleLines = wrapTitle(name, measure)
  const progress = Number.isFinite(project.progress) ? Math.max(0, Math.min(100, project.progress)) : null
  const progressLabel = project.progress === undefined ? '…' : progress === null ? '—' : `${Math.round(progress)}%`
  const counts = [
    [t('To do', '할 일', '未着手'), project.todo, '#192237'],
    [t('In progress', '진행 중', '進行中'), project.doing, '#192237'],
    [t('Overdue', '지연', '遅延'), project.overdue, project.overdue > 0 ? accent : '#192237'],
  ]
  const relations = [
    parents.length && `${t('Parents', '상위', '親')} ${parents.length}`,
    children.length && `${t('Children', '하위', '子')} ${children.length}`,
  ].filter(Boolean).join('   ·   ')

  return `<g transform="translate(${x} ${y})" opacity="${state === 'dim' ? .47 : 1}" data-state="${state}">
    <title>${escapeXml(name)}</title>
    ${state === 'selected' ? `<rect x="-4" y="-4" width="${cardWidth + 8}" height="${cardHeight + 8}" rx="16" fill="${accent}" opacity=".11"/>` : ''}
    <rect width="${cardWidth}" height="${cardHeight}" rx="13" fill="#fff" ${node.context ? 'stroke-dasharray="6 4"' : ''} stroke="${state === 'selected' || state === 'direct' ? accent : border}" stroke-width="${state === 'selected' ? 2 : 1}"/>
    <rect x="14" y="12" width="32" height="32" rx="9" fill="${background}"/>
    <path d="${path}" transform="translate(21 19) scale(.75)" fill="none" stroke="${tone}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
    ${titleLines.map((text, index) => label(text, 55, titleLines.length === 1 ? 33 : 24 + 18 * index, 'font-size="15" font-weight="700"')).join('')}
    <rect x="14" y="55" width="171" height="6" rx="3" fill="#e8edf4"/>
    ${progress > 0 ? `<rect x="14" y="55" width="${171 * progress / 100}" height="6" rx="3" fill="${tone}"/>` : ''}
    ${label(progressLabel, cardWidth - 14, 62, 'text-anchor="end" font-size="12" font-weight="600"')}
    ${counts.map(([name, value, color], index) => {
      const cx = 14 + 74 * index
      return label(name, cx, 85, `font-size="11" fill="${muted}"`) +
        label(value ?? '…', cx, 104, `font-size="15" font-weight="700" fill="${color}"`)
    }).join('')}
    <path d="M14 115H${cardWidth - 14}" stroke="${border}"/>
    ${label(relations, 14, 135, `font-size="11" fill="${muted}"`)}
    ${kind === 'shared' ? label(t('Shared', '공유 프로젝트', '共有'), cardWidth - 14, 135,
      `text-anchor="end" font-size="11" font-weight="600" fill="${tone}"`) : ''}
  </g>`
}

function createSvg(layout, selectedId, measure) {
  const { width, height } = sizeOf(layout)
  const byId = new Map(layout.nodes.map(node => [node.id, node]))
  const selected = byId.get(selectedId)
  const focus = selected && pathsFrom(selected, byId)
  return `<svg xmlns="http://www.w3.org/2000/svg" xml:lang="${locale}" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="${escapeXml(font)}" fill="#192237">
  <title>${t('Project graph', '프로젝트 관계도', 'プロジェクト関連図')}</title>
  <desc>${t('Parent ← Child', '상위 ← 하위', '親 ← 子')}</desc>
  <defs>
    ${[['normal', line], ['active', accent]].map(([name, color]) =>
      `<marker id="arrow-${name}" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 Z" fill="${color}"/></marker>`).join('')}
  </defs>
  <rect width="${width}" height="${height}" fill="${surface}"/>
  <g transform="translate(${padding} ${padding})">
    ${layout.edges.map(edge => {
      const active = focus?.paths.has(edge.from + '-' + edge.to)
      const direct = edge.from === selectedId || edge.to === selectedId
      return `<path d="${connector(edge.points)}" fill="none" stroke="${active ? accent : line}" stroke-width="${direct ? 2.6 : 1.8}" opacity="${!focus || direct ? 1 : active ? .65 : .25}" marker-start="url(#arrow-${active ? 'active' : 'normal'})"/>`
    }).join('')}
    ${layout.nodes.map(node => graphCard(node, selectedId, focus, measure)).join('')}
  </g>
</svg>`
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = reject
    image.src = url
  })
}

async function rasterize(canvas, svg, layout, scale) {
  const { width, height } = sizeOf(layout)
  let url
  try {
    url = URL.createObjectURL(svg)
    const image = await loadImage(url)
    canvas.width = Math.floor(width * scale)
    canvas.height = Math.floor(height * scale)
    canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height)
    const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'))
    if (png?.size) return png
  } catch {
    // Image decoding and canvas APIs expose different failures across browsers.
  } finally {
    if (url) URL.revokeObjectURL(url)
    canvas.width = canvas.height = 0
  }
  throw new Error(t(
    'The graph could not be rendered as PNG. Download it as SVG.',
    '관계도를 PNG로 만들 수 없습니다. SVG로 다운로드하세요.',
    '関連図をPNGとして作成できませんでした。SVGでダウンロードしてください。',
  ))
}

export async function renderGraph(layout, selectedId, format) {
  const scale = format === 'png' ? pngScale(layout) : 1
  await globalThis.document?.fonts?.ready
  const canvas = globalThis.document?.createElement('canvas')
  const context = canvas?.getContext('2d')
  if (context) context.font = `700 15px ${font}`
  const measure = context
    ? text => context.measureText(text).width
    : text => titleSegments(text).reduce((width, segment) => width + (/^[\x20-\x7E]$/.test(segment) ? 9 : 15), 0)
  const svg = new Blob([createSvg(layout, selectedId, measure)], { type: 'image/svg+xml;charset=utf-8' })
  return format === 'png' ? rasterize(canvas, svg, layout, scale) : svg
}

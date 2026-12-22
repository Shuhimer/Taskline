import assert from 'node:assert/strict'
import test from 'node:test'
import { renderGraph, pngScale } from '../src/project-graph-export.js'
import { layoutProjects } from '../src/project-graph-layout.js'

const project = (id, name, parent_ids = [], metrics = {}) => ({
  id, name, parent_ids, progress: 0, todo: 0, doing: 0, overdue: 0, ...metrics,
})

test('renders full connected bounds as portable SVG and escapes Unicode project names', async () => {
  const name = '한글 日本語 🚀 & <"intent">\u0000'
  const layout = layoutProjects([
    project(1, name, [], { progress: 58, todo: 2, doing: 3, overdue: 1 }),
    project(2, 'Child', [1], { progress: null }),
    project(3, 'Isolated project'),
    { ...project(4, 'Archived project', [1]), archived_at: '2026-01-01' },
  ])
  const blob = await renderGraph(layout, null, 'svg')
  const svg = await blob.text()
  assert.equal(blob.type, 'image/svg+xml;charset=utf-8')
  assert.match(svg, new RegExp(`viewBox="0 0 ${Math.ceil(layout.width) + 64} ${Math.ceil(layout.height) + 64}"`))
  assert.match(svg, /<title>한글 日本語 🚀 &amp; &lt;&quot;intent&quot;&gt;�<\/title>/u)
  assert.match(svg, />58%<\/text>/)
  assert.match(svg, />—<\/text>/)
  assert.match(svg, /marker-start="url\(#arrow-normal\)"/)
  assert.doesNotMatch(svg, /foreignObject|href=|<intent|Isolated project|Archived project/)
})

test('emphasizes direct and transitive links while dimming other connected projects', async () => {
  const layout = layoutProjects([
    project(1, 'Selected'), project(2, 'Direct', [1]), project(3, 'Transitive', [2]),
    project(4, 'Other parent'), project(5, 'Other child', [4]),
  ])
  const svg = await (await renderGraph(layout, 1, 'svg')).text()
  assert.match(svg, /data-state="selected">\s*<title>Selected<\/title>/)
  assert.match(svg, /data-state="direct">\s*<title>Direct<\/title>/)
  assert.match(svg, /data-state="related">\s*<title>Transitive<\/title>/)
  assert.match(svg, /opacity="0.47" data-state="dim">\s*<title>Other parent<\/title>/)
  assert.match(svg, /stroke-width="2.6" opacity="1" marker-start="url\(#arrow-active\)"/)
  assert.match(svg, /stroke-width="1.8" opacity="0.65" marker-start="url\(#arrow-active\)"/)
  assert.match(svg, /opacity="0.25" marker-start="url\(#arrow-normal\)"/)
})

test('uses 2x PNG resolution when possible and bounds the raster size', () => {
  assert.equal(pngScale({ width: 500, height: 500 }), 2)
  const wide = pngScale({ width: 6000, height: 200 })
  assert.equal(Math.floor(6064 * wide), 8192)
  const square = pngScale({ width: 4500, height: 4500 })
  assert.ok(Math.floor(4564 * square) ** 2 <= 24_000_000)
  assert.ok(square < 2)
  assert.throws(() => pngScale({ width: 100, height: 14000 }), /PNG.*SVG/)
})

test('rasterizes to the full 2x canvas and releases the temporary SVG URL', async ({ mock }) => {
  const layout = layoutProjects([project(1, 'Parent'), project(2, 'Child', [1])])
  const canvas = {
    width: 0,
    height: 0,
    getContext: () => ({
      drawImage: (_image, x, y, width, height) => {
        assert.deepEqual([x, y, width, height], [0, 0, 612, 904])
      },
      measureText: text => ({ width: text.length * 8 }),
    }),
    toBlob: (resolve, type) => {
      assert.equal(type, 'image/png')
      resolve(new Blob(['png'], { type }))
    },
  }
  mock.method(URL, 'createObjectURL', blob => {
    assert.match(blob.type, /image\/svg\+xml/)
    return 'blob:graph-test'
  })
  const revokeUrl = mock.method(URL, 'revokeObjectURL', () => {})
  globalThis.document = { fonts: { ready: Promise.resolve() }, createElement: () => canvas }
  globalThis.Image = class {
    set src(value) {
      assert.equal(value, 'blob:graph-test')
      this.onload()
    }
  }
  try {
    const png = await renderGraph(layout, null, 'png')
    assert.equal(png.type, 'image/png')
    assert.deepEqual(revokeUrl.mock.calls.map(call => call.arguments), [['blob:graph-test']])
    assert.equal(canvas.width, 0)
    assert.equal(canvas.height, 0)
  } finally {
    delete globalThis.document
    delete globalThis.Image
  }
})

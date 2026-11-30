export async function api(path, { method = 'GET', body } = {}) {
  const multipart = body instanceof FormData
  const response = await fetch('/api' + path, {
    method,
    headers: body === undefined || multipart ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined || multipart ? body : JSON.stringify(body),
  })
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    const detail = typeof data?.detail === 'string' ? data.detail : null
    throw Object.assign(new Error(detail || '요청을 처리하지 못했습니다. 입력값과 서버 상태를 확인하세요.'), {
      status: response.status,
    })
  }
  return data
}

function csvRows(input) {
  const rows = []
  let row = []
  let field = ''
  let quoted = false
  let closed = false
  for (let i = 0; i < input.length; i++) {
    const char = input[i]
    if (quoted) {
      if (char !== '"') field += char
      else if (input[i + 1] === '"') {
        field += '"'
        i++
      } else {
        quoted = false
        closed = true
      }
      continue
    }
    if (char === ',' || char === '\r' || char === '\n') {
      row.push(field)
      field = ''
      closed = false
      if (char !== ',') {
        rows.push(row)
        row = []
        if (char === '\r' && input[i + 1] === '\n') i++
      }
    } else if (char === '"' && !field && !closed) {
      quoted = true
    } else if (closed || char === '"') {
      throw new Error('CSV의 따옴표 형식을 확인하세요.')
    } else {
      field += char
    }
  }
  if (quoted) throw new Error('CSV에서 닫히지 않은 따옴표가 있습니다.')
  rows.push([...row, field])
  return rows.filter((line) => line.some((value) => value.trim()))
}

// Keep spreadsheet formula-like text literal and reversible on CSV round trips.
const spreadsheetPrefix = /^(?:\s*[=+@-]|[\t\r\n\u200B])/
function readTextCell(value) {
  return value?.startsWith('\u200B') && spreadsheetPrefix.test(value.slice(1)) ? value.slice(1) : value
}

export async function readImport(file) {
  if (file.size > 1_900_000) throw new Error('1.9MB 이하의 파일을 선택하세요.')
  const content = (await file.text()).replace(/^\uFEFF/, '')
  if (file.name.toLowerCase().endsWith('.json')) {
    try {
      const data = JSON.parse(content)
      if (Array.isArray(data)) return { tasks: data }
      if (Array.isArray(data?.tasks)) return data
    } catch {
      throw new Error('JSON 문법을 확인하세요.')
    }
    throw new Error('JSON에는 태스크 배열 또는 tasks 속성이 필요합니다.')
  }

  if (!file.name.toLowerCase().endsWith('.csv')) throw new Error('CSV 또는 JSON 파일을 선택하세요.')
  const [header, ...rows] = csvRows(content)
  const labels = header?.map((value) => value.trim()) ?? []
  if (!labels.includes('title') || new Set(labels).size !== labels.length) {
    throw new Error('CSV 헤더에 중복 없이 title을 지정하세요.')
  }
  return {
    tasks: rows.map((row, index) => {
      if (row.length !== labels.length) throw new Error('CSV의 ' + (index + 1) + '번째 데이터 행의 열 개수를 확인하세요.')
      const values = Object.fromEntries(labels.map((name, column) => [name, row[column]]))
      return {
        ...(values.key?.trim() && { key: values.key.trim() }),
        ...(values.depth?.trim() && { depth: Number(values.depth.trim()) }),
        title: readTextCell(values.title),
        parent_key: values.parent_key?.trim() || null,
        description: readTextCell(values.description) || '',
        ...(values.planned_start?.trim() && { planned_start: values.planned_start.trim() }),
        ...(values.due_date?.trim() && { due_date: values.due_date.trim() }),
        priority: values.priority?.trim() || 'normal',
      }
    }),
  }
}

export function validateImport(tasks) {
  if (!tasks.length || tasks.length > 500) throw new Error('태스크를 1~500개 포함한 파일을 선택하세요.')
  const keys = new Map()
  tasks.forEach((task, index) => {
    const row = index + 1
    const key = typeof task?.key === 'string' && task.key.trim()
    if (typeof task?.title !== 'string' || !task.title.trim()) throw new Error('데이터 ' + row + '행에 title을 입력하세요.')
    for (const field of ['planned_start', 'due_date']) {
      const date = task[field]
      if (date == null) continue
      const parsed = new Date(date + 'T00:00:00Z')
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0,10) !== date)
        throw new Error('데이터 ' + row + '행의 ' + field + '에 YYYY-MM-DD 형식의 날짜를 입력하세요. 예: 2026-12-01')
    }
    if (task.planned_start && task.due_date && task.planned_start > task.due_date)
      throw new Error('데이터 ' + row + '행의 마감일이 시작일보다 빠릅니다.')
    if (task.depth != null && (!Number.isInteger(task.depth) || task.depth < 0 || task.depth > (index ? (tasks[index-1].depth ?? 0)+1 : 0)))
      throw new Error('데이터 ' + row + '행의 depth를 확인하세요. 최상위는 0이며, 하위 단계는 한 단계씩 증가합니다.')
    if (task.key == null) return
    if (!key) throw new Error('데이터 ' + row + '행의 key가 비어 있습니다.')
    if (keys.has(key)) throw new Error('데이터 ' + row + '행의 key(' + key + ')가 ' + keys.get(key) + '행과 중복됩니다.')
    keys.set(key, row)
  })
  if (tasks.some(task => task.depth != null) && tasks.some(task => task.parent_key != null))
    throw new Error('depth와 parent_key는 같은 파일에서 함께 사용할 수 없습니다.')
  tasks.forEach((task, index) => {
    if (task.parent_key != null && (typeof task.parent_key !== 'string' || !keys.has(task.parent_key.trim()))) {
      throw new Error('데이터 ' + (index + 1) + '행에서 지정한 상위 태스크 key(' + task.parent_key + ')를 찾을 수 없습니다.')
    }
  })
}

export function projectSampleCsv(tasks, positions) {
  const columns = ['title','depth','description','priority','planned_start','due_date']
  const escape = value => {
    const text = String(value ?? '')
    const literal = spreadsheetPrefix.test(text) ? '\u200B' + text : text
    return '"' + literal.replaceAll('"','""') + '"'
  }
  const rows = tasks.slice(0, 5).map(task => {
    const sample = { ...task, depth: positions.get(task.id).depth }
    // A group's derived deadline can precede its own start. Import derives it again from the children.
    if (task.is_leaf === false && task.due_date && task.planned_start > task.due_date) sample.due_date = ''
    return columns.map(column => escape(sample[column])).join(',')
  })
  return '\uFEFF' + [columns.join(','), ...rows].join('\r\n') + '\r\n'
}

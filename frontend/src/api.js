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
  if (!labels.includes('key') || !labels.includes('title') || new Set(labels).size !== labels.length) {
    throw new Error('CSV 헤더에 중복 없이 key와 title을 지정하세요.')
  }
  return {
    tasks: rows.map((row, index) => {
      if (row.length !== labels.length) throw new Error('CSV의 ' + (index + 1) + '번째 데이터 행의 열 개수를 확인하세요.')
      const values = Object.fromEntries(labels.map((name, column) => [name, row[column]]))
      return {
        key: values.key,
        title: values.title,
        parent_key: values.parent_key?.trim() || null,
        description: values.description || '',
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
    if (!key || typeof task.title !== 'string' || !task.title.trim()) throw new Error('데이터 ' + row + '행에 key와 title을 입력하세요.')
    if (keys.has(key)) throw new Error('데이터 ' + row + '행의 key(' + key + ')가 ' + keys.get(key) + '행과 중복됩니다.')
    keys.set(key, row)
  })
  tasks.forEach((task, index) => {
    if (task.parent_key != null && (typeof task.parent_key !== 'string' || !keys.has(task.parent_key.trim()))) {
      throw new Error('데이터 ' + (index + 1) + '행에서 지정한 상위 태스크 key(' + task.parent_key + ')를 찾을 수 없습니다.')
    }
  })
}

import { t, locale } from './i18n.js'

// `meta`, when given, receives the response's ETag so pollers can skip work for an unchanged response.
export async function api(path, { method = 'GET', body, signal, meta, fresh } = {}) {
  const multipart = body instanceof FormData
  const response = await fetch('/api' + path, {
    method, signal, ...(fresh ? { cache: 'reload' } : {}),
    headers: { 'Accept-Language': locale, ...(body === undefined || multipart ? {} : { 'Content-Type': 'application/json' }) },
    body: body === undefined || multipart ? body : JSON.stringify(body),
  })
  if (meta) meta.etag = response.headers.get('etag')
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    const detail = Array.isArray(data?.detail)
      ? data.detail.map(issue => [...(issue.loc || []).filter(part => part !== 'body'), issue.msg].join(': ')).join('\n')
      : typeof data?.detail === 'string' ? data.detail : null
    throw Object.assign(new Error(detail || t("The request failed. Check your input and the server status.")), {
      status: response.status, failures: Array.isArray(data?.failures) ? data.failures : undefined,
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
      throw new Error(t("Check the quotation marks in the CSV file."))
    } else {
      field += char
    }
  }
  if (quoted) throw new Error(t("A quoted CSV field is missing its closing quotation mark."))
  rows.push([...row, field])
  return rows.filter((line) => line.some((value) => value.trim()))
}

// Keep spreadsheet formula-like text literal and reversible on CSV round trips.
const spreadsheetPrefix = /^(?:\s*[=+@-]|[\t\r\n\u200B])/
function readTextCell(value) {
  return value?.startsWith('\u200B') && spreadsheetPrefix.test(value.slice(1)) ? value.slice(1) : value
}

export async function readImport(file) {
  if (file.size > 1_900_000) throw new Error(t("Choose a file up to 1.9 MB."))
  const content = (await file.text()).replace(/^\uFEFF/, '')
  if (file.name.toLowerCase().endsWith('.json')) {
    try {
      const data = JSON.parse(content)
      if (Array.isArray(data)) return { tasks: data }
      if (Array.isArray(data?.tasks)) return data
    } catch {
      throw new Error(t("Check the JSON syntax."))
    }
    throw new Error(t("Provide a JSON array of tasks or an object with a tasks property."))
  }

  if (!file.name.toLowerCase().endsWith('.csv')) throw new Error(t("Choose a CSV or JSON file."))
  const [header, ...rows] = csvRows(content)
  const labels = header?.map((value) => value.trim()) ?? []
  if (!labels.includes('title') || new Set(labels).size !== labels.length) {
    throw new Error(t("Include title in the CSV header and use unique column names."))
  }
  return {
    tasks: rows.map((row, index) => {
      if (row.length !== labels.length) throw new Error(t(`Check the column count in data row ${index + 1}.`, 'CSV의 ' + (index + 1) + '번째 데이터 행의 열 개수를 확인하세요.', `データ行${index + 1}の列数を確認してください。`))
      const values = Object.fromEntries(labels.map((name, column) => [name, row[column]]))
      return {
        ...(values.key?.trim() && { key: values.key.trim() }),
        ...(values.depth?.trim() && { depth: Number(values.depth.trim()) }),
        ...(values.task_kind?.trim() && { task_kind: values.task_kind.trim() }),
        title: readTextCell(values.title),
        parent_key: values.parent_key?.trim() || null,
        description: readTextCell(values.description) || '',
        ...(values.task_kind?.trim() === 'task' && values.planned_start === '' && values.due_date === '' && {planned_start:null, due_date:null}),
        ...(values.planned_start?.trim() && { planned_start: values.planned_start.trim() }),
        ...(values.due_date?.trim() && { due_date: values.due_date.trim() }),
        priority: values.priority?.trim() || 'normal',
      }
    }),
  }
}

export function validateImport(tasks) {
  if (!tasks.length || tasks.length > 500) throw new Error(t("Include between 1 and 500 tasks."))
  const keys = new Map()
  tasks.forEach((task, index) => {
    const row = index + 1
    const key = typeof task?.key === 'string' && task.key.trim()
    if (typeof task?.title !== 'string' || !task.title.trim()) throw new Error(t(`Enter a title in row ${row}.`, '데이터 ' + row + '행에 title을 입력하세요.', `${row}行目のtitleを入力してください。`))
    if (task.task_kind != null && !['task','group'].includes(task.task_kind))
      throw new Error(t(`Use task or group in row ${row}.`, `${row}행의 task_kind에는 task 또는 group을 입력하세요.`, `${row}行目のtask_kindにはtaskまたはgroupを指定してください。`))
    if (task.task_kind === 'group' && task.priority && task.priority !== 'normal')
      throw new Error(t(`Remove the group priority in row ${row}.`, `${row}행은 분류용 그룹이므로 우선순위를 비워주세요.`, `${row}行目はグループのため優先度を空にしてください。`))
    if (task.task_kind === 'group' && (task.planned_start || task.due_date))
      throw new Error(t(`Remove the group dates in row ${row}.`, `${row}행은 분류용 그룹이므로 시작일과 마감일을 비워주세요.`, `${row}行目はグループのため開始日と期限を空にしてください。`))
    for (const field of ['planned_start', 'due_date']) {
      const date = task[field]
      if (date == null) continue
      const parsed = new Date(date + 'T00:00:00Z')
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0,10) !== date)
        throw new Error(t(`Row ${row}: enter ${field} as YYYY-MM-DD, for example 2026-12-01.`, '데이터 ' + row + '행의 ' + field + '에 YYYY-MM-DD 형식의 날짜를 입력하세요. 예: 2026-12-01', `${row}行目の${field}はYYYY-MM-DD形式で入力してください（例：2026-12-01）。`))
    }
    if (task.planned_start && task.due_date && task.planned_start > task.due_date)
      throw new Error(t(`Row ${row}: the due date precedes the start date.`, '데이터 ' + row + '행의 마감일이 시작일보다 빠릅니다.', `${row}行目の期限が開始日より前です。`))
    if (task.depth != null && (!Number.isInteger(task.depth) || task.depth < 0 || task.depth > (index ? (tasks[index-1].depth ?? 0)+1 : 0)))
      throw new Error(t(`Row ${row}: depth starts at 0 and can only increase one level at a time.`, '데이터 ' + row + '행의 depth를 확인하세요. 최상위는 0이며, 하위 단계는 한 단계씩 증가합니다.', `${row}行目のdepthを確認してください。最上位は0で、深さは1段ずつ増やせます。`))
    if (task.key == null) return
    if (!key) throw new Error(t(`Row ${row}: the key is empty.`, '데이터 ' + row + '행의 key가 비어 있습니다.', `${row}行目のkeyが空です。`))
    if (keys.has(key)) throw new Error(t(`Row ${row}: key ${key} duplicates row ${keys.get(key)}.`, '데이터 ' + row + '행의 key(' + key + ')가 ' + keys.get(key) + '행과 중복됩니다.', `${row}行目のkey（${key}）は${keys.get(key)}行目と重複しています。`))
    keys.set(key, row)
  })
  if (tasks.some(task => task.depth != null) && tasks.some(task => task.parent_key != null))
    throw new Error(t("Use either depth or parent_key in a file."))
  tasks.forEach((task, index) => {
    if (task.parent_key != null && (typeof task.parent_key !== 'string' || !keys.has(task.parent_key.trim()))) {
      throw new Error(t(`Row ${index + 1}: parent key ${task.parent_key} was not found.`, '데이터 ' + (index + 1) + '행에서 지정한 상위 태스크 key(' + task.parent_key + ')를 찾을 수 없습니다.', `${index + 1}行目の親キー（${task.parent_key}）が見つかりません。`))
    }
  })
}

export function projectSampleCsv(tasks, positions) {
  const columns = ['title','depth','description','priority','planned_start','due_date','task_kind']
  const escape = value => {
    const text = String(value ?? '')
    const literal = spreadsheetPrefix.test(text) ? '\u200B' + text : text
    return '"' + literal.replaceAll('"','""') + '"'
  }
  const rows = tasks.slice(0, 5).map(task => {
    const sample = { task_kind: 'task', ...task, depth: positions.get(task.id).depth }
    if (task.task_kind === 'group') sample.priority = ''
    // A parent task's derived deadline can precede its own start. Import derives it again from the children.
    if (task.is_leaf === false && task.due_date && task.planned_start > task.due_date) sample.due_date = ''
    return columns.map(column => escape(sample[column])).join(',')
  })
  return '\uFEFF' + [columns.join(','), ...rows].join('\r\n') + '\r\n'
}

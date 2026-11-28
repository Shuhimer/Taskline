export function textMatcher(query) {
  const normalize = value => String(value ?? '').normalize('NFC').toLocaleLowerCase()
  const words = normalize(query).trim().split(/\s+/).filter(Boolean)
  return (...fields) => {
    const text = fields.map(normalize).join(' ')
    return words.every(word => text.includes(word))
  }
}

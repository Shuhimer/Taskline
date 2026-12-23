import { t, monthLabel } from './i18n.js'
// Draw the full selected period, including headers outside the scrolled viewport.
export async function downloadWbsPng(container, {period, monthCount, ticks, monthStart, todayRatio}) {
  await document.fonts.ready
  const rows = Array.from(container.querySelectorAll('.cal-row')).slice(1)
  const labelWidth = Math.ceil(container.querySelector('.cal-label').getBoundingClientRect().width)
  const width = container.querySelector('.calendar-content').scrollWidth
  const header = 56
  const heights = rows.map(row => Math.ceil(row.getBoundingClientRect().height))
  const height = header + heights.reduce((total, h) => total + h, 0)
  const scale = Math.min(2, 16384 / width, 16384 / height, Math.sqrt(32000000 / (width * height)))
  if (scale < 0.7) throw new Error(t("The image is too large. Choose a shorter period or fewer tasks."))
  const canvas = document.createElement('canvas')
  canvas.width = Math.ceil(width * scale)
  canvas.height = Math.ceil(height * scale)
  const ctx = canvas.getContext('2d')
  ctx.scale(scale, scale)
  ctx.textBaseline = 'middle'
  ctx.font = '13px sans-serif'
  function fill(color, x, y, w, h) {
    ctx.fillStyle = color
    ctx.fillRect(x,y,w,h)
  }
  function text(value, x, y, color = '#26374b') {
    ctx.fillStyle = color
    ctx.fillText(value,x,y)
  }
  const count = monthCount || ticks.length
  const step = (width-labelWidth) / count
  fill('#eff3f8',0,0,width,header)
  text(t("Task"),12,header/2)
  for (let i=0; i<count; i++) {
    const x = labelWidth + step*i
    if (monthCount && (i===0 || (monthStart+i)%12===0)) text(Math.floor((monthStart+i)/12)+t('', '년', '年'),x+5,14)
    text(monthCount ? monthLabel((monthStart+i)%12+1) : ticks[i],x+3,40)
  }
  if (!monthCount) text(period,labelWidth+5,14)
  let top = header
  rows.forEach((row,index) => {
    const title = row.querySelector('.cal-title')
    const label = row.querySelector('.cal-label')
    const h = heights[index]
    const middle = top + h/2
    fill(getComputedStyle(label).backgroundColor,0,top,width,h)
    for (let i=0; i<count; i++) fill('#d8dfe6',labelWidth+i*step,top,1,h)
    fill('#d8dfe6',0,top,width,1)
    const x = parseFloat(getComputedStyle(label).paddingLeft) + 4
    const number = title.querySelector('small').textContent
    const caption = number+'  '+(title.querySelector('.group-folder') ? '▱ ' : '')+title.textContent.slice(number.length) + '  ' + row.querySelector('.cal-percent').textContent
    ctx.save()
    ctx.beginPath()
    ctx.rect(x,top,labelWidth-x-5,h)
    ctx.clip()
    // Wrap long titles within the task column just as in the calendar.
    const lines = ['']
    for (const ch of caption) {
      const last = lines.length-1
      if (lines[last] && ctx.measureText(lines[last]+ch).width > labelWidth-x-7) lines.push(ch)
      else lines[last] += ch
    }
    lines.forEach((line,i) => text(line,x,middle+(i-(lines.length-1)/2)*15,getComputedStyle(title).color))
    ctx.restore()
    const bar = row.querySelector('.cal-bar')
    if (bar) {
      const trackWidth = width-labelWidth
      const left = labelWidth + trackWidth * parseFloat(bar.style.left) / 100
      const span = Math.max(2, trackWidth * parseFloat(bar.style.width) / 100)
      if (bar.dataset.group === 'true') {
        const color = getComputedStyle(bar).borderTopColor
        fill(color, left, middle - 4, span, 2)
        fill(color, left, middle - 4, 2, 9)
        fill(color, left + span - 2, middle - 4, 2, 9)
      } else fill(getComputedStyle(bar).backgroundColor, left, middle - 7, span, 14)
    } else text(row.querySelector('.cal-note')?.textContent || '',labelWidth+6,middle)
    top += h
  })
  if (todayRatio != null) {
    const x = labelWidth+(width-labelWidth)*todayRatio
    ctx.save()
    ctx.strokeStyle = '#8d3b28'
    ctx.setLineDash([3,3])
    ctx.beginPath()
    ctx.moveTo(x,header)
    ctx.lineTo(x,height)
    ctx.stroke()
    ctx.restore()
    text(t("Today"),Math.min(x+2,width-30),header-6,'#8d3b28')
  }
  const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/png'))
  if (!blob) throw new Error(t("Could not create the image."))
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'WBS-'+period+'.png'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url),60000)
}

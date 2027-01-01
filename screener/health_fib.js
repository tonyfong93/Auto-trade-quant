// Pointer updates stay in the browser; only resize or a new range rebuilds the history path.
export default function ({ parentElement, data }) {
  const find = selector => parentElement.querySelector(selector)
  const svg = find('svg'), snap = find('input'), hint = find('#hint')
  const clear = find('#clear'), reverse = find('#reverse'), readout = find('#readout')
  const dates = data.dates.map(d => Date.parse(d))
  const first = dates[0], last = dates.at(-1), duration = last - first || 1
  const levels = [
    [0, '#e2ebf7'], [.236, '#fa829a'], [.382, '#fbbf60'], [.5, '#61e5bc'],
    [.618, '#54dfff'], [.786, '#b89aff'], [1, '#e2ebf7'],
    [1.618, '#ffcf54'], [2.618, '#ff92dc'], [3.618, '#57f5cc'],
  ]
  const key = 'autotrade:health-fib:' + data.scope
  const left = 38, top = 16
  let width, height, right, bottom, cursor, gesture, preview, frame
  let anchors = []
  try {
    const stored = JSON.parse(sessionStorage.getItem(key))
    if (Array.isArray(stored) && stored.length === 2 && stored.every(p =>
      Number.isFinite(p?.time) && Number.isFinite(p.value) && p.value >= 0 && p.value <= 100)) anchors = stored
  } catch { /* Storage may be unavailable in a private browser. */ }

  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v))
  const x = time => left + (time - first) / duration * (right - left)
  const y = value => bottom - value / 100 * (bottom - top)
  const dateText = time => new Date(time).toISOString().slice(0, 10)
  const describe = p => `${dateText(p.time)} · ${p.value.toFixed(2)}%`
  const line = (x1, y1, x2, y2, color, dash = '') =>
    `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-dasharray="${dash}"/>`
  const label = (px, py, text, color = '#acc2d7', align = 'end') =>
    `<text x="${px}" y="${py}" fill="${color}" text-anchor="${align}" dominant-baseline="middle">${text}</text>`

  function resize() {
    width = svg.clientWidth
    height = svg.clientHeight
    right = width - (width < 460 ? 87 : 108)
    bottom = height - 30
    let grid = ''
    const bands = [0, 25, 40, 60, 75, 100]
    const fills = ['#ff698b', '#ff9f78', '#e6c16a', '#44c3ae', '#37e8ac']
    bands.forEach((v, i) => {
      if (i) grid += `<rect x="${left}" y="${y(v)}" width="${right-left}" height="${y(bands[i-1])-y(v)}" fill="${fills[i-1]}" opacity=".08"/>`
      grid += line(left, y(v), right, y(v), '#24394b') + label(left-5, y(v), v+'%')
    })
    const ticks = Math.max(1, Math.floor((right-left) / 105))
    for (let i = 0; i <= ticks; i++) {
      const t = first + duration * i / ticks
      grid += line(x(t), top, x(t), bottom, '#203143') + label(x(t), bottom+16, dateText(t), undefined, 'middle')
    }
    let path = '', pen = 'M'
    data.values.forEach((value, i) => {
      if (value == null) { pen = 'M'; return }
      path += `${pen}${x(dates[i]).toFixed(2)},${y(value).toFixed(2)}`
      pen = 'L'
    })
    find('#series').innerHTML = grid + `<path d="${path}" stroke="#42e2ff" stroke-width="1.6" fill="none"/>`
    render()
  }

  function nearest(time) {
    let lo = 0, hi = dates.length - 1
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (dates[mid] < time) lo = mid + 1
      else hi = mid
    }
    return lo && time - dates[lo-1] < dates[lo] - time ? lo-1 : lo
  }

  function point(px, py) {
    const time = first + clamp((px-left)/(right-left), 0, 1) * duration
    const i = nearest(time)
    if (snap.checked) {
      let before = i, after = i
      while (before >= 0 && data.values[before] == null) before--
      while (after < dates.length && data.values[after] == null) after++
      const valid = after === dates.length || (before >= 0 && time - dates[before] <= dates[after] - time)
        ? before : after
      return { time: dates[valid], value: data.values[valid] }
    }
    return { time, value: clamp((bottom-py)/(bottom-top)*100, 0, 100) }
  }

  function renderDrawing() {
    const [a, b = preview] = anchors
    const outside = anchors.some(p => p.time < first || p.time > last)
    clear.disabled = !a
    reverse.disabled = anchors.length !== 2
    hint.textContent = !a ? 'Click the start and end of a swing, or drag between them.'
      : outside ? 'Anchor outside this range. Zoom out or clear to redraw.'
      : anchors.length === 1 ? 'Place the second anchor. Esc cancels.'
      : `A: ${describe(a)} → B: ${describe(b)} · Drag either endpoint to adjust.`
    let drawing = ''
    const offScale = []
    if (a && b && !outside) {
      const start = Math.min(x(a.time), x(b.time))
      // 0 is B, 1 is A, and extensions project beyond A. Never clamp them to 0 or 100.
      const rows = []
      for (const [ratio, color] of levels) {
        const value = b.value + (a.value - b.value) * ratio
        if (value < 0 || value > 100) offScale.push(`${ratio}: ${value.toFixed(2)}%`)
        else rows.push({ ratio, value, pos: y(value), color })
      }
      rows.sort((l, r) => l.pos - r.pos)
      let previous = top - 18
      rows.forEach(({ratio, value, pos, color}, i) => {
        const textY = clamp(pos, previous + 18, bottom - (rows.length - i - 1) * 18)
        previous = textY
        drawing += line(start, pos, right, pos, color, ratio > 1 ? '7 3' : '')
        drawing += line(right, pos, right+6, textY, color)
        drawing += label(right+8, textY, `${ratio} ${value.toFixed(width < 460 ? 1 : 2)}%`, color, 'start')
      })
      drawing += line(x(a.time), y(a.value), x(b.time), y(b.value), '#fff', '5 4')
    }
    if (!outside) for (const p of [a, b].filter(Boolean)) {
      drawing += `<circle cx="${x(p.time)}" cy="${y(p.value)}" r="6" stroke="#fff" stroke-width="2" fill="#5943cf"/>`
    }
    find('#off-scale').textContent = offScale.length ? `Outside 0–100% · ${offScale.join(' · ')}` : ''
    find('#drawing').innerHTML = drawing
  }

  function render(cursorOnly = false) {
    if (!cursorOnly) renderDrawing()
    let guides = ''
    if (cursor) {
      const px = x(cursor.time), py = y(cursor.value), i = nearest(cursor.time)
      guides = line(px, top, px, bottom, '#a1b9cc', '3 4') + line(left, py, right, py, '#a1b9cc', '3 4')
      const health = data.values[i]
      const value = health == null ? 'N/A' : `${health.toFixed(2)}%`
      readout.textContent = `Cursor ${cursor.value.toFixed(2)}% · ${data.dates[i]} health ${value} · ${data.eligible[i]} eligible`
    } else readout.textContent = '0 = end of swing · 1 = start of swing · Levels are market health percentages.'
    find('#cursor').innerHTML = guides
  }

  function save() {
    try {
      if (anchors.length === 2) sessionStorage.setItem(key, JSON.stringify(anchors))
      else sessionStorage.removeItem(key)
    } catch { /* The drawing still works without storage. */ }
    preview = null
    render()
  }
  function reset() { anchors = []; gesture = null; save() }
  clear.onclick = reset
  reverse.onclick = () => { anchors.reverse(); save() }
  function hit(px, py) {
    return anchors.findIndex(p => Math.hypot(x(p.time)-px, y(p.value)-py) <= 13)
  }
  svg.onpointerdown = e => {
    if (e.button !== 0 || !e.isPrimary) return
    svg.focus({preventScroll:true})
    const {offsetX:px, offsetY:py} = e
    const handle = anchors.length === 2 ? hit(px, py) : -1
    if (handle < 0 && (anchors.length === 2 || px < left || px > right || py < top || py > bottom)) return
    svg.setPointerCapture(e.pointerId)
    gesture = {px, py, handle, before: anchors.slice()}
    cursor = point(px, py)
    if (!anchors.length) anchors.push(cursor)
    render()
  }
  svg.onpointermove = e => {
    if (!e.isPrimary) return
    const {offsetX:px, offsetY:py} = e
    cursor = point(px, py)
    svg.style.cursor = gesture?.handle >= 0 ? 'grabbing' : hit(px, py) >= 0 ? 'grab' : 'crosshair'
    if (gesture?.handle >= 0) anchors[gesture.handle] = cursor
    else if (anchors.length === 1) preview = cursor
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => render(!gesture && anchors.length !== 1))
  }
  svg.onpointerup = e => {
    if (!gesture || !e.isPrimary) return
    const {offsetX:px, offsetY:py} = e
    const end = point(px, py)
    if (gesture.handle >= 0) anchors[gesture.handle] = end
    else if (gesture.before.length || Math.hypot(px-gesture.px, py-gesture.py) > 5) anchors.push(end)
    gesture = null
    save()
  }
  svg.onpointerleave = () => { if (!gesture) { cursor = preview = null; render() } }
  function cancel() {
    if (gesture) anchors = gesture.before
    else if (anchors.length === 1) anchors = []
    gesture = null
    save()
  }
  svg.onpointercancel = cancel
  svg.onkeydown = e => {
    if (e.key === 'Escape') return cancel()
    if (e.key === 'Delete') return reset()
    if (!e.key.startsWith('Arrow') && e.key !== 'Enter') return
    e.preventDefault()
    cursor ??= {time: last, value: 50}
    if (e.key === 'Enter') {
      if (anchors.length < 2) anchors.push(cursor)
      return save()
    }
    const step = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0
    const delta = e.key === 'ArrowUp' ? 1 : e.key === 'ArrowDown' ? -1 : 0
    const i = clamp(nearest(cursor.time) + step, 0, dates.length-1)
    cursor = point(x(dates[i]), y(cursor.value + delta))
    if (anchors.length === 1) preview = cursor
    render()
  }
  const observer = new ResizeObserver(resize)
  observer.observe(svg)
  resize()
  return () => { observer.disconnect(); cancelAnimationFrame(frame) }
}

export function faviconLetter(domain: string): string {
  const ch = domain.replace(/^www\./i, '').trim().charAt(0)
  return ch ? ch.toUpperCase() : '?'
}

function parseRgb(color: string): [number, number, number] | null {
  const hex = color.trim()
  const short = /^#([0-9a-f]{3})$/i.exec(hex)
  if (short) {
    const [r, g, b] = short[1]!.split('')
    return [parseInt(r + r, 16), parseInt(g + g, 16), parseInt(b + b, 16)]
  }
  const full = /^#([0-9a-f]{6})$/i.exec(hex)
  if (full) {
    return [parseInt(full[1]!.slice(0, 2), 16), parseInt(full[1]!.slice(2, 4), 16), parseInt(full[1]!.slice(4, 6), 16)]
  }
  const rgb = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/i.exec(hex)
  return rgb ? [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])] : null
}

function luminance([r, g, b]: [number, number, number]): number {
  return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
}

export function faviconLooksWeak(image: HTMLImageElement, backdrop: string): boolean {
  if (image.naturalWidth < 8 || image.naturalHeight < 8) return true
  const canvas = document.createElement('canvas')
  canvas.width = image.naturalWidth
  canvas.height = image.naturalHeight
  const ctx = canvas.getContext('2d', {willReadFrequently: true})
  if (!ctx) return false
  try {
    ctx.drawImage(image, 0, 0)
    const {data} = ctx.getImageData(0, 0, canvas.width, canvas.height)
    let opaque = 0
    let r = 0
    let g = 0
    let b = 0
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3]! < 24) continue
      opaque++
      r += data[i]!
      g += data[i + 1]!
      b += data[i + 2]!
    }
    const total = canvas.width * canvas.height
    if (!opaque || opaque / total < 0.12) return true
    const bg = parseRgb(backdrop)
    if (!bg) return false
    const delta = Math.abs(luminance([r / opaque, g / opaque, b / opaque]) - luminance(bg))
    return delta < 0.18
  } catch {
    return false
  }
}

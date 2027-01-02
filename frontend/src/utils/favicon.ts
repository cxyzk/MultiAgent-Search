export function faviconLetter(domain: string): string {
  const ch = domain.replace(/^www\./i, '').trim().charAt(0)
  return ch ? ch.toUpperCase() : '?'
}

const siteColors = ['#1664c0', '#04776b', '#ac4713', '#7144b6', '#b53159', '#187394', '#4556bb', '#36732d']

export function faviconColor(domain: string): string {
  let hash = 0
  for (const ch of domain) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  return siteColors[hash % siteColors.length]!
}

export function faviconKind(image: HTMLImageElement): 'color' | 'mono' | 'fallback' {
  if (image.naturalWidth < 8 || image.naturalHeight < 8) return 'fallback'
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 16
  const ctx = canvas.getContext('2d')
  if (!ctx) return 'color'
  try {
    ctx.drawImage(image, 0, 0, 16, 16)
    const {data} = ctx.getImageData(0, 0, 16, 16)
    // 只看可见像素，避免白底或深色主题把小面积彩色图案误判为占位图。
    let visible = 0
    let colored = 0
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3]! < 48) continue
      const r = data[i]!, g = data[i + 1]!, b = data[i + 2]!
      const min = Math.min(r, g, b)
      if (min < 220) visible++
      if (Math.max(r, g, b) - min > 25) colored++
    }
    if (colored >= 4) return 'color'
    return visible >= 8 ? 'mono' : 'fallback'
  } catch {
    return 'color'
  }
}

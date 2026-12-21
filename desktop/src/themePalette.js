export const themePresets = [
  { id: 'olive', label: '橄榄', seed: '#8FA943' },
  { id: 'ocean', label: '海蓝', seed: '#3887D9' },
  { id: 'violet', label: '暮紫', seed: '#8B6DD0' },
  { id: 'amber', label: '琥珀', seed: '#CF8235' },
  { id: 'rose', label: '玫瑰', seed: '#C76078' },
  { id: 'slate', label: '石墨', seed: '#7A879A' },
]

const storageKey = 'boxlens.palette'
export const defaultPaletteId = 'slate'
const defaultPreset = themePresets.find((preset) => preset.id === defaultPaletteId)
const canvasTones = {
  dark: { canvas: '#191919', rail: '#202020', surface: '#222222', 'surface-raised': '#282828', input: '#1D1D1D', line: '#363636' },
  light: { canvas: '#EDEDED', rail: '#F1F1F1', surface: '#F8F8F8', 'surface-raised': '#FEFEFE', input: '#FEFEFE', line: '#DADADA' },
}
const tintWeights = { canvas: .07, rail: .09, surface: .055, 'surface-raised': .075, input: .06, line: .16 }
const toneNames = Object.keys(tintWeights)
const variableNames = [...toneNames, 'window', 'accent', 'accent-ink', 'active', 'active-text']

export function normalizeHex(value) {
  if (typeof value !== 'string') return null
  const match = /^#?([\da-f]{3}|[\da-f]{6})$/i.exec(value.trim())
  if (!match) return null
  const digits = match[1].toUpperCase()
  return '#' + (digits.length === 3 ? [...digits].map((digit) => digit + digit).join('') : digits)
}

export function hexRgb(color) {
  return [1, 3, 5].map((offset) => parseInt(color.slice(offset, offset + 2), 16))
}

export function rgbHex(rgb) {
  return '#' + rgb.map((value) => Math.round(value).toString(16).padStart(2, '0')).join('').toUpperCase()
}

function luminance(color) {
  const [r, g, b] = hexRgb(color).map((value) => {
    const channel = value / 255
    return channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4
  })
  return .2126 * r + .7152 * g + .0722 * b
}

function contrast(first, second) {
  return (Math.max(first, second) + .05) / (Math.min(first, second) + .05)
}

export function contrastInk(color) {
  const fill = luminance(color)
  return contrast(fill, 0) >= contrast(fill, 1) ? '#000000' : '#FFFFFF'
}

function mix(base, tint, amount) {
  const target = hexRgb(tint)
  return rgbHex(hexRgb(base).map((channel, index) => channel + (target[index] - channel) * amount))
}

function readableAccent(color, background, dark) {
  if (contrast(luminance(color), background) >= 4.5) return color
  const target = dark ? '#FFFFFF' : '#000000'
  let low = 0
  let high = 1
  for (let iteration = 0; iteration < 10; iteration += 1) {
    const midpoint = (low + high) / 2
    if (contrast(luminance(mix(color, target, midpoint)), background) >= 4.5) high = midpoint
    else low = midpoint
  }
  return mix(color, target, high)
}

export function getPreset(id) {
  return themePresets.find((preset) => preset.id === id) ?? defaultPreset
}

export function normalizePalette(value) {
  return { preset: getPreset(value?.preset).id, accent: normalizeHex(value?.accent) }
}

export function loadPalette() {
  try {
    return normalizePalette(JSON.parse(localStorage.getItem(storageKey)))
  } catch {
    return normalizePalette(null)
  }
}

export function savePalette(palette) {
  localStorage.setItem(storageKey, JSON.stringify(palette))
}

export function titleBarColor(palette, dark) {
  const preset = getPreset(palette.preset)
  if (preset.id === 'olive') {
    const base = dark ? '#1A1C19' : '#F2F2EC'
    return palette.accent ? mix(base, palette.accent, .19) : base
  }
  return mix(dark ? '#1A1A1A' : '#F2F2F2', palette.accent ?? preset.seed, .19)
}

function paletteColors(palette, dark) {
  const preset = getPreset(palette.preset)
  const oliveTones = preset.id === 'olive'
  const chrome = titleBarColor(palette, dark)
  if (oliveTones && !palette.accent) return { window: chrome }

  const mode = dark ? 'dark' : 'light'
  const tones = oliveTones ? {} : Object.fromEntries(toneNames.map((name) => [
    name, mix(canvasTones[mode][name], preset.seed, tintWeights[name]),
  ]))
  const selected = palette.accent ?? preset.seed
  const rail = tones.rail ?? (dark ? '#20221D' : '#F1F2EC')
  const active = mix(rail, selected, dark ? .17 : .15)
  const background = oliveTones
    ? [dark ? '#282B24' : '#EBEDE6', active, chrome]
    : [...toneNames.filter((name) => name !== 'line').map((name) => tones[name]), active, chrome]
  const lightLevels = background.map(luminance)
  const accent = readableAccent(selected, dark ? Math.max(...lightLevels) : Math.min(...lightLevels), dark)

  return {
    ...tones,
    window: chrome,
    accent,
    'accent-ink': contrastInk(accent),
    active,
    'active-text': mix(accent, dark ? '#FFFFFF' : '#000000', .15),
  }
}

export function applyPalette(root, palette, dark) {
  root.dataset.palette = palette.preset
  const colors = paletteColors(palette, dark)
  for (const name of variableNames) {
    const variable = '--' + name
    if (colors[name]) root.style.setProperty(variable, colors[name])
    else root.style.removeProperty(variable)
  }
}

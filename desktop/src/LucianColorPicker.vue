<!-- Lucian UX/UI Prompt #479 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#479 -->
<script setup>
import { computed, reactive, ref, useId, watch } from 'vue'
import { contrastInk, hexRgb, normalizeHex, rgbHex } from './themePalette.js'

const model = defineModel({ type: String, required: true })
const swatches = [
  { name: '珊瑚红', color: '#FF5A5F' },
  { name: '琥珀黄', color: '#FFB020' },
  { name: '翡翠绿', color: '#16C784' },
  { name: '天蓝色', color: '#2F80ED' },
]
const hsv = reactive({ h: 0, s: 0, v: 0 })
const draft = ref('')
const editing = ref(false)
const invalid = ref(false)
const drag = ref(null)
const errorId = useId()
const clamp = (value, max = 1) => Math.min(max, Math.max(0, value))
const color = computed(() => hsvHex(hsv.h, hsv.s, hsv.v))
const hueColor = computed(() => hsvHex(hsv.h, 1, 1))
const saturation = computed(() => Math.round(hsv.s * 100))
const brightness = computed(() => Math.round(hsv.v * 100))

function hsvHex(h, s, v) {
  function channel(offset) {
    const k = (offset + h / 60) % 6
    return 255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1)))
  }
  return rgbHex([channel(5), channel(3), channel(1)])
}

function selectHex(hex) {
  const [r, g, b] = hexRgb(hex).map((value) => value / 255)
  const max = Math.max(r, g, b)
  const delta = max - Math.min(r, g, b)
  if (delta) {
    const sector = max === r ? (g - b) / delta : max === g ? (b - r) / delta + 2 : (r - g) / delta + 4
    hsv.h = (sector * 60 + 360) % 360
  }
  hsv.s = max ? delta / max : 0
  hsv.v = max
}

watch(model, (value) => {
  if (color.value !== value) selectHex(value)
  if (!editing.value || normalizeHex(draft.value) !== value) resetDraft()
}, { immediate: true })

function publish() {
  editing.value = false
  invalid.value = false
  draft.value = color.value.slice(1)
  model.value = color.value
}

function inputHex(event) {
  draft.value = event.target.value
  editing.value = true
  invalid.value = false
  if (!event.isComposing && /^#?[\da-f]{6}$/i.test(draft.value.trim())) {
    const hex = normalizeHex(draft.value)
    selectHex(hex)
    model.value = hex
  }
}

function commitHex(event) {
  if (event.isComposing) return
  if (event.type === 'keydown') event.preventDefault()
  if (!editing.value) return
  const hex = normalizeHex(draft.value)
  if (!hex) {
    invalid.value = true
    return
  }
  selectHex(hex)
  publish()
}

function resetDraft() {
  editing.value = false
  invalid.value = false
  draft.value = color.value.slice(1)
}

function pickSwatch(hex) {
  selectHex(hex)
  publish()
}

function position(event, control) {
  const rect = event.currentTarget.getBoundingClientRect()
  const x = clamp((event.clientX - rect.left) / rect.width)
  if (control === 'hue') hsv.h = Math.min(359.9, x * 360)
  else {
    hsv.s = x
    hsv.v = 1 - clamp((event.clientY - rect.top) / rect.height)
  }
  publish()
}

function start(event, control) {
  if (event.button !== 0 || drag.value) return
  const area = event.currentTarget
  drag.value = { id: event.pointerId, control, x: event.clientX, y: event.clientY, moved: false }
  area.setPointerCapture(event.pointerId)
  event.preventDefault()
  position(event, control)
  area.querySelector('.u479-h').focus({ preventScroll: true })
}

function move(event) {
  const state = drag.value
  if (state?.id !== event.pointerId) return
  if (Math.abs(event.clientX - state.x) + Math.abs(event.clientY - state.y) > 3) state.moved = true
  position(event, state.control)
}

function finish(event) {
  if (drag.value?.id === event.pointerId) drag.value = null
}

function keys(event, control) {
  const step = event.shiftKey ? 10 : 1
  const offsets = {
    ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowDown: [0, -step], ArrowUp: [0, step],
    Home: [-1000, -1000], End: [1000, 1000],
  }
  const offset = offsets[event.key]
  if (!Array.isArray(offset)) return
  event.preventDefault()
  if (control === 'hue') hsv.h = clamp(hsv.h + offset[0] + offset[1], 359)
  else {
    hsv.s = clamp(hsv.s + offset[0] / 100)
    hsv.v = clamp(hsv.v + offset[1] / 100)
  }
  publish()
}
</script>

<template>
  <div class="ux u479" :style="{ '--u479-c': color, '--u479-hc': hueColor, '--u479-fg': contrastInk(color) }">
    <div class="u479-c">
      <div class="u479-sv" @pointerdown="start($event, 'sv')" @pointermove="move" @pointerup="finish"
        @pointercancel="finish" @lostpointercapture="finish">
        <span class="u479-h" :class="{ 'is-press': drag?.control === 'sv', 'is-drag': drag?.control === 'sv' && drag.moved }"
          :style="{ '--u479-x': hsv.s, '--u479-y': 1 - hsv.v }" role="slider" tabindex="0"
          aria-label="饱和度和亮度" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="saturation"
          :aria-valuetext="`饱和度 ${saturation}%，亮度 ${brightness}%`" @keydown="keys($event, 'sv')"></span>
      </div>
      <div class="u479-hue" @pointerdown="start($event, 'hue')" @pointermove="move" @pointerup="finish"
        @pointercancel="finish" @lostpointercapture="finish">
        <span class="u479-h" :class="{ 'is-press': drag?.control === 'hue', 'is-drag': drag?.control === 'hue' && drag.moved }"
          :style="{ '--u479-x': hsv.h / 360, '--u479-c': hueColor }" role="slider" tabindex="0"
          aria-label="色相" aria-valuemin="0" aria-valuemax="360" :aria-valuenow="Math.round(hsv.h)" @keydown="keys($event, 'hue')"></span>
      </div>
      <div class="u479-row">
        <span class="u479-pv" aria-hidden="true">Aa</span>
        <label class="u479-hx" :class="{ 'is-bad': invalid }">
          <span aria-hidden="true">#</span>
          <input :value="draft" type="text" maxlength="7" spellcheck="false" autocomplete="off" autocapitalize="characters"
            aria-label="HEX 色值" :aria-invalid="invalid" :aria-describedby="invalid ? errorId : undefined"
            @input="inputHex" @keydown.enter="commitHex" @keydown.esc.stop="resetDraft" @blur="commitHex">
        </label>
        <ul class="u479-sws" aria-label="快速选色">
          <li v-for="swatch in swatches" :key="swatch.color">
            <button type="button" class="u479-sw" :style="{ '--u479-s': swatch.color }"
              :aria-label="`${swatch.name} ${swatch.color}`" :aria-pressed="color === swatch.color" @click="pickSwatch(swatch.color)"></button>
          </li>
        </ul>
      </div>
      <p v-if="invalid" :id="errorId" class="u479-error" role="alert">请输入 3 位或 6 位十六进制色值。</p>
    </div>
  </div>
</template>

<style scoped>
.u479 { min-width: 0; width: 100%; }
.u479-c {
  position: relative;
  width: min(100%, 284px);
  padding: 14px;
  border-radius: 20px;
  background: light-dark(var(--ux-surface), var(--ux-surface-2));
  box-shadow: 0 0 0 1px var(--ux-line), 0 1px 2px var(--ux-shadow), 0 22px 44px -26px var(--ux-shadow-strong);
}
.u479-sv, .u479-hue { position: relative; box-shadow: inset 0 0 0 1px #0001; touch-action: none; }
.u479-sv {
  height: 140px;
  border-radius: 12px;
  background: linear-gradient(0deg, #000, transparent), linear-gradient(90deg, #fff, var(--u479-hc));
  cursor: crosshair;
}
.u479-hue {
  height: 14px;
  margin-top: 14px;
  border-radius: 7px;
  background: linear-gradient(90deg, #f00, #ff0 16.67%, #0f0 33.33%, #0ff 50%, #00f 66.67%, #f0f 83.33%, #f00);
  cursor: pointer;
}
.u479-h {
  position: absolute;
  left: calc(var(--u479-x) * 100%);
  top: calc(var(--u479-y) * 100%);
  width: 22px;
  height: 22px;
  margin: -11px 0 0 -11px;
  border-radius: 50%;
  background: var(--u479-c);
  box-shadow: 0 0 0 3px #fff, 0 0 0 4px #0003, 0 4px 10px #0006;
  outline: none;
  transform: scale(var(--u479-k, 1));
  transition: left .55s cubic-bezier(.34, 1.45, .5, 1), top .55s cubic-bezier(.34, 1.45, .5, 1), transform .45s cubic-bezier(.34, 1.9, .5, 1);
  cursor: grab;
}
.u479-hue .u479-h { top: 50%; }
.u479-h.is-press { --u479-k: 1.28; }
.u479-h.is-drag { transition: transform .45s cubic-bezier(.34, 1.9, .5, 1); cursor: grabbing; }
.u479-h:focus-visible { outline: none; box-shadow: 0 0 0 3px #fff, 0 0 0 5px var(--ux-accent), 0 4px 10px #0006; }
.u479-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.u479-pv {
  flex: none;
  display: grid;
  place-items: center;
  width: 44px;
  height: 32px;
  border-radius: 10px;
  background: var(--u479-c);
  color: var(--u479-fg);
  font-size: 14px;
  font-weight: 800;
  box-shadow: inset 0 0 0 1px #0001;
  transition: color .25s;
}
.u479 .u479-hx { position: relative; display: block; flex: 1 0 86px; }
.u479-hx span { position: absolute; left: 9px; top: 50%; transform: translateY(-50%); font-size: 13px; font-weight: 600; color: var(--ux-ink-3); pointer-events: none; }
.u479-hx input {
  width: 100%;
  height: 32px;
  padding: 0 4px 0 21px;
  border: 0;
  border-radius: 10px;
  background: light-dark(var(--ux-surface-2), var(--ux-surface));
  box-shadow: inset 0 0 0 1px var(--ux-line-2);
  font-size: 13px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  text-transform: uppercase;
  outline: none;
  transition: box-shadow .2s;
}
.u479-hx input:focus { box-shadow: inset 0 0 0 1px var(--ux-accent), 0 0 0 3px var(--ux-accent-soft); outline: none; }
.u479-hx.is-bad { animation: u479-shake .38s cubic-bezier(.36, .07, .19, .97); }
.u479-hx.is-bad input { box-shadow: inset 0 0 0 1px var(--ux-danger); }
@keyframes u479-shake { 25%, 75% { transform: translateX(-3px); } 50% { transform: translateX(3px); } }
.u479-sws { display: flex; align-items: center; gap: 7px; margin: 0; padding: 0; list-style: none; }
.u479-sws li { display: grid; }
.u479-sw {
  position: relative;
  width: 21px;
  height: 21px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: var(--u479-s);
  box-shadow: inset 0 0 0 1px #0002;
  transition: transform .4s cubic-bezier(.34, 1.8, .5, 1);
}
.u479-sw:hover { transform: scale(1.15); }
.u479-sw:active { transform: scale(.9); transition-duration: .1s; }
.u479-sw::after {
  content: "";
  position: absolute;
  inset: -3.5px;
  border-radius: 50%;
  box-shadow: 0 0 0 1.5px var(--u479-s);
  opacity: 0;
  transform: scale(.7);
  transition: opacity .2s, transform .4s cubic-bezier(.34, 1.8, .5, 1);
}
.u479-sw[aria-pressed='true']::after { opacity: 1; transform: none; }
.u479-sw:focus-visible { outline-offset: 5px; }
.u479 .u479-error { margin-top: 8px; color: var(--ux-danger); font-size: 12px; }
</style>

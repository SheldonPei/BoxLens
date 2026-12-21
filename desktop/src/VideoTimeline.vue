<!-- Lucian UX/UI Prompt #017 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#017 -->
<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'

const props = defineProps({
  value: { type: Number, required: true },
  max: { type: Number, required: true },
  duration: { type: Number, required: true },
})
const emit = defineEmits(['seek'])
const thumb = ref(null)
const draft = ref(null)
const tilt = ref(0)
const step = .05
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
const ticks = [0, .25, .5, .75, 1]
const clamp = (value) => Math.max(0, Math.min(props.max, value))
const position = computed(() => clamp(draft.value ?? props.value))
const ratio = computed(() => props.max > 0 ? position.value / props.max : 0)
let pointerId
let lastX = 0
let lastTime = 0
let settleTimer

function time(seconds, showMilliseconds = false) {
  const centiseconds = Math.round(seconds * 100)
  const whole = Math.floor(centiseconds / 100)
  const parts = [Math.floor(whole / 60) % 60, whole % 60].map((value) => String(value).padStart(2, '0'))
  if (whole >= 3600) parts.unshift(String(Math.floor(whole / 3600)))
  const fraction = showMilliseconds ? `.${String(centiseconds % 100).padStart(2, '0')}` : ''
  return parts.join(':') + fraction
}

function lean(angle) {
  if (reducedMotion.matches) return
  tilt.value = Math.max(-22, Math.min(22, angle))
  clearTimeout(settleTimer)
  settleTimer = setTimeout(() => { tilt.value = 0 }, 90)
}

function sample(event) {
  const bounds = event.currentTarget.getBoundingClientRect()
  const fraction = (event.clientX - bounds.left) / bounds.width
  draft.value = fraction >= 1 ? props.max : clamp(Number((Math.round(fraction * props.max / step) * step).toFixed(2)))
}

function start(event) {
  if (event.button !== 0 || pointerId !== undefined || props.max <= 0) return
  pointerId = event.pointerId
  event.currentTarget.setPointerCapture(pointerId)
  lastX = event.clientX
  lastTime = performance.now()
  sample(event)
  thumb.value.focus({ preventScroll: true })
}

function move(event) {
  if (event.pointerId !== pointerId) return
  const now = performance.now()
  lean(-14 * (event.clientX - lastX) / Math.max(8, now - lastTime))
  lastX = event.clientX
  lastTime = now
  sample(event)
}

function finish(event) {
  if (event.pointerId !== pointerId) return
  const value = draft.value
  pointerId = undefined
  draft.value = null
  tilt.value = 0
  if (event.type === 'pointerup') emit('seek', value)
}

function keyboard(event) {
  if (props.max <= 0 || pointerId !== undefined) return
  const large = Math.max(step, Math.round(props.max / step / 10) * step)
  const deltas = { ArrowRight: step, ArrowUp: step, ArrowLeft: -step, ArrowDown: -step, PageUp: large, PageDown: -large }
  const ends = { Home: 0, End: props.max }
  const value = ends[event.key] ?? (deltas[event.key] ? clamp(Number((position.value + deltas[event.key]).toFixed(2))) : undefined)
  if (value === undefined) return
  event.preventDefault()
  if (value !== position.value) {
    lean(value > position.value ? -9 : 9)
    emit('seek', value)
  }
}

onBeforeUnmount(() => clearTimeout(settleTimer))
</script>

<template>
  <div class="ux u017" :class="{ 'is-drag': draft !== null }" :style="{ '--v': ratio, '--tilt': `${tilt}deg` }">
    <div class="u017-head"><b>视频预览时间</b><span>{{ time(duration) }}</span></div>
    <div class="u017-track" @pointerdown="start" @pointermove="move" @pointerup="finish" @pointercancel="finish" @lostpointercapture="finish">
      <span class="u017-fill" aria-hidden="true"></span>
      <span class="u017-bub" aria-hidden="true"><span>{{ time(position, true) }}</span></span>
      <span ref="thumb" class="u017-thumb" role="slider" :tabindex="max > 0 ? 0 : -1" :aria-disabled="max <= 0"
        aria-label="视频预览时间" :aria-valuemin="0" :aria-valuemax="max" :aria-valuenow="position" :aria-valuetext="time(position, true)"
        @keydown="keyboard"></span>
    </div>
    <div class="u017-ticks" aria-hidden="true"><span v-for="tick in ticks" :key="tick" :class="{ on: tick <= ratio + .001 }">{{ time(tick * max) }}</span></div>
  </div>
</template>

<style scoped>
.u017 { position: relative; width: 100%; min-width: 0; padding: 0 26px 4px; }
.u017-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin: 0 -26px 58px; }
.u017-head b { font-size: 16px; font-weight: 720; letter-spacing: -.02em; }
.u017-head span { font-size: 13px; color: var(--ux-ink-3); }
.u017-track {
  position: relative;
  height: 12px;
  border-radius: 999px;
  background: var(--ux-surface-3);
  box-shadow: inset 0 1px 2px #0001;
  cursor: pointer;
  touch-action: none;
}
.u017-fill {
  position: absolute;
  inset: 0 auto 0 0;
  width: calc(var(--v) * 100%);
  border-radius: inherit;
  background: linear-gradient(90deg, var(--ux-accent-2), var(--ux-accent));
}
.u017-fill::after { content: ""; position: absolute; inset: 0; border-radius: inherit; background: linear-gradient(180deg, #fff6, transparent 60%); }
.u017-thumb {
  position: absolute;
  top: 50%;
  left: calc(var(--v) * 100%);
  width: 32px;
  height: 32px;
  margin: -16px 0 0 -16px;
  border-radius: 50%;
  background: var(--ux-surface);
  cursor: grab;
  box-shadow: 0 0 0 3px var(--ux-accent), 0 8px 18px -6px var(--ux-shadow-strong);
  transition: transform .35s var(--ux-spring), box-shadow .3s var(--ux-ease);
}
.u017-thumb:hover { transform: scale(1.08); }
.u017.is-drag .u017-thumb {
  cursor: grabbing;
  transform: scale(1.15);
  box-shadow: 0 0 0 3px var(--ux-accent), 0 0 0 10px var(--ux-accent-soft), 0 8px 18px -6px var(--ux-shadow-strong);
}
.u017-thumb:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 6px; }
.u017-bub {
  position: absolute;
  bottom: 28px;
  left: clamp(10px, calc(var(--v) * 100%), calc(100% - 10px));
  transform-origin: 50% 100%;
  transform: translateX(-50%) rotate(var(--tilt)) scale(var(--bs, 1));
  transition: transform .55s var(--ux-spring);
  pointer-events: none;
}
.u017.is-drag .u017-bub { --bs: 1.1; transition: transform .12s linear; }
.u017-bub span {
  display: block;
  padding: 9px 14px;
  border-radius: 14px;
  background: var(--ux-ink);
  color: var(--ux-page);
  box-shadow: 0 12px 24px -12px var(--ux-shadow-strong);
  font-size: 16px;
  font-weight: 760;
  letter-spacing: -.02em;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.u017-bub::after { content: ""; position: absolute; left: 50%; bottom: -5px; width: 12px; height: 12px; margin-left: -6px; border-radius: 2px; background: var(--ux-ink); transform: rotate(45deg); }
.u017-ticks { display: flex; justify-content: space-between; margin-top: 18px; font-size: 12px; font-weight: 600; color: var(--ux-ink-3); font-variant-numeric: tabular-nums; }
.u017-ticks span { position: relative; transition: color .3s var(--ux-ease); }
.u017-ticks span.on { color: var(--ux-ink); }
.u017-ticks span::before { content: ""; position: absolute; left: 50%; top: -10px; width: 2px; height: 5px; margin-left: -1px; border-radius: 1px; background: currentColor; opacity: .6; }
@media (max-width: 600px) { .u017-ticks span:nth-child(even) { display: none; } }
@media (prefers-reduced-motion: reduce) { .u017-bub { --tilt: 0deg; } }
</style>

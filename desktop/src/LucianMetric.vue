<!-- Lucian UX/UI Prompt #098 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#098 -->
<script setup>
import { computed, ref, useId, watch } from 'vue'

const props = defineProps({
  label: { type: String, required: true },
  value: { type: [Number, String], default: '—' },
  points: { type: Array, default: () => [] },
  live: Boolean,
})
const gradient = useId()
const digits = Array.from({ length: 10 }, (_, digit) => digit)
const paused = ref(false)
const displayedValue = ref(props.value)
const displayedPoints = ref(props.points)
watch([() => props.value, () => props.points, paused], ([value, points, hold]) => {
  if (hold) return
  displayedValue.value = value
  displayedPoints.value = points
})
watch(() => props.live, (live) => { if (!live) paused.value = false })

const text = computed(() => String(displayedValue.value))
const chars = computed(() => Array.from(text.value))
const spark = computed(() => {
  const points = displayedPoints.value.filter(Number.isFinite).slice(-24)
  if (points.length < 2) return null
  const minimum = Math.min(...points)
  const maximum = Math.max(...points)
  const padding = (maximum - minimum) * .35 || 1
  const coordinates = points.map((value, index) => [
    8 + index * (324 / (points.length - 1)),
    8 + 112 * (maximum + padding - value) / (maximum - minimum + 2 * padding),
  ])
  const line = coordinates.map(([x, y], index) => `${index ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ')
  return { line, area: `${line} L332 128 L8 128 Z`, end: coordinates.at(-1) }
})
</script>

<template>
  <div class="ux u098" :class="{ paused }">
    <div class="u098-h">
      <slot name="icon" />
      <span v-if="live" class="u098-live" aria-hidden="true"></span>
      <span>{{ label }}</span>
      <button v-if="live && spark" type="button" class="u098-pp" :aria-pressed="paused"
        :aria-label="paused ? `恢复${label}更新` : `暂停${label}更新`" @click="paused = !paused">
        <svg viewBox="0 0 14 14" aria-hidden="true">
          <path v-if="paused" d="M3.5 2.2v9.6L11.6 7z" />
          <template v-else><rect x="3" y="2.5" width="3" height="9" rx="1" /><rect x="8" y="2.5" width="3" height="9" rx="1" /></template>
        </svg>
      </button>
    </div>
    <div class="u098-num" role="img" :aria-label="`${label} ${text}`">
      <template v-for="(char, index) in chars" :key="index">
        <span v-if="/^[0-9]$/.test(char)" class="u098-col" :style="{ '--d': char, '--i': index }" aria-hidden="true">
          <span v-for="digit in digits" :key="digit">{{ digit }}</span>
        </span>
        <span v-else class="u098-sym" :class="{ sm: char === '%' }" aria-hidden="true">{{ char === ' ' ? '\u00a0' : char }}</span>
      </template>
    </div>
    <div v-if="spark" class="u098-sp" aria-hidden="true">
      <svg viewBox="0 0 340 128" preserveAspectRatio="none">
        <defs><linearGradient :id="gradient" class="u098-gd" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-opacity=".26" /><stop offset="1" stop-opacity="0" /></linearGradient></defs>
        <path :fill="`url(#${gradient})`" :d="spark.area" /><path class="u098-ln" :d="spark.line" />
        <circle class="u098-hd" r="5" :cx="spark.end[0]" :cy="spark.end[1]" />
      </svg>
    </div>
  </div>
</template>

<style scoped>
.u098 {
  --u098-row: 26px;
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 12px 14px 10px;
  border-radius: 13px;
  background: var(--ux-surface);
  box-shadow: 0 0 0 1px var(--ux-line);
  overflow: hidden;
}
.u098-h { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; color: var(--ux-ink-2); font-size: 12px; font-weight: 650; }
.u098-live {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--ux-danger);
  box-shadow: 0 0 0 0 color-mix(in srgb, var(--ux-danger) 50%, transparent);
  animation: u098-live 1.6s ease-out infinite;
}
.u098.paused .u098-live { background: var(--ux-ink-3); animation: none; }
.u098-pp {
  display: grid;
  place-items: center;
  margin-left: auto;
  width: 29px;
  height: 29px;
  padding: 0;
  border: 0;
  border-radius: 11px;
  color: var(--ux-ink-2);
  background: var(--ux-surface-2);
  transition: background-color .2s, transform .3s var(--ux-spring);
}
.u098-pp:hover { background: var(--ux-surface-3); color: var(--ux-ink); }
.u098-pp:active { transform: scale(.9); }
.u098-pp svg { width: 14px; height: 14px; fill: currentColor; }
.u098-num {
  display: flex;
  align-items: flex-start;
  height: var(--u098-row);
  margin-top: 5px;
  overflow: hidden;
  mask-image: linear-gradient(transparent, #000 9%, #000 91%, transparent);
  font-size: 21px;
  font-weight: 800;
  line-height: var(--u098-row);
  font-variant-numeric: tabular-nums;
  letter-spacing: -.035em;
}
.u098-col {
  display: inline-flex;
  flex-direction: column;
  transform: translateY(calc(var(--d) * var(--u098-row) * -1));
  transition: transform .9s cubic-bezier(.3, 1.25, .5, 1);
  transition-delay: calc(var(--i) * 45ms);
}
.u098-col span { height: var(--u098-row); }
.u098-sym { display: inline-block; }
.u098-sym.sm { margin-left: 2px; font-size: 14px; }
.u098-sp { height: 48px; margin: 7px 0 0; overflow: hidden; }
.u098-sp svg { display: block; width: 100%; height: 100%; overflow: visible; }
.u098-ln { fill: none; stroke: var(--ux-accent); stroke-width: 2.4; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.u098-gd stop { stop-color: var(--ux-accent); }
.u098-hd { fill: var(--ux-accent); stroke: var(--ux-surface); stroke-width: 2.5; }
@keyframes u098-live { to { box-shadow: 0 0 0 8px color-mix(in srgb, var(--ux-danger) 0%, transparent); } }
</style>

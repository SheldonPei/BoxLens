<!-- Lucian UX/UI Prompt #083 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#083 -->
<script setup>
import { computed } from 'vue'

const props = defineProps({
  value: Number,
  max: { type: Number, default: 100 },
  complete: Boolean,
})

const maximum = computed(() => Number.isFinite(props.max) && props.max > 0 ? props.max : 100)
const current = computed(() => Number.isFinite(props.value)
  ? Math.min(maximum.value, Math.max(0, props.value))
  : undefined)
</script>

<template>
  <div class="ux u083 u083-trk" :class="{ 'is-det': current !== undefined, 'is-done': complete }"
    role="progressbar" aria-label="进度" aria-valuemin="0" :aria-valuemax="maximum" :aria-valuenow="current"
    :style="{ '--p': (current ?? 0) / maximum }">
    <span class="u083-seg a" aria-hidden="true"></span>
    <span class="u083-seg b" aria-hidden="true"></span>
    <span class="u083-fill" aria-hidden="true"></span>
  </div>
</template>

<style scoped>
.u083-trk { position: relative; width: 100%; height: 6px; border-radius: 3px; background: var(--ux-surface-3); overflow: hidden; }
.u083-seg, .u083-fill { position: absolute; inset-block: 0; border-radius: inherit; background: var(--ux-accent); }
.u083-seg { transition: opacity .4s; }
.u083-seg.a { animation: u083-a 1.6s cubic-bezier(.65, .05, .35, 1) infinite; }
.u083-seg.b { animation: u083-b 1.6s cubic-bezier(.25, .6, .4, 1) .55s infinite; }
@keyframes u083-a { 0% { left: -35%; right: 100%; } 60%, 100% { left: 100%; right: -90%; } }
@keyframes u083-b { 0% { left: -200%; right: 100%; } 60%, 100% { left: 107%; right: -8%; } }
.u083-fill {
  inset-inline: 0;
  transform-origin: 0 50%;
  transform: scaleX(var(--p));
  opacity: 0;
  transition: transform .5s var(--ux-ease), opacity .3s, background-color .4s;
}
.u083.is-det .u083-fill { opacity: 1; }
.u083.is-det .u083-seg { opacity: 0; animation-play-state: paused; }
.u083.is-done .u083-fill { background: var(--ux-mint); }

@media (prefers-reduced-motion: reduce) {
  .u083-seg.a { animation: none; left: 5%; right: 68%; }
  .u083-seg.b { animation: none; left: 51%; right: 13%; }
}
</style>

<!-- Lucian UX/UI Prompt #449 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#449 -->
<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  page: { type: Number, required: true },
  count: { type: Number, required: true },
  label: { type: String, default: '分页' },
  disabled: Boolean,
})
const emit = defineEmits(['update:page'])
const backwards = ref(false)
const current = computed(() => Math.max(1, Math.min(props.count, props.page)))
const pages = computed(() => {
  const end = props.count
  const page = current.value
  if (end < 8) return Array.from({ length: end }, (_, index) => index + 1)
  if (page <= 4) return [1, 2, 3, 4, 5, null, end]
  if (page >= end - 3) return [1, null, end - 4, end - 3, end - 2, end - 1, end]
  return [1, null, page - 1, page, page + 1, null, end]
})
watch(current, (page, previous) => { backwards.value = page < previous })

function go(page) {
  if (!props.disabled && page && page >= 1 && page <= props.count && page !== current.value) {
    emit('update:page', page)
  }
}
</script>

<template>
  <nav class="ux u449" :aria-label="label">
    <div class="u449-nav" :class="{ 'is-back': backwards, 'has-many': pages.length >= 5 }">
      <button class="u449-ar" type="button" aria-label="上一页" :disabled="disabled || current === 1" @click="go(current - 1)">
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" /></svg>
      </button>
      <div class="u449-sl" :style="{ '--slots': pages.length, '--at': pages.indexOf(current) }">
        <span class="u449-pill" aria-hidden="true"><i :key="current"></i></span>
        <template v-for="(number, index) in pages" :key="index">
          <button class="u449-n" type="button" :disabled="disabled || !number" :aria-hidden="number ? undefined : true"
            :aria-label="number ? `第 ${number} 页` : undefined" :title="number ? `第 ${number} 页` : undefined"
            :aria-current="number === current ? 'page' : undefined" @click="go(number)">
            <Transition name="u449-roll"><span :key="number">{{ number ?? '…' }}</span></Transition>
          </button>
        </template>
      </div>
      <button class="u449-ar" type="button" aria-label="下一页" :disabled="disabled || current === count" @click="go(current + 1)">
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" /></svg>
      </button>
    </div>
    <p class="u449-live" role="status">第 {{ current }} 页，共 {{ count }} 页</p>
  </nav>
</template>

<style scoped>
.u449 { position: relative; display: grid; place-items: center; min-width: 0; container-type: inline-size; }
.u449-nav {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px;
  max-width: 100%;
  border-radius: 16px;
  background: var(--ux-surface);
  box-shadow: inset 0 0 0 1px var(--ux-line), 0 10px 26px -18px var(--ux-shadow-strong);
}
.u449-ar {
  display: grid;
  place-items: center;
  flex: 0 1 32px;
  width: 32px;
  height: 36px;
  padding: 0;
  border: 0;
  border-radius: 10px;
  background: none;
  color: var(--ux-ink-2);
  transition: background .2s, color .2s, opacity .25s, transform .35s var(--ux-spring);
}
.u449-ar:hover:not(:disabled), .u449-n:hover:not(:disabled):not([aria-current]) { background: var(--ux-surface-2); color: var(--ux-ink); }
.u449-ar:active:not(:disabled) { transform: scale(.9); }
.u449-ar:disabled { opacity: .3; }
.u449-ar svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.u449 button:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 1px; }
.u449-sl { --step: calc((100% + 2px) / var(--slots)); position: relative; display: grid; grid-template-columns: repeat(var(--slots), minmax(0, 32px)); gap: 2px; }
.u449-pill { position: absolute; inset: 0 auto 0 0; width: calc(var(--step) - 2px); left: calc(var(--at) * var(--step)); transition: left .55s var(--ux-spring); }
.u449-pill i { display: block; height: 100%; border-radius: 10px; background: var(--ux-ink); animation: u449-sq .55s var(--ux-ease); }
@keyframes u449-sq { 35% { scale: 1.22 .9; } }
.u449-n {
  position: relative;
  width: 100%;
  min-width: 0;
  height: 36px;
  padding: 0;
  border: 0;
  border-radius: 10px;
  background: none;
  color: var(--ux-ink-2);
  font-size: 13.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  overflow: hidden;
  transition: color .3s, background .2s;
}
.u449-n[aria-current] { color: var(--ux-surface); opacity: 1; }
.u449-n[aria-hidden] { color: var(--ux-ink-3); opacity: 1; }
.u449-n span { position: absolute; inset: 0; display: grid; place-items: center; }
.u449-roll-enter-active { transition: transform .4s var(--ux-spring), opacity .4s; }
.u449-roll-leave-active { transition: transform .3s var(--ux-ease), opacity .3s; }
.u449-nav { --direction: 1; }
.u449-nav.is-back { --direction: -1; }
.u449-roll-enter-from { transform: translateY(calc(22px * var(--direction))); opacity: 0; }
.u449-roll-leave-to { transform: translateY(calc(-22px * var(--direction))); opacity: 0; }
.u449-live { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@container (max-width: 200px) {
  .u449-nav.has-many {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    width: 100%;
  }
  .has-many .u449-sl { grid-area: 1 / 1 / 2 / 3; grid-template-columns: repeat(var(--slots), minmax(0, 1fr)); }
  .has-many .u449-ar { grid-row: 2; }
  .has-many .u449-ar:last-child { justify-self: end; }
  .has-many .u449-n { font-size: 11px; }
}
</style>

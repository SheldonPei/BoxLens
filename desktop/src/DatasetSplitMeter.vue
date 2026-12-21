<!-- Lucian UX/UI Prompt #472 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#472 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({ counts: { type: Object, required: true }, labels: { type: Object, required: true } })
const root = ref(null)
const active = ref(null)
const focused = ref(null)
const visible = ref(false)
const shown = ref(0)
const items = computed(() => Object.entries(props.labels).map(([key, label]) => ({ key, label, ...props.counts[key] })))
const total = computed(() => items.value.reduce((sum, item) => sum + item.images, 0))
const current = computed(() => items.value.find(({ key }) => key === active.value))
const segments = computed(() => items.value.filter(({ images }) => images > 0))
const percentage = images => total.value ? Math.round(images / total.value * 100) : 0
let observer
let frame

function play() {
  visible.value = true
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    shown.value = total.value
    return
  }
  const started = performance.now()
  const step = now => {
    const position = Math.min(1, Math.max(0, (now - started - 120) / 1250))
    shown.value = Math.round(total.value * (1 - (1 - position) ** 3))
    if (position < 1) frame = requestAnimationFrame(step)
  }
  frame = requestAnimationFrame(step)
}

onMounted(() => {
  observer = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) {
      observer.disconnect()
      play()
    }
  }, { threshold: .4 })
  observer.observe(root.value)
})
onBeforeUnmount(() => {
  observer?.disconnect()
  cancelAnimationFrame(frame)
})
watch(total, value => {
  if (!visible.value) return
  cancelAnimationFrame(frame)
  shown.value = value
})
</script>

<template>
  <section ref="root" class="ux u472" :class="{ 'is-in': visible, 'is-hl': current }" aria-label="划分分布">
    <div class="u472-c">
      <div class="u472-hd">
        <h3>划分分布</h3>
        <div class="u472-sw" aria-hidden="true">
          <p class="u472-us">共 <b>{{ shown }}</b> 张图片</p>
          <p class="u472-si"><template v-if="current"><i :data-key="current.key"></i><b>{{ current.images }}</b> 张 · {{ percentage(current.images) }}%</template></p>
        </div>
        <span class="u472-sr">共 {{ total }} 张图片</span>
      </div>
      <div class="u472-bar" aria-hidden="true" @pointerleave="active = focused">
        <span v-for="(item, index) in segments" :key="item.key" class="u472-s" :class="{ 'is-on': item.key === active }"
          :data-key="item.key" :style="{ '--u472-i': index, '--u472-w': item.images / total }"
          @pointerenter="active = item.key"></span>
      </div>
      <ul class="u472-lg">
        <li v-for="item in items" :key="item.key">
          <button type="button" :data-key="item.key" :class="{ 'is-on': item.key === active }"
            :aria-label="`${item.label}，${item.images} 张，${percentage(item.images)}%`"
            @pointerenter="active = item.key" @pointerleave="active = focused"
            @focus="focused = active = item.key" @blur="focused = active = null" @click="active = item.key">
            <i aria-hidden="true"></i>{{ item.label }} <b>{{ item.images }}</b>
          </button>
          <small>{{ item.boxes }} 个框 · {{ item.classes }} 类 · {{ item.negatives }} 负样本</small>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.u472 { padding: 0 14px 13px; min-width: 0; }
.u472-c {
  padding: 18px 16px 16px;
  border-radius: 20px;
  background: light-dark(var(--ux-surface), var(--ux-surface-2));
  box-shadow: 0 0 0 1px var(--ux-line), 0 1px 2px var(--ux-shadow), 0 20px 40px -26px var(--ux-shadow-strong);
}
.u472-hd { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.u472-hd h3 { margin: 0; font-size: 15px; font-weight: 750; letter-spacing: -.02em; }
.u472-sw { display: grid; justify-items: end; align-items: center; height: 18px; overflow: hidden; }
.u472-sw > p {
  grid-area: 1/1;
  display: flex;
  align-items: center;
  gap: 5px;
  margin: 0;
  font-size: 12px;
  color: var(--ux-ink-2);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
  transition: opacity .22s var(--ux-ease), transform .45s cubic-bezier(.34, 1.5, .5, 1), filter .22s;
}
.u472-sw b { font-weight: 750; color: var(--ux-ink); }
.u472-si { opacity: 0; transform: translateY(12px); filter: blur(2px); }
.u472-si i { width: 8px; height: 8px; border-radius: 50%; background: var(--u472-c); }
.u472.is-hl .u472-us { opacity: 0; transform: translateY(-12px); filter: blur(2px); }
.u472.is-hl .u472-si { opacity: 1; transform: none; filter: none; }
.u472-bar { display: flex; gap: 2px; height: 28px; margin: 12px 0 6px; }
.u472-s {
  position: relative;
  flex: 0 1 0;
  height: 100%;
  min-width: 0;
  transition: flex-basis .95s cubic-bezier(.22, .9, .24, 1), opacity .3s var(--ux-ease);
  transition-delay: calc(var(--u472-i) * 90ms + 120ms), 0s;
}
.u472.is-in .u472-s { flex-basis: calc(100% * var(--u472-w)); }
.u472-s::before {
  content: '';
  position: absolute;
  inset: 50% 0 auto;
  height: 12px;
  margin-top: -6px;
  border-radius: 3px;
  background: var(--u472-c);
  transition: height .5s cubic-bezier(.34, 1.8, .5, 1), margin-top .5s cubic-bezier(.34, 1.8, .5, 1), border-radius .3s;
}
.u472-s:first-child::before { border-start-start-radius: 6px; border-end-start-radius: 6px; }
.u472-s:last-child::before { border-start-end-radius: 6px; border-end-end-radius: 6px; }
.u472.is-hl .u472-s { opacity: .38; }
.u472.is-hl .u472-s.is-on { opacity: 1; }
.u472-s.is-on::before { height: 22px; margin-top: -11px; border-radius: 6px; }
.u472-lg { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; margin: 0; padding: 0; list-style: none; }
.u472-lg button {
  display: flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 4px;
  border: 0;
  border-radius: 8px;
  background: none;
  font-size: 12px;
  font-weight: 550;
  color: var(--ux-ink-2);
  transition: background-color .2s, color .2s;
}
.u472-lg button:hover, .u472-lg button.is-on { background: light-dark(var(--ux-surface-2), var(--ux-surface-3)); color: var(--ux-ink); }
.u472-lg button:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 0; }
.u472-lg small { padding: 0 4px; font-size: 11px; color: var(--ux-ink-3); }
.u472-lg i { width: 8px; height: 8px; border-radius: 50%; background: var(--u472-c); transition: transform .4s cubic-bezier(.34, 1.8, .5, 1); }
.u472-lg button.is-on i { transform: scale(1.35); }
.u472-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.u472 [data-key='train'] { --u472-c: var(--ux-accent); }
.u472 [data-key='val'] { --u472-c: light-dark(#a56d21, #f6bb70); }
.u472 [data-key='test'] { --u472-c: light-dark(#237b71, #70cab5); }
@media (prefers-reduced-motion: reduce) { .u472-s { flex-basis: calc(100% * var(--u472-w)); } }
</style>

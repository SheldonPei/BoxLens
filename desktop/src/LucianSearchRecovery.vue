<!-- Lucian UX/UI Prompt #092 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#092 -->
<script setup>
import { computed } from 'vue'

const props = defineProps({
  title: { type: String, default: '当前筛选没有结果' },
  description: { type: String, default: '' },
  suggestions: { type: Array, default: () => [] },
  canReset: Boolean,
})
const emit = defineEmits(['remove', 'reset'])
const suggestions = computed(() => props.suggestions.filter(({ count }) => count > 0)
  .sort((first, second) => second.count - first.count).slice(0, 2))
</script>

<template>
  <div class="ux u092 empty">
    <div class="u092-none">
      <div class="u092-art" aria-hidden="true">
        <svg viewBox="0 0 150 92">
          <path class="u092-shelf" d="M8 30h134M8 56h134M8 82h134" />
          <g class="u092-lens">
            <circle cx="34" cy="38" r="20" />
            <path class="gl" d="M24 30a12 12 0 0 1 8-5" />
            <path d="M48 52l14 14" />
          </g>
        </svg>
      </div>
      <div role="status">
        <p class="u092-nt">{{ title }}</p>
        <p v-if="description || suggestions.length || canReset" class="u092-ns">
          {{ description || (suggestions.length ? '放宽一个条件即可查看结果。' : '清除筛选或换一个搜索词。') }}
        </p>
      </div>
      <div v-if="suggestions.length || canReset" class="u092-sgs" :class="{ pop: !suggestions.length }">
        <button v-for="({ key, label, count }, index) in suggestions" :key="key" type="button" class="u092-sg"
          :style="{ '--i': index }" :aria-label="`移除${label}，查看 ${count} 条结果`" @click="emit('remove', key)">
          <s>{{ label }}</s><span><b>{{ count }} 条结果</b></span>
          <svg viewBox="0 0 15 15" aria-hidden="true"><path d="M3 7.5h9M8.5 4l3.5 3.5L8.5 11" /></svg>
        </button>
        <button v-if="canReset" type="button" class="u092-sg u092-rs" @click="emit('reset')">重置筛选</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.u092 { min-width: 0; padding-block: 4px 10px; }
.u092-none { display: flex; flex-direction: column; align-items: center; text-align: center; }
.u092-art { width: 150px; max-width: 100%; height: 92px; }
.u092-art svg { width: 100%; height: 100%; overflow: visible; }
.u092-shelf { stroke: var(--ux-line-2); stroke-width: 3; stroke-linecap: round; stroke-dasharray: 2 9; }
.u092-lens { animation: u092-scan 3.6s ease-in-out infinite; }
.u092-lens circle { fill: color-mix(in srgb, var(--ux-accent) 12%, transparent); stroke: var(--ux-ink); stroke-width: 5; }
.u092-lens path { stroke: var(--ux-ink); stroke-width: 7; stroke-linecap: round; }
.u092-lens .gl { fill: none; stroke: #fff; stroke-opacity: .7; stroke-width: 3; }
.u092-nt { margin: 10px 0 0; font-size: 16.5px; font-weight: 850; letter-spacing: -.035em; }
.u092-ns { margin: 4px 0 0; font-size: 12.5px; font-weight: 600; color: var(--ux-ink-3); }
.u092-sgs { display: flex; flex-direction: column; gap: 6px; width: min(100%, 340px); margin-top: 14px; }
.u092-sg {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 46px;
  padding: 3px 12px 3px 8px;
  border: 0;
  border-radius: 14px;
  background: var(--ux-surface-2);
  color: var(--ux-ink-2);
  font-size: 13px;
  font-weight: 700;
  text-align: left;
  animation: u092-up .45s var(--ux-spring) backwards;
  animation-delay: calc(var(--i, 0) * 80ms + .1s);
  transition: background-color .2s, transform .3s var(--ux-spring);
}
.u092-sg:hover { background: var(--ux-surface-3); color: var(--ux-ink); }
.u092-sg:active { transform: scale(.97); }
.u092-sg s {
  min-width: 0;
  max-width: 60%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  line-height: 28px;
  padding: 0 10px;
  border-radius: 999px;
  background: var(--ux-surface);
  box-shadow: inset 0 0 0 1px var(--ux-line-2);
  text-decoration-color: var(--ux-danger);
  color: var(--ux-ink);
}
.u092-sg span { flex: 1; }
.u092-sg b { color: var(--ux-accent); }
.u092-sg svg {
  width: 15px;
  height: 15px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform .3s var(--ux-spring);
}
.u092-sg:hover svg { transform: translateX(3px); }
.u092-rs { align-self: center; min-height: 36px; padding: 0 14px; border-radius: 999px; }
@keyframes u092-up { from { opacity: 0; transform: translateY(14px) scale(.95); } }
@keyframes u092-scan {
  0%, 100% { transform: translate(0, 0) rotate(0); }
  25% { transform: translate(46px, 10px) rotate(8deg); }
  50% { transform: translate(78px, -4px) rotate(-4deg); }
  75% { transform: translate(30px, -8px) rotate(-10deg); }
}
</style>

<!-- Lucian UX/UI Prompt #166 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#166 -->
<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  entries: { type: Array, required: true },
  done: { type: Number, default: 0 },
  total: { type: Number, default: 0 },
})
const errorsOnly = ref(false)
const visible = computed(() => errorsOnly.value ? props.entries.filter(entry => entry.error) : props.entries)
</script>

<template>
  <section class="ux u166 panel" aria-label="训练日志">
    <header class="u166-inline">
      <div><h2>训练日志</h2><small v-if="total" class="mono">{{ done }} / {{ total }} 轮</small></div>
      <button class="u166-filter" type="button" :aria-pressed="errorsOnly" @click="errorsOnly = !errorsOnly">仅错误</button>
    </header>
    <div v-if="entries.length" class="u166-terminal" role="log" aria-label="训练日志记录" tabindex="0">
      <div v-for="entry in visible" :key="entry.id" class="u166-log">
        <time :datetime="entry.timestamp">{{ entry.time }}</time>
        <b :class="entry.error ? 'error' : 'info'">{{ entry.error ? '错误' : '信息' }}</b>
        <span>{{ entry.text }}</span>
      </div>
      <p v-if="!visible.length" class="u166-status">暂无错误记录。</p>
    </div>
    <p v-else class="u166-status">启动训练后，日志和轮次进度会显示在这里。</p>
    <p v-if="entries.length" class="u166-status" aria-live="polite">显示 {{ visible.length }} / {{ entries.length }} 条</p>
  </section>
</template>

<style scoped>
.u166 {
  min-width: 0;
  width: 100%;
  padding: 12px;
  border-radius: 8px;
  background: var(--ux-surface);
  font-size: 13px;
  line-height: 1.45;
}
.u166-inline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding-bottom: 8px;
}
.u166-inline h2 { margin: 0; font-size: 15px; font-weight: 650; }
.u166-inline small { color: var(--ux-ink-2); font-size: 12px; }
.u166-filter {
  min-height: 44px;
  padding: 8px 12px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: var(--ux-surface-2);
  font-size: 12px;
  transition: background .2s, transform .3s var(--ux-ease);
}
.u166-filter[aria-pressed='true'] { border-color: var(--ux-accent); background: var(--ux-accent-soft); }
.u166-filter:active { transform: scale(.97); }
.u166-terminal { min-height: 0; max-height: min(55vh, 520px); overflow: auto; }
.u166-log {
  display: grid;
  grid-template-columns: auto 31px minmax(0, 1fr);
  gap: 6px;
  padding: 7px 0;
  border-bottom: 1px solid var(--ux-line);
  font-family: 'Cascadia Mono', Consolas, monospace;
  font-size: 11px;
  line-height: 1.5;
  animation: u166-line .4s var(--ux-ease);
}
.u166-log span { white-space: pre-wrap; overflow-wrap: anywhere; }
.u166-log time, .u166-status { color: var(--ux-ink-2); }
.u166-log .error { color: var(--ux-danger); font-weight: 800; }
.u166-log .info { color: var(--ux-mint); }
.u166-status { margin: 8px 0 0; font-size: 12px; }
@keyframes u166-line { from { transform: translateY(12px); opacity: 0; } }
</style>

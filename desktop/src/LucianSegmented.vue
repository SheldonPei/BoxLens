<!-- Lucian UX/UI Prompt #416 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#416 -->
<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({ label: { type: String, required: true }, options: { type: Array, required: true }, disabled: Boolean })
const model = defineModel({ type: String, required: true })
const list = ref(null)
const direction = ref(1)
const selected = computed(() => Math.max(0, props.options.findIndex(({ value }) => value === model.value)))
const thumb = computed(() => ({
  '--l': `calc(4px + (100% - 8px) * ${selected.value / props.options.length})`,
  '--r': `calc(4px + (100% - 8px) * ${(props.options.length - selected.value - 1) / props.options.length})`,
  '--tl': direction.value > 0 ? '.62s' : '.38s',
  '--tr': direction.value > 0 ? '.38s' : '.62s',
}))
watch(selected, (index, previous) => { direction.value = Math.sign(index - previous) })

function handleArrow(event) {
  if (props.disabled) return
  const count = props.options.length
  const steps = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }
  const ends = { Home: 0, End: count - 1 }
  const index = ends[event.key] ?? (steps[event.key] ? (selected.value + steps[event.key] + count) % count : undefined)
  if (index === undefined) return
  event.preventDefault()
  model.value = props.options[index].value
  list.value.querySelectorAll('button')[index].focus({ preventScroll: true })
}
</script>

<template>
  <div class="ux u416">
    <div ref="list" class="u416-tl" role="radiogroup" :aria-label="label" @keydown="handleArrow">
      <span class="u416-th" :style="thumb" aria-hidden="true"></span>
      <button v-for="(option, index) in options" :key="option.value" class="u416-tab" type="button" role="radio"
        :aria-checked="index === selected" :aria-keyshortcuts="option.shortcut" :title="option.shortcut ? `快捷键 ${option.shortcut}` : undefined"
        :tabindex="index === selected ? 0 : -1" :disabled="disabled" @click="model = option.value">
        {{ option.label }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.u416 { min-width: 0; }
.u416 .u416-tl {
  position: relative;
  display: flex;
  width: max-content;
  max-width: 100%;
  padding: 4px;
  border-radius: 14px;
  background: var(--ux-surface-2);
  box-shadow: inset 0 0 0 1px var(--ux-line);
}
.u416 .u416-th {
  position: absolute;
  top: 4px;
  bottom: 4px;
  left: var(--l);
  right: var(--r);
  border-radius: 10px;
  background: var(--ux-surface);
  box-shadow: 0 0 0 1px var(--ux-line), 0 1px 2px var(--ux-shadow), 0 6px 14px -8px var(--ux-shadow-strong);
  transition: left var(--tl) cubic-bezier(.3, 1.25, .45, 1), right var(--tr) cubic-bezier(.3, 1.25, .45, 1);
}
.u416 .u416-tab {
  position: relative;
  z-index: 1;
  flex: 1 1 88px;
  width: 88px;
  min-width: 0;
  min-height: 34px;
  padding: 4px;
  border: 0;
  border-radius: 10px;
  background: none;
  color: var(--ux-ink-3);
  font-size: 13px;
  font-weight: 650;
  transition: color .25s;
}
.u416 .u416-tab:hover { color: var(--ux-ink-2); }
.u416 .u416-tab[aria-checked='true'] { color: var(--ux-ink); }
.u416 .u416-tab:focus-visible { outline-offset: 2px; }
</style>

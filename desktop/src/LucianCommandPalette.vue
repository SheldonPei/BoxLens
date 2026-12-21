<!-- Lucian UX/UI Prompt #046 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#046 -->
<script setup>
import { computed, nextTick, ref, useId, watch } from 'vue'
import { Search, X } from '@lucide/vue'

const props = defineProps({ items: { type: Array, required: true } })
const emit = defineEmits(['execute'])
const dialog = ref(null)
const input = ref(null)
const list = ref(null)
const search = ref('')
const selection = ref(0)
const listId = useId()
const query = computed(() => search.value.trim().toLowerCase())
const results = computed(() => props.items.flatMap((item) => {
  const label = item[1]
  const start = label.toLowerCase().indexOf(query.value)
  if (start < 0) return []
  const end = start + query.value.length
  return [{ item, before: label.slice(0, start), match: label.slice(start, end), after: label.slice(end) }]
}))
const current = computed(() => results.value[selection.value])

watch(query, () => {
  selection.value = 0
  if (list.value) list.value.parentElement.scrollTop = 0
})

function toggle() {
  if (dialog.value.open) {
    dialog.value.close()
    return
  }
  search.value = ''
  selection.value = 0
  list.value.parentElement.scrollTop = 0
  dialog.value.showModal()
  input.value.focus()
}

function run(result) {
  if (!result) return
  dialog.value.close()
  emit('execute', result.item)
}

async function keys(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Enter') {
    event.preventDefault()
    run(current.value)
    return
  }
  const step = { ArrowUp: -1, ArrowDown: 1 }[event.key]
  const count = results.value.length
  if (!step || !count) return
  event.preventDefault()
  selection.value = (selection.value + step + count) % count
  await nextTick()
  list.value?.children[selection.value]?.scrollIntoView({ block: 'nearest' })
}

defineExpose({ toggle })
</script>

<template>
  <dialog ref="dialog" class="ux u046 u046-pal" aria-label="搜索命令"
    @click.self="dialog.close()">
    <div class="u046-field">
      <Search :size="19" aria-hidden="true" />
      <input ref="input" v-model="search" class="u046-in" type="text" role="combobox" aria-expanded="true"
        aria-autocomplete="list" :aria-controls="listId" :aria-activedescendant="current ? `${listId}-${selection}` : undefined"
        autocomplete="off" spellcheck="false" placeholder="搜索页面或命令" aria-label="搜索命令" @keydown="keys">
      <button class="icon-button u046-close" type="button" aria-label="关闭搜索" title="关闭搜索 (Esc)" @click="dialog.close()">
        <X :size="17" aria-hidden="true" />
      </button>
    </div>
    <div class="u046-body">
      <span v-if="current" class="u046-hl" aria-hidden="true" :style="{ '--y': `calc(${selection} * var(--row-height) + 6px)` }"></span>
      <ul :id="listId" ref="list" class="u046-list" role="listbox" aria-label="匹配的命令">
        <li v-for="(result, index) in results" :id="`${listId}-${index}`" :key="result.item[0]" class="u046-op"
          role="option" :aria-selected="selection === index" :style="{ '--i': Math.min(index, 10) }"
          @pointermove="selection = index" @mousedown.prevent @click="run(result)">
          <span class="u046-ic" aria-hidden="true"><component :is="result.item[2]" :size="15" /></span>
          <span>{{ result.before }}<mark v-if="result.match">{{ result.match }}</mark>{{ result.after }}</span>
        </li>
      </ul>
      <p v-if="!results.length" class="u046-empty" role="status">没有匹配的命令。</p>
    </div>
    <div class="u046-foot" aria-hidden="true">
      <span><kbd class="u046-kbd">↑ ↓</kbd>选择</span>
      <span><kbd class="u046-kbd">Enter</kbd>执行</span>
      <span><kbd class="u046-kbd">Esc</kbd>关闭</span>
    </div>
  </dialog>
</template>

<style scoped>
.u046-pal {
  --row-height: 46px;
  width: min(460px, calc(100% - 32px));
  max-height: min(460px, 82vh);
  margin-top: min(13vh, 110px);
  padding: 0;
  overflow: hidden;
  border: 0;
  border-radius: 24px;
  background: var(--ux-surface);
  box-shadow: 0 0 0 1px var(--ux-line), 0 34px 60px -34px var(--ux-shadow-strong);
  clip-path: inset(0 0 calc(100% - 56px) 0 round 28px);
  transition: clip-path .5s var(--ux-ease), display .5s allow-discrete, overlay .5s allow-discrete;
}
.u046-pal[open] {
  display: flex;
  flex-direction: column;
  min-height: min(370px, 82vh);
  clip-path: inset(0 round 24px);
  transition: clip-path .6s var(--ux-ease), display .5s allow-discrete, overlay .5s allow-discrete;
}
@starting-style {
  .u046-pal[open] { clip-path: inset(0 0 calc(100% - 56px) 0 round 28px); }
}
.u046-field {
  display: flex;
  align-items: center;
  flex: none;
  gap: 10px;
  height: 56px;
  padding: 0 14px 0 18px;
  border-bottom: 1px solid var(--ux-line);
  color: var(--ux-ink-3);
}
.u046-field > :deep(svg) { flex: none; }
.u046-in { flex: 1; min-width: 0; height: 100%; border: 0; padding: 0; background: none; font-size: 15.5px; font-weight: 560; color: var(--ux-ink); }
.u046-in:focus-visible { outline: none; }
.u046-in::placeholder { color: var(--ux-ink-3); }
.u046-field:has(.u046-in:focus-visible) { box-shadow: inset 0 -2px 0 var(--ux-accent); }
.u046-body { position: relative; flex: 1; min-height: 0; overflow: auto; scrollbar-width: thin; overscroll-behavior: contain; padding: 6px 8px; }
.u046-hl {
  position: absolute;
  inset-inline: 8px;
  top: 0;
  height: var(--row-height);
  border-radius: 13px;
  background: var(--ux-accent-soft);
  box-shadow: inset 3px 0 0 var(--ux-accent);
  transform: translateY(var(--y));
  transition: transform .4s var(--ux-spring), opacity .2s;
  pointer-events: none;
}
.u046-list { position: relative; margin: 0; padding: 0; list-style: none; }
.u046-op {
  display: flex;
  align-items: center;
  gap: 12px;
  height: var(--row-height);
  padding: 0 10px;
  border-radius: 13px;
  font-size: 14.5px;
  font-weight: 620;
  color: var(--ux-ink-2);
  cursor: pointer;
  animation: u046-in .45s var(--ux-spring) backwards;
  animation-delay: calc(var(--i) * 28ms);
}
.u046-op[aria-selected='true'] { color: var(--ux-ink); }
.u046-op mark { background: none; color: var(--ux-accent); font-weight: 800; }
.u046-ic { width: 28px; height: 28px; flex: none; border-radius: 9px; display: grid; place-items: center; background: var(--ux-surface-2); }
.u046-empty { padding: 40px 0; text-align: center; font-size: 14px; color: var(--ux-ink-3); }
@keyframes u046-in { from { opacity: 0; transform: translateY(8px); } }
.u046-foot {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 44px;
  flex: none;
  padding: 0 16px;
  border-top: 1px solid var(--ux-line);
  font-size: 12px;
  font-weight: 600;
  color: var(--ux-ink-3);
}
.u046-kbd {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 5px;
  margin: 0 4px 0 0;
  border: 0;
  border-radius: 7px;
  background: var(--ux-surface-2);
  box-shadow: inset 0 -1px 0 var(--ux-line-2);
  font-size: 11px;
  white-space: nowrap;
}
@media (max-width: 420px) { .u046-foot { padding-inline: 10px; gap: 7px; font-size: 11px; } }
</style>

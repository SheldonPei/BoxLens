<!-- Lucian UX/UI Prompt #031 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#031 -->
<script setup>
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'

const props = defineProps({
  label: { type: String, required: true },
  options: { type: Array, required: true },
  disabled: Boolean,
})
const selected = defineModel({ type: String, required: true })
const id = useId()
const trigger = ref(null)
const list = ref(null)
const open = ref(false)
const active = ref(0)
const placement = ref({})
const current = computed(() => props.options.findIndex(option => option.value === selected.value))
let terms = ''
let typedTimer

function place() {
  const edge = 8
  const gap = 8
  const box = trigger.value.getBoundingClientRect()
  const below = window.innerHeight - box.bottom - gap - edge
  const above = box.top - gap - edge
  const desired = Math.min(46 * props.options.length + 12, 288)
  const rises = below < desired && above > below
  const height = Math.max(0, Math.min(rises ? above : below, desired))
  const width = Math.max(0, Math.min(box.width, window.innerWidth - edge * 2))
  placement.value = {
    top: `${Math.max(edge, rises ? box.top - gap - height : box.bottom + gap)}px`,
    left: `${Math.max(edge, Math.min(box.left, window.innerWidth - width - edge))}px`,
    width: `${width}px`, maxHeight: `${height}px`,
    transformOrigin: rises ? '50% 100%' : '50% 0',
  }
}

function scrollToActive() {
  list.value.children[active.value + 1]?.scrollIntoView({ block: 'nearest' })
}

async function show() {
  if (trigger.value.matches(':disabled') || open.value) return
  active.value = Math.max(current.value, 0)
  open.value = true
  place()
  list.value.showPopover({ source: trigger.value })
  await nextTick()
  list.value.focus({ preventScroll: true })
  scrollToActive()
}

function hide(refocus = false) {
  if (!open.value) return
  open.value = false
  list.value.hidePopover()
  if (refocus) trigger.value.focus({ preventScroll: true })
}

function choose(index) {
  selected.value = props.options[index].value
  hide(true)
}

function onListKey(event) {
  const last = props.options.length - 1
  const destination = {
    ArrowDown: Math.min(last, active.value + 1),
    ArrowUp: Math.max(0, active.value - 1),
    Home: 0, End: last,
  }[event.key]
  if (event.key === 'Tab') return
  if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return
  event.preventDefault()
  event.stopPropagation()
  if (event.key === 'Enter' || event.key === ' ') { choose(active.value); return }
  if (event.key === 'Escape') { hide(true); return }
  if (destination !== undefined) active.value = destination
  else if (event.key.length === 1) {
    terms += event.key.toLocaleLowerCase()
    clearTimeout(typedTimer)
    typedTimer = setTimeout(() => { terms = '' }, 600)
    const match = props.options.findIndex(({ label, value }) => [label, value].some(term => term.toLocaleLowerCase().startsWith(terms)))
    if (match !== -1) active.value = match
  }
  scrollToActive()
}

watch(open, (shown, _previous, cleanup) => {
  if (!shown) { terms = ''; return }
  function onScroll(event) {
    if (event.target !== list.value) place()
  }
  window.addEventListener('resize', place)
  window.addEventListener('scroll', onScroll, true)
  cleanup(() => {
    window.removeEventListener('resize', place)
    window.removeEventListener('scroll', onScroll, true)
  })
})
watch(() => props.disabled, disabled => { if (disabled) hide() })
onBeforeUnmount(() => clearTimeout(typedTimer))
</script>

<template>
  <div class="ux u031" :class="{ 'is-open': open }">
    <span :id="`${id}-label`" class="u031-lab">{{ label }}</span>
    <button ref="trigger" type="button" class="u031-btn" :disabled="disabled || !options.length"
      aria-haspopup="listbox" :aria-controls="`${id}-list`" :aria-expanded="open"
      :aria-labelledby="`${id}-label ${id}-value`" @click="open ? hide(true) : show()"
      @mousedown="open && $event.preventDefault()"
      @keydown.up.prevent="show" @keydown.down.prevent="show">
      <span :id="`${id}-value`" class="u031-v">{{ options[current]?.label ?? '请选择' }}</span>
      <svg class="u031-car" viewBox="0 0 18 18" aria-hidden="true"><path d="M4.5 7l4.5 4.5L13.5 7" /></svg>
    </button>
    <ul :id="`${id}-list`" ref="list" class="u031-list" tabindex="-1" role="listbox" popover="auto"
      :aria-labelledby="`${id}-label`" :aria-activedescendant="open ? `${id}-opt-${active}` : undefined"
      :style="placement" @keydown="onListKey" @blur="hide()" @toggle="open = $event.newState === 'open'">
      <li class="u031-hl" role="presentation" aria-hidden="true" :style="{ '--i': active }"></li>
      <li v-for="(option, index) in options" :id="`${id}-opt-${index}`" :key="option.value" class="u031-o"
        role="option" :aria-selected="current === index" @pointermove="active = index" @mousedown.prevent @click="choose(index)">
        <span>{{ option.label }}</span>
        <svg class="u031-ck" viewBox="0 0 18 18" aria-hidden="true"><path d="M4 9.5l3.5 3.5L14 6" /></svg>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.u031 { min-width: 0; }
.u031-lab { display: block; margin: 0 2px 7px; font-size: 12.5px; font-weight: 700; color: var(--ux-ink-3); }
.u031-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  height: 56px;
  padding: 0 14px;
  border: 0;
  border-radius: 16px;
  background: var(--ux-surface-2);
  color: var(--ux-ink);
  text-align: left;
  box-shadow: inset 0 0 0 1.5px transparent;
  transition: box-shadow .25s var(--ux-ease), background-color .25s;
}
.u031-btn:hover:not(:disabled) { box-shadow: inset 0 0 0 1.5px var(--ux-line-2); }
.u031-btn:focus-visible, .u031-btn[aria-expanded='true'] {
  outline: 0;
  background: var(--ux-surface);
  box-shadow: inset 0 0 0 2px var(--ux-accent), 0 0 0 5px var(--ux-accent-soft);
}
.u031-v { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 14px; font-weight: 680; }
.u031-car { width: 18px; height: 18px; flex: none; fill: none; stroke: var(--ux-ink-3); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; transition: transform .45s var(--ux-spring); }
.u031-btn[aria-expanded='true'] .u031-car { transform: rotate(180deg); }
.u031-list {
  position: fixed;
  inset: auto;
  margin: 0;
  padding: 6px;
  overflow: auto;
  border: 0;
  border-radius: 18px;
  background: var(--ux-surface);
  color: var(--ux-ink);
  list-style: none;
  box-shadow: 0 0 0 1px var(--ux-line-2), 0 28px 56px -24px var(--ux-shadow-strong);
  outline: none;
  opacity: 0;
  transform: translateY(-6px) scaleY(.92);
  transition: opacity .2s var(--ux-ease), transform .4s var(--ux-spring), display .4s allow-discrete, overlay .4s allow-discrete;
}
.u031-list:popover-open {
  opacity: 1;
  transform: none;
  transition: opacity .2s var(--ux-ease), transform .45s var(--ux-spring);
}
@starting-style { .u031-list:popover-open { opacity: 0; transform: translateY(-6px) scaleY(.92); } }
.u031-hl {
  position: absolute;
  inset: 6px 6px auto;
  height: 46px;
  border-radius: 12px;
  background: var(--ux-surface-2);
  transform: translateY(calc(var(--i) * 46px));
  transition: transform .35s var(--ux-spring);
  pointer-events: none;
}
.u031-o { position: relative; display: flex; align-items: center; gap: 12px; height: 46px; padding: 0 10px; border-radius: 12px; cursor: pointer; font-size: 13px; font-weight: 620; }
.u031-o span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.u031-ck { width: 18px; height: 18px; flex: none; margin-left: auto; fill: none; stroke: var(--ux-accent); stroke-width: 2.6; stroke-linecap: round; stroke-linejoin: round; opacity: 0; transform: scale(.4); transition: opacity .2s, transform .4s var(--ux-spring); }
.u031-o[aria-selected='true'] .u031-ck { opacity: 1; transform: none; }
</style>

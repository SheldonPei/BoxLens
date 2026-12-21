<!-- Lucian UX/UI Prompt #008 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#008 -->
<script setup>
import { onBeforeUnmount, ref } from 'vue'

const props = defineProps({
  text: { type: [String, Function], required: true },
  label: { type: String, required: true },
  disabled: Boolean,
})
const emit = defineEmits(['copied', 'error'])
const copied = ref(false)
const pending = ref(false)
let reset
let mounted = true

async function copy() {
  if (props.disabled || pending.value) return
  pending.value = true
  try {
    const value = typeof props.text === 'function' ? await props.text() : props.text
    if (!mounted) return
    await navigator.clipboard.writeText(value)
    if (!mounted) return
    clearTimeout(reset)
    copied.value = true
    reset = setTimeout(() => { copied.value = false }, 1800)
    emit('copied', value)
  } catch (error) {
    if (mounted) emit('error', error)
  } finally {
    pending.value = false
  }
}

onBeforeUnmount(() => {
  mounted = false
  clearTimeout(reset)
})
</script>

<template>
  <div class="ux u008" :class="{ 'is-copied': copied }">
    <div class="u008-box" :class="{ 'u008-icon-only': !$slots.default }">
      <div v-if="$slots.default" class="u008-code"><slot /></div>
      <button class="u008-btn" type="button" :aria-label="label" :title="label" :disabled="disabled && !pending"
        :aria-busy="pending" @click="copy">
        <svg class="u008-cp" viewBox="0 0 24 24" aria-hidden="true"><rect x="8.5" y="8.5" width="11" height="11" rx="2.5" /><path d="M15.5 8.5V6.5a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2" /></svg>
        <svg class="u008-ok" viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 12.5l4.2 4.2L18.5 8" /></svg>
      </button>
      <span class="u008-tip" role="status">{{ copied ? '已复制' : '' }}</span>
    </div>
  </div>
</template>

<style scoped>
.u008 { min-width: 0; }
.u008-box {
  position: relative;
  display: flex;
  align-items: center;
  min-height: 62px;
  padding: 0 8px 0 18px;
  border-radius: 18px;
  background: var(--ux-surface, var(--surface));
  box-shadow: 0 0 0 1px var(--ux-line-2, var(--line)), 0 18px 32px -24px var(--ux-shadow-strong, #0006);
  transition: box-shadow .45s var(--ux-ease, ease);
}
.u008-icon-only { min-height: 0; display: inline-flex; padding: 0; box-shadow: none; }
.u008-code { position: relative; flex: 1; min-width: 0; padding: 10px 6px 10px 0; overflow: hidden; overflow-wrap: anywhere; }
.u008-code::after {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(100deg, transparent 20%, color-mix(in srgb, var(--ux-mint, var(--accent)) 30%, transparent) 50%, transparent 80%);
  transform: translateX(-110%);
  pointer-events: none;
}
.is-copied .u008-code::after { animation: u008-sweep .7s var(--ux-ease, ease); }
@keyframes u008-sweep { to { transform: translateX(110%); } }
.u008-btn {
  position: relative;
  flex: none;
  width: 46px;
  height: 46px;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 13px;
  background: var(--ux-surface-2, var(--surface-raised));
  color: var(--ux-ink-2, var(--muted));
  transition: background-color .35s var(--ux-ease, ease), color .35s var(--ux-ease, ease), transform .45s var(--ux-spring, ease);
}
.u008-btn:not(:disabled):hover { color: var(--ux-ink, var(--text)); background: var(--ux-surface-3, var(--active)); }
.u008-btn:not(:disabled):active { transform: scale(.88); }
.u008-btn:focus-visible { outline-offset: 3px; }
.u008-btn svg {
  position: absolute;
  width: 21px;
  height: 21px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: opacity .25s var(--ux-ease, ease), transform .5s var(--ux-spring, ease);
}
.u008-ok { opacity: 0; transform: scale(.4) rotate(-30deg); }
.u008-ok path { stroke-width: 2.6; stroke-dasharray: 22; stroke-dashoffset: 22; transition: stroke-dashoffset .4s var(--ux-ease, ease) .1s; }
.is-copied .u008-btn.u008-btn { background: var(--ux-mint, var(--accent)); color: var(--ux-accent-ink, var(--accent-ink)); }
.is-copied .u008-cp { opacity: 0; transform: scale(.4) rotate(30deg); }
.is-copied .u008-ok { opacity: 1; transform: none; }
.is-copied .u008-ok path { stroke-dashoffset: 0; }
.is-copied .u008-box:not(.u008-icon-only) {
  box-shadow: 0 0 0 1.5px var(--ux-mint, var(--accent)), 0 0 0 6px color-mix(in srgb, var(--ux-mint, var(--accent)) 16%, transparent), 0 18px 32px -24px var(--ux-shadow-strong, #0006);
}
.u008-tip {
  position: absolute;
  z-index: 1;
  right: 0;
  top: -44px;
  padding: 7px 12px;
  border-radius: 10px;
  background: var(--ux-ink, var(--text));
  color: var(--ux-page, var(--canvas));
  font-size: 13px;
  font-weight: 650;
  white-space: nowrap;
  pointer-events: none;
  opacity: 0;
  transform: translateY(8px) scale(.8);
  transform-origin: 80% 100%;
  transition: opacity .25s var(--ux-ease, ease), transform .5s var(--ux-spring, ease);
}
.u008-tip::after { content: ""; position: absolute; right: 22px; bottom: -5px; width: 10px; height: 10px; background: inherit; border-radius: 2px; transform: rotate(45deg); }
.is-copied .u008-tip { opacity: 1; transform: none; }
@media (prefers-reduced-motion: reduce) { .u008 *, .u008 *::before, .u008 *::after { animation: none !important; transition: none !important; } }
</style>

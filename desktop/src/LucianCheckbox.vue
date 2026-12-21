<!-- Lucian UX/UI Prompt #433 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#433 -->
<script setup>
const checked = defineModel({ type: Boolean, required: true })
defineProps({ disabled: Boolean })
</script>

<template>
  <label class="ux u433 u433-row" :class="{ disabled }">
    <input v-model="checked" type="checkbox" class="u433-in" :disabled="disabled">
    <span class="u433-cb" aria-hidden="true">
      <svg viewBox="0 0 24 24"><path d="m5.5 12.5 4 4 9-9.5" /></svg>
    </span>
    <span><slot /></span>
  </label>
</template>

<style scoped>
.u433-row { display: flex; position: relative; align-items: center; gap: 8px; font-size: 12px; font-weight: 550; cursor: pointer; }
.u433-row.disabled { cursor: default; opacity: .6; }
.u433-in { position: absolute; width: 1px; height: 1px; margin: 0; opacity: 0; pointer-events: none; }
.u433-cb {
  display: grid;
  place-items: center;
  flex: none;
  width: 20px;
  height: 20px;
  border-radius: 6px;
  color: var(--ux-accent-ink);
  background: light-dark(var(--ux-surface), var(--ux-surface-2));
  box-shadow: inset 0 0 0 1.75px var(--ux-line-2);
  transition: background-color .2s var(--ux-ease), box-shadow .2s var(--ux-ease);
}
.u433-row:not(.disabled):hover .u433-cb { box-shadow: inset 0 0 0 1.75px color-mix(in srgb, var(--ux-ink) 40%, transparent); }
.u433-cb svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; }
.u433-cb path { stroke-dasharray: 22; stroke-dashoffset: 22; transition: stroke-dashoffset .12s var(--ux-ease); }
.u433-in:checked + .u433-cb {
  background: var(--ux-accent);
  box-shadow: inset 0 0 0 1.75px var(--ux-accent);
  animation: u433-bounce .5s cubic-bezier(.3, 1.6, .5, 1);
}
.u433-in:checked + .u433-cb path { stroke-dashoffset: 0; transition: stroke-dashoffset .32s var(--ux-ease) .08s; }
.u433-row:not(.disabled):active .u433-cb { transform: scale(.88); transition: transform .1s var(--ux-ease); }
.u433-in:focus-visible + .u433-cb { outline: 2px solid var(--ux-accent); outline-offset: 3px; }
@keyframes u433-bounce { 0% { transform: scale(.8); } 45% { transform: scale(1.14); } 100% { transform: none; } }
</style>

<!-- Lucian UX/UI Prompt #436 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#436 -->
<script setup>
import { nextTick, onBeforeUnmount, ref, useId } from 'vue'

const id = useId()
const dialog = ref(null)
const prompt = ref(null)
const state = ref('idle')
let resolvePrompt
let timer

function confirm(options) {
  if (resolvePrompt) return Promise.resolve(false)
  return new Promise(resolve => {
    resolvePrompt = resolve
    prompt.value = options
    nextTick(() => {
      if (resolvePrompt === resolve) dialog.value.showModal()
    })
  })
}

function finish(accepted) {
  clearTimeout(timer)
  const resolve = resolvePrompt
  resolvePrompt = undefined
  state.value = 'idle'
  if (dialog.value?.open) dialog.value.close()
  resolve?.(accepted)
}

function respond(accepted) {
  if (state.value !== 'idle') return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    finish(accepted)
    return
  }
  function exit() {
    state.value = 'exit'
    timer = setTimeout(() => finish(accepted), 320)
  }
  if (accepted) {
    state.value = 'confirmed'
    timer = setTimeout(exit, 1350)
  } else exit()
}

defineExpose({ confirm })
onBeforeUnmount(() => finish(false))
</script>

<template>
  <dialog ref="dialog" class="ux u436" :class="{ 'is-del': state === 'confirmed', 'is-gone': state === 'exit' }"
    role="alertdialog" :aria-labelledby="`${id}-title`" :aria-describedby="`${id}-description`"
    @cancel.prevent="respond(false)" @keydown.stop>
    <div class="u436-d">
      <div class="u436-ic" aria-hidden="true">
        <svg viewBox="0 0 32 32">
          <defs><clipPath :id="`${id}-clip`"><rect x="-10" y="-30" width="52" height="40.5" /></clipPath></defs>
          <g :clip-path="`url(#${id}-clip)`"><g class="doc"><path d="M12.5 -1.5h5l3 3v8h-8z" /><path d="M14.5 3.5h3.5M14.5 6h3.5" stroke-width="1.2" /></g></g>
          <g class="lid"><path d="M5.5 9.5h21" /><path d="M12.5 9V7a1.5 1.5 0 0 1 1.5-1.5h4A1.5 1.5 0 0 1 19.5 7v2" /></g>
          <g class="bd"><path d="M8 10.5l1.3 14.6a2.4 2.4 0 0 0 2.4 2.2h8.6a2.4 2.4 0 0 0 2.4-2.2L24 10.5" /><path d="M13.5 15v7.5M18.5 15v7.5" /></g>
        </svg>
      </div>
      <h3 :id="`${id}-title`">{{ prompt?.title }}</h3>
      <p :id="`${id}-description`">{{ prompt?.description }}</p>
      <div class="u436-bs">
        <button type="button" class="u436-no" autofocus :aria-disabled="state !== 'idle'" @click="respond(false)">取消</button>
        <button type="button" class="u436-ok" :aria-disabled="state !== 'idle'" @click="respond(true)">{{ prompt?.action ?? '确认' }}</button>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.u436 {
  width: 296px;
  max-width: calc(100% - 32px);
  margin: auto;
  padding: 0;
  border: 0;
  border-radius: 20px;
  color: var(--ux-ink);
  background: transparent;
  overflow: visible;
}
.u436::backdrop { background: #0007; }
.u436-d {
  padding: 22px 22px 20px;
  border-radius: 20px;
  background: light-dark(var(--ux-surface), var(--ux-surface-2));
  box-shadow: 0 0 0 1px var(--ux-line-2), 0 28px 56px -24px var(--ux-shadow-strong), 0 4px 12px -4px var(--ux-shadow);
  transition: transform .55s cubic-bezier(.3, 1.45, .5, 1), opacity .3s var(--ux-ease);
}
.u436.is-gone .u436-d {
  transform: translateY(10px) scale(.92);
  opacity: 0;
  transition: transform .32s cubic-bezier(.5, 0, .75, 0), opacity .26s var(--ux-ease);
}
@starting-style { .u436[open] .u436-d { transform: translateY(14px) scale(.9); opacity: 0; } }
.u436-ic {
  display: grid;
  place-items: center;
  width: 60px;
  height: 60px;
  margin-bottom: 16px;
  border-radius: 18px;
  background: color-mix(in srgb, var(--ux-danger) 12%, transparent);
  color: var(--ux-danger);
}
.u436-ic svg { width: 38px; height: 38px; overflow: visible; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.u436-ic .lid { transform-box: view-box; transform-origin: 6px 9.5px; }
.u436-ic .bd { transform-box: view-box; transform-origin: 16px 27px; }
.u436-ic .doc { opacity: 0; }
.u436-ic .doc path { fill: var(--ux-surface); stroke: currentColor; stroke-width: 1.5; }
.u436.is-del .lid { animation: u436-lid 1.25s cubic-bezier(.3, 1.3, .5, 1); }
.u436.is-del .doc { animation: u436-doc 1.25s cubic-bezier(.5, 0, .6, 1); }
.u436.is-del .bd { animation: u436-bd 1.25s ease-out; }
.u436.is-del .u436-ic { animation: u436-tile 1.25s ease-out; }
@keyframes u436-lid { 0% { transform: none; } 22%, 58% { transform: rotate(-38deg); } 74% { transform: rotate(7deg); } 86%, 100% { transform: none; } }
@keyframes u436-doc {
  0%, 14% { opacity: 0; transform: translateY(-14px) rotate(-8deg); }
  26% { opacity: 1; transform: translateY(-12px) rotate(-4deg); }
  52% { opacity: 1; transform: translateY(9px) rotate(0); }
  60%, 100% { opacity: 1; transform: translateY(14px); }
}
@keyframes u436-bd { 0%, 72% { transform: none; } 80% { transform: scale(1.07, .9); } 90% { transform: scale(.97, 1.04); } 100% { transform: none; } }
@keyframes u436-tile { 0%, 74% { transform: none; } 80% { transform: translateY(2px); } 90% { transform: translateY(-1px); } 100% { transform: none; } }
.u436-d h3 { margin: 0; font-size: 17px; font-weight: 700; letter-spacing: -.025em; }
.u436-d p { margin: 6px 0 20px; font-size: 13px; line-height: 1.55; color: var(--ux-ink-2); }
.u436-bs { display: flex; gap: 8px; }
.u436-bs button {
  flex: 1;
  height: 42px;
  border: 0;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 650;
  transition: transform .45s cubic-bezier(.34, 1.7, .5, 1), background-color .15s, opacity .2s;
}
.u436-bs button:active:not([aria-disabled='true']) { transform: scale(.94); transition: transform .1s var(--ux-ease); }
.u436-no { background: transparent; box-shadow: inset 0 0 0 1px var(--ux-line-2); color: var(--ux-ink); }
.u436-no:hover:not([aria-disabled='true']) { background: color-mix(in srgb, var(--ux-ink) 6%, transparent); }
.u436-ok { background: light-dark(#be213a, #b52534); color: #fff; box-shadow: inset 0 1px 0 #fff3; }
.u436-ok:hover:not([aria-disabled='true']) { background: light-dark(#aa1931, #a91a28); }
.u436-bs button[aria-disabled='true'] { cursor: default; }
.u436-no[aria-disabled='true'] { opacity: .45; }
.u436 button:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 2px; }
</style>

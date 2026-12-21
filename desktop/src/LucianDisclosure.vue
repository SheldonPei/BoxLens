<!-- Lucian UX/UI Prompt #044 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#044 -->
<script setup>
import { ref, useId } from 'vue'

defineProps({ title: { type: String, required: true } })
const open = ref(false)
const id = useId()
</script>

<template>
  <div class="ux u044 u044-it" :class="{ open }">
    <button :id="`${id}-trigger`" class="u044-q" type="button" :aria-controls="`${id}-panel`"
      :aria-expanded="open" @click="open = !open">
      <span class="u044-t">{{ title }}</span><span class="u044-pm" aria-hidden="true"></span>
    </button>
    <div :id="`${id}-panel`" class="u044-body" role="region" :aria-labelledby="`${id}-trigger`"
      :inert="!open">
      <div><div class="u044-a"><slot /></div></div>
    </div>
  </div>
</template>

<style scoped>
.u044-it {
  min-width: 0;
  position: relative;
  border-radius: 20px;
  background: var(--ux-surface);
  box-shadow: 0 0 0 1px var(--ux-line);
  transition: background-color .4s var(--ux-ease), box-shadow .5s var(--ux-ease), transform .5s var(--ux-spring);
}
.u044-it.open { box-shadow: 0 0 0 1px var(--ux-line-2), 0 22px 40px -22px var(--ux-shadow-strong); transform: translateY(-2px); }
.u044-q {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 58px;
  padding: 0 14px 0 16px;
  border: 0;
  border-radius: 20px;
  background: none;
  font-size: 14.5px;
  font-weight: 680;
  letter-spacing: -.02em;
  text-align: left;
}
.u044-q:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 2px; }
.u044-t { flex: 1; }
.u044-pm {
  position: relative;
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: 50%;
  background: var(--ux-surface-2);
  transition: background-color .35s var(--ux-ease), transform .45s var(--ux-spring);
}
.u044-q:hover .u044-pm { transform: scale(1.1); }
.u044-q:active .u044-pm { transform: scale(.9); }
.u044-pm::before, .u044-pm::after {
  content: "";
  position: absolute;
  left: 50%;
  top: 50%;
  width: 11px;
  height: 2px;
  margin: -1px 0 0 -5.5px;
  border-radius: 2px;
  background: var(--ux-ink);
  transition: transform .5s var(--ux-spring), background-color .3s;
}
.u044-pm::after { transform: rotate(90deg); }
.u044-it.open .u044-pm { background: var(--ux-ink); }
.u044-it.open .u044-pm::before, .u044-it.open .u044-pm::after { background: var(--ux-page); }
.u044-it.open .u044-pm::after { transform: rotate(180deg); }
.u044-body { display: grid; grid-template-rows: 0fr; transition: grid-template-rows .5s var(--ux-ease); }
.u044-it.open .u044-body { grid-template-rows: 1fr; }
.u044-body > div { overflow: hidden; min-width: 0; min-height: 0; }
.u044-a {
  padding: 2px 14px 16px;
  opacity: 0;
  transform: translateY(-8px);
  transition: opacity .25s var(--ux-ease), transform .45s var(--ux-spring);
}
.u044-it.open .u044-a { opacity: 1; transform: none; transition-delay: .12s; }
</style>

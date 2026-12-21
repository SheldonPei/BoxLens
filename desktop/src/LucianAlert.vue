<!-- Lucian UX/UI Prompt #072 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#072 -->
<script setup>
import { Activity, CircleAlert, X } from '@lucide/vue'

defineProps({
  title: { type: String, required: true },
  detail: String,
  error: Boolean,
  dismissible: Boolean,
})
const emit = defineEmits(['dismiss'])
</script>

<template>
  <div class="ux u072 u072-it" :class="{ 'is-error': error }">
    <div class="u072-wrap">
      <div class="u072-a" :role="error ? 'alert' : 'status'">
        <span class="u072-ic" aria-hidden="true"><CircleAlert v-if="error" :size="16" /><Activity v-else :size="16" /></span>
        <div class="u072-tx"><strong>{{ title }}</strong><p v-if="detail">{{ detail }}</p><slot /></div>
        <button v-if="dismissible" class="u072-x" type="button" aria-label="关闭提示" @click="emit('dismiss')">
          <X :size="15" aria-hidden="true" />
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.u072-it {
  --c: var(--ux-accent);
  display: grid;
  grid-template-rows: 1fr;
  margin-bottom: 14px;
  transition: grid-template-rows .45s var(--ux-ease) .12s, margin .45s var(--ux-ease) .12s;
}
.u072-it.is-error { --c: var(--ux-danger); }
.u072-wrap { min-height: 0; overflow: hidden; }
.u072-a {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 12px 14px 14px;
  border-radius: 18px;
  background: color-mix(in srgb, var(--c) 10%, var(--ux-surface));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 22%, transparent);
  transition: transform .4s var(--ux-ease), opacity .3s;
}
.u072-a::before { content: ""; position: absolute; left: 0; top: 14px; bottom: 14px; width: 3px; border-radius: 0 3px 3px 0; background: var(--c); }
.u072-collapse-leave-to { grid-template-rows: 0fr; margin-bottom: 0; }
.u072-collapse-leave-to .u072-a { transform: translateX(40px); opacity: 0; }
.u072-ic { width: 28px; height: 28px; flex: none; border-radius: 9px; display: grid; place-items: center; background: var(--c); color: var(--ux-accent-ink); }
.u072-tx { flex: 1; min-width: 0; padding-block: 4px; }
.u072-tx strong { display: block; font-size: 14px; font-weight: 780; letter-spacing: -.02em; }
.u072-tx p { margin: 3px 0 0; font-size: 12.5px; color: var(--ux-ink-2); white-space: pre-wrap; overflow-wrap: anywhere; }
.u072-x {
  width: 28px;
  height: 28px;
  flex: none;
  margin: -2px -2px 0 0;
  border: 0;
  padding: 0;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: none;
  color: var(--ux-ink-3);
  transition: background-color .2s, color .2s, transform .3s var(--ux-spring);
}
.u072-x:hover { background: color-mix(in srgb, var(--c) 14%, transparent); color: var(--ux-ink); }
.u072-x:active { transform: scale(.85); }
</style>

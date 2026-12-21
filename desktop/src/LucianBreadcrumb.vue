<!-- Lucian UX/UI Prompt #103 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#103 -->
<script setup>
defineProps({ parent: String, current: String })
const emit = defineEmits(['parent'])
</script>

<template>
  <nav class="ux u103" aria-label="当前工作区">
    <button type="button" :title="parent" @click="emit('parent')">{{ parent }}</button>
    <span class="u103-divider" aria-hidden="true">/</span>
    <span class="u103-current" aria-current="page" :title="current">{{ current }}</span>
  </nav>
</template>

<style scoped>
.u103 { display: flex; align-items: center; gap: 3px; min-width: 0; font-size: 13px; }
.u103 button {
  min-width: 0;
  max-width: 230px;
  min-height: 44px;
  padding: 8px 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--ux-ink-2);
}
.u103 button:hover { color: var(--ux-accent); }
.u103-divider { color: var(--ux-ink-3); }
.u103-current { min-width: 0; padding-inline: 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 700; color: var(--ux-accent); }
@media (max-width: 600px) { .u103 { font-size: 12px; } .u103 button { padding-inline: 3px; } }
</style>

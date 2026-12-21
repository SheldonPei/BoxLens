<script setup>
import { basename } from './bridge.js'

defineProps({
  label: { type: String, required: true },
  value: { type: String, default: '' },
  hint: { type: String, default: '未选择' },
  disabled: { type: Boolean, default: false },
  clearable: { type: Boolean, default: false },
})
defineEmits(['pick', 'clear'])
</script>

<template>
  <div class="model-path">
    <span>{{ label }}</span>
    <div class="model-path-input">
      <span class="mono" :title="value">{{ value ? basename(value) || value : hint }}</span>
      <button v-if="clearable && value" class="button" type="button" :disabled="disabled" :aria-label="`清除${label}`" @click="$emit('clear')">×</button>
      <button class="button" type="button" :disabled="disabled" :aria-label="`选择${label}`" @click="$emit('pick')">浏览</button>
    </div>
  </div>
</template>

<style scoped>
.model-path { display: grid; gap: 7px; font-size: 12px; }
.model-path-input { display: flex; min-width: 0; align-items: stretch; gap: 5px; }
.model-path-input > span { min-width: 0; flex: 1; align-content: center; padding: 0 9px; border: 1px solid var(--border, #2b3440); border-radius: 6px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.model-path-input .button { flex-shrink: 0; }
</style>

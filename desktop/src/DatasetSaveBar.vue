<!-- Lucian UX/UI Prompt #250 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#250 -->
<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  dirty: Boolean,
  saving: Boolean,
  saved: Number,
  warning: Number,
  disabled: Boolean,
})
const emit = defineEmits(['save', 'discard'])
const succeeded = ref(false)
const warned = ref(false)
const visible = computed(() => props.dirty || props.saving || succeeded.value)
const message = computed(() => {
  if (props.saving) return '正在保存标注…'
  if (succeeded.value) return '标注已保存'
  return warned.value ? '请先保存或放弃修改' : '有未保存的标注'
})

watch(() => props.saved, (version, _previous, cleanup) => {
  if (!version) return
  succeeded.value = true
  const timer = setTimeout(() => { succeeded.value = false }, 900)
  cleanup(() => clearTimeout(timer))
})
watch(() => props.warning, (version, _previous, cleanup) => {
  if (!version) return
  warned.value = true
  const timer = setTimeout(() => { warned.value = false }, 1600)
  cleanup(() => clearTimeout(timer))
})
watch(() => props.dirty, value => {
  if (value) succeeded.value = false
  else warned.value = false
})
</script>

<template>
  <div class="ux u250">
    <Transition name="u250-slide">
      <div v-if="visible" class="u250-br" :class="{ 'is-ok': succeeded, 'is-warn': warned && !saving }">
        <span role="status">{{ message }}</span>
        <template v-if="!succeeded">
          <button type="button" class="u250-cx" :disabled="disabled || saving" @click="emit('discard')">放弃</button>
          <button type="button" class="u250-sv" :class="{ 'is-busy': saving }" :disabled="disabled || saving"
            aria-label="保存标注" @click="emit('save')"><i aria-hidden="true"></i><b>保存</b></button>
        </template>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.u250 { position: relative; }
.u250-br {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  margin: 8px 8px 0;
  padding: 6px 6px 6px 14px;
  border-radius: 14px;
  background: var(--ux-ink);
  color: var(--ux-surface);
  font-size: 11.5px;
  font-weight: 800;
  transition: transform .45s cubic-bezier(.3, 1.3, .5, 1), background .3s;
}
.u250-slide-enter-from, .u250-slide-leave-to { transform: translateY(-15px); opacity: 0; }
.u250-slide-enter-active, .u250-slide-leave-active {
  transition: transform .45s cubic-bezier(.3, 1.3, .5, 1), opacity .3s;
}
.u250-br.is-warn { animation: u250-sh .45s; background: #be123c; color: #fff; }
@keyframes u250-sh { 20%, 60% { transform: translateX(-6px); } 40%, 80% { transform: translateX(6px); } }
.u250-br.is-ok { background: #05744f; color: #fff; }
.u250-br span { flex: 1; min-width: 0; }
.u250-br button { flex: none; height: 32px; padding: 0 12px; border: 0; border-radius: 9px; font: inherit; }
.u250-cx { background: color-mix(in srgb, currentColor 14%, transparent); color: inherit; }
.u250-sv { position: relative; min-width: 52px; background: var(--ux-surface); color: var(--ux-ink); }
.u250-sv i {
  display: none;
  width: 13px;
  height: 13px;
  margin: 0 auto;
  border-radius: 50%;
  border: 2px solid color-mix(in srgb, var(--ux-ink) 25%, transparent);
  border-top-color: var(--ux-ink);
  animation: u250-sp .7s linear infinite;
}
.u250-sv.is-busy i { display: block; }
.u250-sv.is-busy b { display: none; }
@keyframes u250-sp { to { transform: rotate(360deg); } }
.u250 button:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 2px; }
</style>

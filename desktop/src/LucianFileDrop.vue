<!-- Lucian UX/UI Prompt #432 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#432 -->
<script setup>
import { computed, ref, watch } from 'vue'
import { Check, Upload } from '@lucide/vue'

const props = defineProps({
  title: { type: String, required: true },
  description: String,
  disabled: Boolean,
  busy: Boolean,
  compact: Boolean,
  fullWidth: Boolean,
  progress: Number,
  selected: String,
})
const emit = defineEmits(['drop', 'pick'])
const depth = ref(0)
const files = ref('')
const dragging = computed(() => depth.value > 0 && !props.disabled && !props.busy)
const fraction = computed(() => Number.isFinite(props.progress)
  ? Math.min(1, Math.max(0, props.progress))
  : null)

watch(() => props.busy, (busy) => { if (!busy) files.value = '' })

function enter(event) {
  if (Array.from(event.dataTransfer?.types ?? []).includes('Files')) depth.value += 1
}

function leave() {
  depth.value = Math.max(0, depth.value - 1)
}

function dragOver(event) {
  if (event.dataTransfer) event.dataTransfer.dropEffect = dragging.value ? 'copy' : 'none'
}

function drop(event) {
  depth.value = 0
  if (props.disabled || props.busy) return
  const dropped = Array.from(event.dataTransfer?.files ?? [])
  if (!dropped.length) return
  files.value = dropped.length === 1 ? dropped[0].name : `${dropped.length} 个文件`
  emit('drop', dropped)
}
</script>

<template>
  <div class="ux u432" :class="{ 'is-drag': dragging, 'is-up': busy || selected, 'is-done': selected,
    'is-indeterminate': busy && fraction === null, 'is-compact': compact, 'is-full-width': fullWidth }"
    @dragenter.prevent.stop="enter" @dragover.prevent.stop="dragOver"
    @dragleave.stop="leave" @drop.prevent.stop="drop">
    <button class="u432-dz" type="button" :disabled="disabled || busy"
      :aria-label="selected ? `${title}，已选择 ${selected}` : title" @click="emit('pick')">
      <span class="u432-idle" :aria-hidden="busy || Boolean(selected)">
        <span class="u432-ar" aria-hidden="true"><Upload :size="24" /></span>
        <strong>{{ dragging ? '松开以导入' : title }}</strong>
        <small v-if="description">{{ description }}</small>
      </span>
      <span class="u432-up" :aria-hidden="!busy && !selected">
        <span class="u432-st" aria-hidden="true">
          <svg class="u432-ring" viewBox="0 0 100 100">
            <circle class="tk" cx="50" cy="50" r="46" />
            <circle class="pg" cx="50" cy="50" r="46" :style="{ strokeDashoffset: selected || fraction === null ? 0 : 289 * (1 - fraction) }" />
          </svg>
          <svg class="u432-doc" viewBox="0 0 50 62">
            <path class="pp" d="M6 1h26l15 15v39a6 6 0 0 1-6 6H6a6 6 0 0 1-6-6V7a6 6 0 0 1 6-6z" />
            <path class="fd" d="M32 1v10a5 5 0 0 0 5 5h10z" />
            <rect class="ln" x="9" y="22" width="24" height="3" rx="1.5" />
            <rect class="ln" x="9" y="29" width="30" height="3" rx="1.5" />
          </svg>
          <span class="u432-ok"><Check :size="15" :stroke-width="3" /></span>
        </span>
        <span class="u432-nm">{{ selected || files || title }} <small v-if="busy && fraction !== null">· {{ Math.round(fraction * 100) }}%</small></span>
      </span>
    </button>
    <span class="u432-live" role="status">{{ busy ? '正在导入…' : selected ? `已导入 ${selected}` : '' }}</span>
  </div>
</template>

<style scoped>
.u432 { position: relative; min-width: 0; width: 100%; display: grid; justify-items: start; }
.u432-dz {
  position: relative;
  display: grid;
  place-items: center;
  width: min(100%, 280px);
  min-height: 228px;
  padding: 14px;
  border: 0;
  border-radius: 22px;
  background: color-mix(in srgb, var(--ux-ink) 2.5%, transparent);
  transform: scale(var(--k, 1));
  transition: background-color .25s var(--ux-ease), transform .5s cubic-bezier(.3, 1.5, .5, 1);
}
.u432-dz::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: inherit;
  border: 1.5px dashed var(--ux-line-2);
  transition: border-color .25s var(--ux-ease);
}
.u432-dz:enabled:hover::before { border-color: color-mix(in srgb, var(--ux-ink) 30%, transparent); }
.u432.is-drag .u432-dz { --k: 1.03; background: var(--ux-accent-soft); }
.u432.is-drag .u432-dz::before { border: 1.5px solid var(--ux-accent); }
.u432.is-up .u432-dz { opacity: 1; }
.u432.is-compact .u432-dz { min-height: 150px; }
.u432.is-full-width .u432-dz { width: 100%; }
.u432-idle, .u432-up { grid-area: 1 / 1; min-width: 0; max-width: 100%; display: grid; justify-items: center; text-align: center; }
.u432-idle { transition: opacity .25s var(--ux-ease), transform .45s cubic-bezier(.3, 1.5, .5, 1); }
.u432.is-up .u432-idle { opacity: 0; transform: scale(.85); }
.u432-idle strong { font-size: 14.5px; font-weight: 650; letter-spacing: -.015em; }
.u432.is-drag .u432-idle strong { color: var(--ux-accent); }
.u432-idle small, .u432-nm small { margin-top: 5px; font-size: 12px; color: var(--ux-ink-3); }
.u432-ar {
  display: grid;
  place-items: center;
  width: 58px;
  height: 58px;
  margin-bottom: 14px;
  border-radius: 18px;
  background: light-dark(var(--ux-surface), var(--ux-surface-2));
  box-shadow: 0 0 0 1px var(--ux-line), 0 10px 22px -12px var(--ux-shadow-strong);
  color: var(--ux-ink-2);
  animation: u432-bob 2.6s ease-in-out infinite;
  transition: color .2s, transform .4s cubic-bezier(.3, 1.6, .5, 1);
}
.u432.is-drag .u432-ar { color: var(--ux-accent); animation: none; transform: translateY(-8px) scale(1.08); }
@keyframes u432-bob { 50% { transform: translateY(-5px); } }
.u432-up { opacity: 0; }
.u432.is-up .u432-up { opacity: 1; }
.u432-st { position: relative; width: 112px; height: 112px; display: grid; place-items: center; }
.u432.is-compact .u432-st { width: 84px; height: 84px; }
.u432-ring { position: absolute; inset: 0; width: 100%; height: 100%; transform: rotate(-90deg); }
.u432-ring circle { fill: none; stroke-width: 4; stroke-linecap: round; }
.u432-ring .tk { stroke: var(--ux-line); }
.u432-ring .pg { stroke: var(--ux-accent); stroke-dasharray: 289; transition: stroke .3s var(--ux-ease), stroke-dashoffset .5s var(--ux-ease); }
.u432.is-indeterminate .u432-ring .pg { stroke-dasharray: 88 289; }
.u432.is-indeterminate .u432-ring { animation: u432-spin 1.6s linear infinite; }
@keyframes u432-spin { to { transform: rotate(270deg); } }
.u432.is-done .u432-ring .pg { stroke: var(--ux-mint); }
.u432-doc { width: 50px; height: 62px; }
.u432.is-compact .u432-doc { width: 35px; height: 44px; }
.u432.is-up .u432-doc { animation: u432-drop .75s cubic-bezier(.3, 1.2, .5, 1) both; }
@keyframes u432-drop {
  0% { transform: translateY(-150px) rotate(-14deg); opacity: 0; }
  45% { transform: translateY(4px) rotate(2deg) scale(1.06, .9); opacity: 1; }
  65% { transform: translateY(-3px) scale(.98, 1.03); }
  100% { transform: none; }
}
.u432-doc .pp { fill: light-dark(var(--ux-surface), var(--ux-surface-3)); stroke: var(--ux-line-2); stroke-width: 1.4; }
.u432-doc .fd, .u432-doc .ln { fill: var(--ux-line-2); }
.u432-ok {
  position: absolute;
  right: 12%;
  bottom: 10%;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--ux-mint);
  color: var(--ux-surface);
  box-shadow: 0 0 0 3px var(--ux-surface);
  opacity: 0;
  transform: scale(.2);
}
.u432.is-done .u432-ok { opacity: 1; transform: none; transition: opacity .15s, transform .55s cubic-bezier(.3, 1.9, .5, 1); }
.u432-nm { margin-top: 12px; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 13px; font-weight: 600; }
.u432-live { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>

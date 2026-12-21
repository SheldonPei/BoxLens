<!-- Lucian UX/UI Prompt #025 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#025 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, useAttrs, useId } from 'vue'

defineOptions({ inheritAttrs: false })
const props = defineProps({ label: { type: String, required: true }, type: { type: String, default: 'text' }, error: String, valid: Boolean })
const model = defineModel({ default: '' })
const attrs = useAttrs()
const id = useId()
const fieldInput = ref(null)
const fieldLabel = ref(null)
const focused = ref(false)
const labelWidth = ref(0)
const raised = computed(() => focused.value || String(model.value ?? '').length > 0)
let observer
defineExpose({ focus: (options) => fieldInput.value?.focus(options) })

function inputAttrs() {
  const { class: rootClass, style: rootStyle, id: inputId, placeholder, 'aria-describedby': describedBy, ...input } = attrs
  return input
}

onMounted(() => {
  const measure = () => { labelWidth.value = fieldLabel.value.offsetWidth }
  measure()
  observer = new ResizeObserver(measure)
  observer.observe(fieldLabel.value)
})
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <div class="ux u025" :class="attrs.class" :style="attrs.style">
    <div class="u025-f" :class="{ 'is-up': raised, 'is-focus': focused, 'is-bad': error, 'is-ok': valid && !error }">
      <div class="u025-box" :style="{ '--gap': raised ? `${labelWidth * .8 + 2}px` : '0px' }">
        <input v-bind="inputAttrs()" :id="attrs.id ?? id" v-model="model" ref="fieldInput" class="u025-in" :type="type"
          :placeholder="raised ? attrs.placeholder : undefined" :aria-invalid="error ? 'true' : attrs['aria-invalid']"
          :aria-describedby="[attrs['aria-describedby'], error ? `${id}-message` : ''].filter(Boolean).join(' ') || undefined"
          @focus="focused = true" @blur="focused = false">
        <span class="u025-line" aria-hidden="true"><i class="u025-l"></i><i class="u025-g"></i><i class="u025-r"></i></span>
        <label ref="fieldLabel" class="u025-lab" :for="attrs.id ?? id">{{ label }}</label>
        <span v-if="valid" class="u025-ok" aria-hidden="true"><svg viewBox="0 0 14 14"><path d="M3 7.3l2.7 2.7L11 4.5" /></svg></span>
      </div>
      <div class="u025-help"><span :id="`${id}-message`" role="status">{{ error }}</span></div>
    </div>
  </div>
</template>

<style scoped>
.u025 { min-width: 0; }
.u025-f, .u025-box { position: relative; }
.u025-box { height: 62px; }
.u025-in {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  padding: 0 18px;
  border: 0;
  border-radius: 16px;
  background: var(--ux-surface, var(--surface));
  color: var(--ux-ink, var(--text));
  font-size: 16.5px;
  font-weight: 560;
  letter-spacing: -.01em;
}
.u025-line { position: absolute; inset: 0; display: flex; pointer-events: none; }
.u025-line i { border: 1.5px solid var(--ux-line-2, var(--line)); transition: border-color .3s var(--ux-ease, ease); }
.u025-line .u025-l { width: 14px; border-right: 0; border-radius: 16px 0 0 16px; }
.u025-line .u025-g { width: var(--gap); border-inline: 0; transition: width .35s var(--ux-ease, ease), border-color .3s var(--ux-ease, ease); }
.u025-line .u025-r { flex: 1; border-left: 0; border-radius: 0 16px 16px 0; }
.u025-f.is-up .u025-g { border-top-color: transparent !important; }
.u025-f.is-focus .u025-line i { border-color: var(--ux-accent, var(--accent)); border-width: 2px; }
.u025-f.is-ok .u025-line i { border-color: var(--ux-mint, var(--accent)); }
.u025-f.is-bad .u025-line i { border-color: var(--ux-danger, var(--danger)); }
.u025-f .u025-lab {
  position: absolute;
  top: 21px;
  left: 18px;
  display: block;
  max-width: calc(100% - 34px);
  margin-left: -4px;
  padding: 0 4px;
  overflow: hidden;
  color: var(--ux-ink-3, var(--muted));
  font-size: 16px;
  font-weight: 560;
  white-space: nowrap;
  text-overflow: ellipsis;
  transform-origin: 0 0;
  pointer-events: none;
  transition: transform .35s var(--ux-ease, ease), color .3s var(--ux-ease, ease);
}
.u025-f.is-up .u025-lab { transform: translateY(-30px) scale(.8); color: var(--ux-ink-2, var(--muted)); font-weight: 650; }
.u025-f.is-focus .u025-lab { color: var(--ux-accent, var(--accent)); }
.u025-f.is-bad .u025-lab { color: var(--ux-danger, var(--danger)); }
.u025-in:disabled { opacity: .6; }
.u025-in:focus-visible { outline: none; }
.u025-f.is-ok .u025-in { padding-right: 48px; }
.u025-ok {
  position: absolute;
  top: 50%;
  right: 16px;
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  margin-top: -13px;
  border-radius: 50%;
  background: var(--ux-mint, var(--accent));
  color: var(--ux-accent-ink, var(--accent-ink));
  pointer-events: none;
  animation: u025-check .45s var(--ux-spring, ease);
}
.u025-ok svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; }
.u025-ok path { stroke-dasharray: 16; animation: u025-draw .35s var(--ux-ease, ease) .15s backwards; }
@keyframes u025-check { from { transform: scale(0); } }
@keyframes u025-draw { from { stroke-dashoffset: 16; } }
.u025-f.is-bad .u025-box { animation: u025-shake .42s var(--ux-ease); }
@keyframes u025-shake {
  20% { transform: translateX(-7px); }
  40% { transform: translateX(6px); }
  60% { transform: translateX(-4px); }
  80% { transform: translateX(2px); }
}
.u025-help { display: grid; grid-template-rows: 0fr; transition: grid-template-rows .4s var(--ux-ease); }
.u025-help span {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-height: 0;
  padding-left: 4px;
  overflow: hidden;
  color: var(--ux-danger);
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.u025-f.is-bad .u025-help { grid-template-rows: 1fr; }
.u025-f.is-bad .u025-help span { padding-top: 8px; }
.u025-help span:not(:empty)::before {
  content: "!";
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  flex: none;
  border-radius: 50%;
  background: var(--ux-danger, var(--danger));
  color: var(--ux-accent-ink, var(--accent-ink));
  font-size: 11px;
  font-weight: 800;
}
@media (prefers-reduced-motion: reduce) { .u025 * { animation: none !important; transition: none !important; } }
</style>

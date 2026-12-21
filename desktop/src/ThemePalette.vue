<script setup>
import { computed, nextTick, ref, useId } from 'vue'
import { Check, ChevronDown } from '@lucide/vue'
import LucianColorPicker from './LucianColorPicker.vue'
import { defaultPaletteId, getPreset, normalizePalette, themePresets } from './themePalette.js'

const model = defineModel({ type: Object, required: true })
const radioName = useId()
const choices = ref(null)
const preset = computed(() => getPreset(model.value.preset))
const seed = computed(() => model.value.accent ?? preset.value.seed)
const isDefault = computed(() => model.value.preset === defaultPaletteId && !model.value.accent)

function selectPreset(id) {
  model.value = { preset: id, accent: null }
}

function setAccent(color) {
  model.value = { preset: preset.value.id, accent: color }
}

function clearAccent(event) {
  event.currentTarget.closest('details').querySelector('summary').focus()
  setAccent(null)
}

async function reset() {
  model.value = normalizePalette(null)
  await nextTick()
  choices.value?.querySelector('input:checked')?.focus({ preventScroll: true })
}
</script>

<template>
  <div class="theme-palette-control">
    <fieldset ref="choices" class="theme-palette">
      <legend>配色</legend>
      <div class="theme-presets">
        <label v-for="option in themePresets" :key="option.id" class="theme-preset" :style="{ '--preset-swatch': option.seed }">
          <input :name="radioName" type="radio" :value="option.id" :checked="option.id === preset.id"
            @change="selectPreset(option.id)">
          <span class="theme-preset-chip" aria-hidden="true"></span>
          <span>{{ option.label }}</span>
          <Check :size="14" :stroke-width="2.4" class="theme-preset-check" aria-hidden="true" />
        </label>
      </div>
    </fieldset>
    <details class="theme-custom">
      <summary>
        <span class="theme-custom-chip" :style="{ background: seed }" aria-hidden="true"></span>
        <span>自定义强调色</span>
        <code v-if="model.accent" class="mono">{{ model.accent }}</code>
        <ChevronDown :size="16" aria-hidden="true" />
      </summary>
      <div class="theme-custom-body">
        <LucianColorPicker :key="preset.id" :model-value="seed" @update:model-value="setAccent" />
        <p class="muted">显示亮度会随深浅主题调整，以保持文字清晰。</p>
        <button v-if="model.accent" class="text-button" type="button" @click="clearAccent">使用预设强调色</button>
      </div>
    </details>
    <button v-if="!isDefault" class="text-button theme-reset" type="button" @click="reset">恢复默认配色</button>
  </div>
</template>

<style scoped>
.theme-palette-control { display: grid; gap: 9px; min-width: 0; container-type: inline-size; }
.theme-palette { min-inline-size: 0; margin: 0; padding: 0; border: 0; }
.theme-palette legend { padding: 0; margin-bottom: 10px; font-size: 13px; }
.theme-presets { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }
@container (max-width: 330px) {
  .theme-presets { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.theme-preset {
  position: relative;
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  min-height: 38px;
  padding: 6px 7px;
  border: 1px solid var(--line);
  border-radius: 9px;
  font-size: 12px;
  background: var(--surface-raised);
  cursor: pointer;
}
.theme-preset:hover { border-color: var(--quiet); }
.theme-preset:has(input:checked) { border-color: var(--accent); background: var(--active); color: var(--active-text); }
.theme-preset:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }
.theme-preset input {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: 0;
  padding: 0;
  overflow: hidden;
  clip-path: inset(50%);
}
.theme-preset-chip {
  flex: none;
  width: 18px;
  height: 18px;
  border-radius: 5px;
  background: linear-gradient(135deg, var(--preset-swatch) 50%, color-mix(in srgb, var(--preset-swatch) 27%, var(--surface)) 50%);
  outline: 1px solid var(--line);
}
.theme-preset-check { margin-left: auto; flex: none; visibility: hidden; }
.theme-preset:has(input:checked) .theme-preset-check { visibility: visible; }
.theme-custom { min-width: 0; border: 1px solid var(--line); border-radius: 9px; }
.theme-custom > summary {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 38px;
  padding: 6px 8px;
  border-radius: 8px;
  font-size: 12px;
  cursor: pointer;
  list-style: none;
}
.theme-custom > summary::-webkit-details-marker { display: none; }
.theme-custom > summary:hover { background: var(--surface-raised); }
.theme-custom > summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.theme-custom-chip { width: 14px; height: 14px; border-radius: 50%; outline: 1px solid var(--line); flex: none; }
.theme-custom > summary code { font-size: 11px; color: var(--muted); }
.theme-custom > summary svg { margin-left: auto; color: var(--muted); flex: none; }
.theme-custom[open] > summary svg { transform: rotate(180deg); }
.theme-custom-body { display: grid; gap: 10px; min-width: 0; padding: 6px 8px 10px; }
.theme-custom-body p { font-size: 12px; }
.theme-custom-body button, .theme-reset { justify-self: start; }
</style>

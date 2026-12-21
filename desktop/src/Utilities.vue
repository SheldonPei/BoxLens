<script setup>
import { onMounted } from 'vue'
import UtilityModels from './UtilityModels.vue'
import UtilitySettings from './UtilitySettings.vue'
import UtilityVideo from './UtilityVideo.vue'
import { loadPreferences } from './utilityState.js'

defineProps({
  page: { type: String, required: true },
  project: Object,
  appearance: String,
  palette: Object,
})
const emit = defineEmits(['navigate', 'appearance', 'model', 'palette'])
onMounted(loadPreferences)
</script>

<template>
  <div class="utilities">
    <UtilityVideo v-if="page === 'video'" :project="project" />
    <UtilityModels v-else-if="page === 'models'" @navigate="emit('navigate', $event)" @model="emit('model', $event)" />
    <UtilitySettings v-else :page="page" :appearance="appearance" :palette="palette"
      @appearance="emit('appearance', $event)" @navigate="emit('navigate', $event)" @palette="emit('palette', $event)" />
  </div>
</template>

<style>
.utilities {
  --utility-line: var(--line, color-mix(in srgb, currentColor 13%, transparent));
  --utility-accent: var(--accent, #5dc8b7);
  --utility-row: color-mix(in srgb, currentColor 5%, transparent);
  --utility-focus: color-mix(in srgb, var(--utility-accent) 13%, transparent);
  --utility-error: var(--danger, #e57877);
  --utility-warn: var(--warning, #e3ae63);
  min-width: 0;
}
.utilities .utility-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(280px, 335px); align-items: start; gap: 16px; }
.utilities .utility-sidebar { min-width: 0; }
.utilities .utility-card { display: grid; align-content: start; gap: 16px; min-width: 0; padding: 18px; }
.utilities .utility-card-head, .utilities .utility-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.utilities .utility-card-head { justify-content: space-between; gap: 12px; }
.utilities .utility-heading { min-width: 0; }
.utilities .utility-heading h2 { margin: 0; font-size: 16px; line-height: 1.4; font-weight: 650; }
.utilities .utility-heading p { margin-top: 4px; }
.utilities p { margin: 0; font-size: 13px; line-height: 1.55; }
.utilities .utility-error { color: var(--utility-error); overflow-wrap: anywhere; white-space: pre-wrap; }
.utilities .utility-form { display: grid; gap: 12px; min-width: 0; }
.utilities .utility-form label { display: grid; gap: 6px; min-width: 0; font-size: 13px; }
.utilities .utility-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.utilities .utility-form .field { width: 100%; min-width: 0; }
.utilities .utility-path { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 7px; }
.utilities .utility-details { display: grid; gap: 10px; margin: 0; }
.utilities .utility-details > div { display: grid; grid-template-columns: 70px minmax(0, 1fr); gap: 8px; font-size: 13px; }
.utilities .utility-details dt { opacity: .66; }
.utilities .utility-details dd { margin: 0; }
.utilities .utility-wrap { overflow-wrap: anywhere; }
.utilities .utility-detail-empty { padding: 14px; background: var(--utility-row); border-radius: 8px; font-size: 13px; }
.utilities .utility-table-wrap { width: 100%; min-width: 0; overflow: auto; max-height: 350px; border: 1px solid var(--utility-line); border-radius: 9px; }
.utilities .utility-table { border-collapse: collapse; table-layout: fixed; width: 100%; font-size: 13px; text-align: left; }
.utilities .utility-table th, .utilities .utility-table td { white-space: nowrap; text-overflow: ellipsis; overflow: hidden; padding: 9px 10px; }
.utilities .utility-table th { font-weight: 600; background: var(--utility-row); }
.utilities .utility-table th:first-child { width: 44%; }
.utilities .utility-table th:nth-child(2) { width: 23%; }
.utilities .utility-table th:first-child, .utilities .utility-table td:first-child { padding-left: 13px; }
.utilities .utility-table td { border-top: 1px solid var(--utility-line); }
.utilities .utility-table tr:hover td { background: var(--utility-row); }
.utilities .utility-table tr[data-selected="true"] td { background: var(--utility-focus); }
.utilities .utility-row-button { font: inherit; color: inherit; background: transparent; border: 0; padding: 1px 0; cursor: pointer; text-align: left; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; max-width: 100%; }
.utilities .utility-row-button:focus-visible { outline: 1px solid var(--utility-accent); outline-offset: 2px; }
.utilities .utility-status { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; }
.utilities .utility-status::before { content: ''; display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: currentColor; opacity: .7; }
.utilities .utility-status:is([data-status="done"], [data-status="ok"], [data-status="running"]) { color: var(--utility-accent); }
.utilities .utility-status:is([data-status="failed"], [data-status="error"]) { color: var(--utility-error); }
.utilities .utility-status:is([data-status="missing"], [data-status="warning"]) { color: var(--utility-warn); }
@media (max-width: 880px) { .utilities .utility-layout { grid-template-columns: minmax(0, 1fr); } }
</style>

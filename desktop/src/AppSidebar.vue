<!-- Lucian UX/UI Prompt #417 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#417 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Activity, ChevronRight, FolderOpen, Settings } from '@lucide/vue'

const props = defineProps({
  groups: { type: Array, required: true },
  page: { type: String, required: true },
  project: Object,
  collapsed: Boolean,
  connection: String,
  version: String,
  updateVersion: String,
})
const emit = defineEmits(['navigate', 'open', 'toggle'])

const list = ref(null)
const highlightOffset = ref(null)
const toggleLabel = computed(() => props.collapsed ? '展开导航' : '收起导航')
const runtimeLabel = computed(() => ({
  ready: '本地运行', starting: '正在连接', error: '运行环境异常',
})[props.connection])
const updateLabel = computed(() => props.updateVersion ? `发现新版本 ${props.updateVersion}` : '')
const runtimeTitle = computed(() => [
  props.connection === 'ready' ? `BoxLens ${props.version} · Python 已连接` : `运行环境 · ${runtimeLabel.value}`,
  updateLabel.value,
].filter(Boolean).join(' · '))

function slideHighlight(reveal = false) {
  const active = list.value.querySelector('[aria-current="page"]')
  if (!active) return
  highlightOffset.value = active.offsetTop
  if (reveal) active.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}

function moveFocus(event) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key]
  if (!step || !event.target.matches('.u417-it')) return
  const items = [...list.value.querySelectorAll('.u417-it')]
  const next = items[items.indexOf(event.target) + step]
  if (!next) return
  event.preventDefault()
  next.focus()
}

let layoutObserver
let layoutFrame = 0
onMounted(() => {
  slideHighlight()
  layoutObserver = new ResizeObserver(() => {
    cancelAnimationFrame(layoutFrame)
    layoutFrame = requestAnimationFrame(() => slideHighlight())
  })
  layoutObserver.observe(list.value)
})
onBeforeUnmount(() => {
  layoutObserver?.disconnect()
  cancelAnimationFrame(layoutFrame)
})
watch(() => props.page, () => slideHighlight(true), { flush: 'post' })
</script>

<template>
  <aside id="workspace-navigation" class="ux u417 u417-sb" :class="{ 'is-rail': collapsed }" aria-label="主侧栏">
    <button class="u417-tg" type="button" :aria-expanded="!collapsed" :aria-label="toggleLabel"
      :title="`${toggleLabel} (Ctrl+B)`" aria-controls="workspace-navigation" aria-keyshortcuts="Control+B"
      @click="emit('toggle')">
      <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M7.5 2.5 4 6l3.5 3.5" /></svg>
    </button>
    <button class="u417-hd" type="button" :title="project?.name || '打开数据集'" aria-label="打开数据集"
      @click="emit('open')">
      <span class="u417-mk"><FolderOpen :size="17" aria-hidden="true" /></span>
      <span class="u417-lb u417-project">
        <strong>{{ project?.name || '本地工作区' }}</strong>
        <small>{{ project ? `${project.total} 张图片` : '未打开数据集' }}</small>
      </span>
      <ChevronRight :size="14" class="u417-arrow u417-lb" aria-hidden="true" />
    </button>
    <nav class="u417-nav" aria-label="主导航" @keydown="moveFocus">
      <div ref="list" class="u417-list">
        <div v-if="highlightOffset !== null" class="u417-pl" :style="{ '--py': `${highlightOffset}px` }" aria-hidden="true"></div>
        <section v-for="group in groups" :key="group.name" class="u417-group" :aria-label="group.name">
          <h2><span class="u417-lb">{{ group.name }}</span></h2>
          <button v-for="[key, label, icon] in group.pages" :key="key" type="button" class="u417-it" :data-page="key"
            :aria-current="page === key ? 'page' : undefined" :title="label" :aria-label="label" @click="emit('navigate', key)">
            <component :is="icon" :size="18" :stroke-width="1.6" aria-hidden="true" />
            <span class="u417-lb">{{ label }}</span>
          </button>
        </section>
        <div class="u417-foot">
          <button type="button" class="u417-it" data-page="settings" :aria-current="page === 'settings' ? 'page' : undefined"
            title="设置" aria-label="设置" @click="emit('navigate', 'settings')">
            <Settings :size="18" :stroke-width="1.6" aria-hidden="true" /><span class="u417-lb">设置</span>
          </button>
          <button type="button" class="u417-it" data-page="environment" :aria-current="page === 'environment' ? 'page' : undefined"
            :title="runtimeTitle" aria-label="运行环境" :aria-description="updateLabel || undefined" @click="emit('navigate', 'environment')">
            <Activity :size="18" :stroke-width="1.6" aria-hidden="true" />
            <span class="u417-lb u417-runtime"><span>{{ runtimeLabel }}</span><small class="mono">{{ version }}</small></span>
            <span v-if="updateVersion" class="u417-update-dot" aria-hidden="true"></span>
          </button>
        </div>
      </div>
    </nav>
  </aside>
</template>

<style scoped>
.u417 {
  --ux-surface: var(--rail);
  --ux-surface-2: var(--active);
  --ux-ink: var(--text);
  --ux-ink-2: var(--muted);
  --ux-ink-3: var(--muted);
  --ux-line: var(--line);
  --ux-line-2: color-mix(in srgb, var(--line), var(--quiet) 25%);
  --ux-accent: var(--accent);
  --ux-shadow: #080a0722;
  --ux-shadow-strong: #080a074d;
  --ux-ease: cubic-bezier(.2, .8, .2, 1);
  --ux-spring: cubic-bezier(.34, 1.45, .64, 1);
  color: var(--ux-ink);
  user-select: none;
}

.u417-sb {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  width: 224px;
  margin: 10px 12px 10px 10px;
  padding: 12px 10px;
  border-radius: 20px;
  background: var(--ux-surface);
  box-shadow: 0 0 0 1px var(--ux-line), 0 1px 2px var(--ux-shadow), 0 20px 40px -24px var(--ux-shadow-strong);
  transition: width .6s cubic-bezier(.3, 1.3, .45, 1);
}
.u417.is-rail { width: 64px; }

.u417-hd {
  display: flex;
  align-items: center;
  flex: none;
  gap: 10px;
  height: 36px;
  margin-bottom: 8px;
  padding: 0 7px;
  border: 0;
  border-radius: 11px;
  background: transparent;
  text-align: left;
  overflow: hidden;
}
.u417-hd:hover { background: var(--ux-surface-2); }
.u417-mk {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 9px;
  background: linear-gradient(135deg, var(--ux-accent), var(--active-text));
  color: var(--accent-ink);
  box-shadow: inset 0 0 0 1px #fff3;
}
.u417-project { flex: 1; display: grid; gap: 2px; min-width: 0; }
.u417-project strong { font-size: 13px; font-weight: 750; overflow: hidden; text-overflow: ellipsis; }
.u417-project small, .u417-arrow { color: var(--ux-ink-2); }
.u417-project small { font-size: 10px; }
.u417-arrow { flex: none; }
.u417-lb {
  white-space: nowrap;
  overflow: hidden;
  transition: opacity .3s var(--ux-ease) .12s, transform .45s var(--ux-ease) .1s;
}
.u417.is-rail .u417-lb {
  opacity: 0;
  transform: translateX(-8px);
  transition: opacity .15s, transform .25s;
}

.u417-nav { flex: 1; min-height: 0; overflow: hidden auto; scrollbar-width: thin; }
.u417-list { position: relative; display: flex; flex-direction: column; min-height: 100%; }
.u417-group + .u417-group { margin-top: 6px; }
.u417-group h2 {
  display: flex;
  align-items: center;
  height: 22px;
  padding-inline: 13px;
  color: var(--ux-ink-2);
  font-size: 10px;
  font-weight: 650;
}
.u417-foot { margin-top: auto; padding-top: 8px; }
.u417-pl {
  position: absolute;
  top: 0;
  inset-inline: 0;
  height: 40px;
  border-radius: 11px;
  background: var(--ux-surface-2);
  box-shadow: inset 0 0 0 1px var(--ux-line);
  pointer-events: none;
  transform: translateY(var(--py));
  transition: transform .55s cubic-bezier(.3, 1.45, .5, 1);
}
.u417-it {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  height: 40px;
  padding: 0 10px 0 13px;
  border: 0;
  border-radius: 11px;
  background: transparent;
  color: var(--ux-ink-3);
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  transition: color .2s;
}
.u417-it:hover, .u417-it[aria-current='page'] { color: var(--ux-ink); }
.u417-it :deep(svg) {
  flex: none;
  transition: transform .45s var(--ux-spring), color .2s;
}
.u417-it[aria-current='page'] :deep(svg) { color: var(--ux-accent); }
.u417-it:active :deep(svg) { transform: scale(.85); }
.u417-it .u417-lb { flex: 1; }
.u417-runtime { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; padding-right: 13px; }
.u417-runtime small { color: var(--ux-ink-2); font-size: 10px; }
.u417-update-dot {
  position: absolute;
  right: 10px;
  top: 17px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--ux-mint);
  box-shadow: 0 0 0 2px var(--ux-surface);
}
.u417.is-rail .u417-update-dot { right: auto; left: 26px; top: 8px; }
.u417-hd:focus-visible, .u417-it:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: -2px; }

.u417-tg {
  position: absolute;
  right: -12px;
  top: 20px;
  z-index: 2;
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: var(--ux-surface);
  box-shadow: 0 0 0 1px var(--ux-line-2), 0 2px 6px -2px var(--ux-shadow-strong);
  color: var(--ux-ink-2);
  transition: transform .5s cubic-bezier(.3, 1.6, .5, 1), color .2s;
}
.u417-tg:hover { color: var(--ux-ink); transform: scale(1.12); }
.u417-tg svg {
  width: 12px;
  height: 12px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform .55s cubic-bezier(.3, 1.6, .5, 1);
}
.u417.is-rail .u417-tg svg { transform: rotate(180deg); }
.u417-tg:focus-visible { outline: 2px solid var(--ux-accent); outline-offset: 2px; }

@media (prefers-reduced-motion: reduce) {
  .u417, .u417 *, .u417 *::before, .u417 *::after {
    animation: none !important;
    transition: none !important;
    scroll-behavior: auto !important;
  }
}
</style>

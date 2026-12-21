<script setup>
import { computed, nextTick, ref, toRefs, watch } from 'vue'
import { api } from './bridge.js'
import LucianCopy from './LucianCopy.vue'
import LucianEmpty from './LucianEmpty.vue'
import LucianField from './LucianField.vue'
import LucianProgress from './LucianProgress.vue'
import LucianSearchRecovery from './LucianSearchRecovery.vue'
import LucianSegmented from './LucianSegmented.vue'
import { catalogTask as task, modelCatalog, preferences, runTask, savePreferences } from './utilityState.js'

const emit = defineEmits(['navigate', 'model'])
const { models, selectedKey, search, format, fetched } = toRefs(modelCatalog)
const localPath = ref('')
const activeLocalCheck = ref(false)
const searchInput = ref(null)
const formatNames = { pt: 'PyTorch', onnx: 'ONNX' }
const formats = [{ value: 'all', label: '全部格式' }, ...Object.entries(formatNames).map(([value, label]) => ({ value, label }))]
const visible = computed(() => filterModels(search.value, format.value))
const suggestions = computed(() => [
  ...(search.value.trim() ? [{ key: 'search', label: search.value.trim(), count: filterModels('', format.value).length }] : []),
  ...(format.value !== 'all' ? [{ key: 'format', label: formatNames[format.value], count: filterModels(search.value, 'all').length }] : []),
])
const selected = computed(() => visible.value.find((model) => model.key === selectedKey.value))
const isCheckpoint = computed(() => selected.value?.name.toLowerCase().endsWith('.pt'))
const busy = computed(() => Boolean(task.controller))

watch(() => preferences.modelRepository, (repository) => {
  if (repository === modelCatalog.repository) return
  modelCatalog.repository = repository
  models.value = []
  selectedKey.value = ''
  fetched.value = false
  task.message = ''
  task.error = ''
}, { immediate: true })
watch(visible, (rows) => {
  if (!rows.some((model) => model.key === selectedKey.value)) selectedKey.value = rows[0]?.key || ''
})
watch(selected, (model) => {
  localPath.value = ''
  checkLocal(model)
}, { immediate: true })

function filterModels(query, extension) {
  const text = query.trim().toLowerCase()
  return models.value.filter((model) => (
    (extension === 'all' || model.name.toLowerCase().endsWith('.' + extension))
    && (!text || model.name.toLowerCase().includes(text) || model.tag.toLowerCase().includes(text))
  ))
}

async function clearFilter(key) {
  if (!key || key === 'search') search.value = ''
  if (!key || key === 'format') format.value = 'all'
  await nextTick()
  searchInput.value?.focus({ preventScroll: true })
}

function packageSize(bytes) {
  if (bytes >= 1024 ** 2) return (bytes / 1024 ** 2).toFixed(1) + ' MiB'
  if (bytes >= 1024) return (bytes / 1024).toFixed(1) + ' KiB'
  return bytes + ' B'
}

function formatDate(value) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? '—' : date.toLocaleDateString('zh-CN')
}

async function refresh() {
  if (busy.value || !preferences.modelRepository) return
  const repository = preferences.modelRepository
  const result = await runTask(task, 'models.list', { repository }, '正在读取 GitHub Releases…')
  if (!result || repository !== preferences.modelRepository) return
  fetched.value = true
  models.value = result.items
  task.message = `已读取 ${result.items.length} 个模型`
}

async function checkLocal(model) {
  activeLocalCheck.value = false
  if (!model) return ''
  const receipt = preferences.receipts[model.key]
  if (!receipt) return ''
  activeLocalCheck.value = true
  try {
    const { path } = await api.run('models.local', { model: { ...model }, receipt: { ...receipt } })
    if (selected.value?.key === model.key) {
      localPath.value = path || ''
      return localPath.value
    }
  } catch (error) {
    if (selected.value?.key === model.key) task.error = error.message
  } finally {
    if (selected.value?.key === model.key) activeLocalCheck.value = false
  }
  return ''
}

async function download() {
  const model = selected.value
  if (!model || busy.value) return
  try {
    const [directory] = await api.pick({
      kind: 'directory', title: '选择模型保存目录', defaultPath: preferences.modelDirectory,
    })
    if (!directory || busy.value) return
    savePreferences({ modelDirectory: directory })
    const receipt = await runTask(task, 'models.download', { model: { ...model }, directory }, '正在准备下载…')
    if (!receipt) return
    savePreferences({ receipts: { ...preferences.receipts, [model.key]: { path: receipt.path, mtime: receipt.mtime } } })
    if (selected.value?.key === model.key) localPath.value = receipt.path
    task.message = `${model.name} 已下载`
  } catch (error) {
    task.error = error.message
  }
}

async function useModel(page) {
  const path = await checkLocal(selected.value)
  if (path) emit('model', { path, page })
  else task.error = '模型文件已移动或发生变化，请重新下载。'
}

async function reveal() {
  const path = await checkLocal(selected.value)
  if (path) {
    try {
      await api.reveal(path)
    } catch (error) {
      task.error = error.message
    }
  } else {
    task.error = '模型文件已移动或发生变化，请重新下载。'
  }
}

async function copyPath() {
  const path = await checkLocal(selected.value)
  if (!path) throw new Error('模型文件已移动或发生变化，请重新下载。')
  return path
}
</script>

<template>
  <div class="tool-layout utility-layout">
    <section class="panel utility-card">
      <header class="utility-card-head">
        <div class="utility-heading">
          <h2>模型目录</h2>
          <p v-if="preferences.modelRepository" class="muted mono">{{ preferences.modelRepository }}</p>
        </div>
        <div class="utility-actions">
          <button v-if="preferences.modelRepository" class="button" @click="emit('navigate', 'settings')">仓库设置</button>
          <button v-if="busy" class="button" @click="task.controller.abort()">取消</button>
          <button v-else-if="models.length" class="button primary" @click="refresh">刷新目录</button>
        </div>
      </header>
      <div v-if="models.length" class="model-filters">
        <LucianField ref="searchInput" v-model="search" type="search" label="搜索模型" placeholder="搜索文件名或版本" />
        <LucianSegmented v-model="format" label="模型格式" :options="formats" />
      </div>
      <div v-if="visible.length" class="utility-table-wrap">
        <table class="utility-table">
          <thead><tr><th scope="col">文件名</th><th scope="col">版本</th><th scope="col">大小</th></tr></thead>
          <tbody>
            <tr v-for="model in visible" :key="model.key" :data-selected="model.key === selectedKey">
              <td><button class="utility-row-button" :title="model.name" :aria-pressed="model.key === selectedKey" @click="selectedKey = model.key">{{ model.name }}</button></td>
              <td class="mono">{{ model.tag }}</td>
              <td class="mono">{{ packageSize(model.size) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <LucianSearchRecovery v-else-if="models.length" title="没有匹配的模型" description="可清除搜索或更改模型格式。"
        :suggestions="suggestions" :can-reset="Boolean(search.trim()) || format !== 'all'" @remove="clearFilter" @reset="clearFilter()" />
      <LucianEmpty v-else-if="!busy && !preferences.modelRepository" title="尚未配置模型仓库"
        description="在设置中填写 GitHub 仓库，读取 Releases 中的模型附件。" action="打开仓库设置" @action="emit('navigate', 'settings')" />
      <LucianEmpty v-else-if="!busy" :title="fetched ? '仓库没有可用模型' : '尚未读取仓库'"
        :description="fetched ? '模型目录支持 .pt 和 .onnx 附件。' : '读取目录后，可按版本和文件格式浏览模型。'"
        :action="fetched ? '刷新目录' : '读取目录'" @action="refresh" />
      <LucianProgress v-if="busy" :value="task.total ? task.done : undefined" :max="task.total || 100" aria-label="模型操作进度" />
      <p v-if="task.error || task.message" role="status" :class="task.error ? 'utility-error' : 'muted'">{{ task.error || task.message }}</p>
    </section>
    <aside class="tool-sidebar utility-sidebar">
      <section class="panel utility-card">
        <div class="utility-heading"><h2>模型详情</h2></div>
        <div v-if="!selected" class="utility-detail-empty muted">选择模型以查看发布信息。</div>
        <template v-else>
          <strong class="model-name">{{ selected.name }}</strong>
          <dl class="utility-details">
            <div><dt>版本</dt><dd class="mono">{{ selected.tag }}</dd></div>
            <div><dt>大小</dt><dd class="mono">{{ packageSize(selected.size) }}</dd></div>
            <div><dt>更新日期</dt><dd class="mono">{{ formatDate(selected.updated) }}</dd></div>
            <div><dt>SHA-256</dt><dd class="mono utility-wrap">{{ selected.digest?.replace('sha256:', '') || '发布者未提供' }}</dd></div>
          </dl>
          <div v-if="localPath" class="model-local">
            <strong>已下载</strong>
            <LucianCopy :key="selected.key" :text="copyPath" label="复制路径" :disabled="activeLocalCheck"
              @copied="task.message = '已复制模型路径。'" @error="task.error = $event.message">
              <p class="muted utility-wrap" :title="localPath">{{ localPath }}</p>
            </LucianCopy>
            <div class="utility-actions">
              <button class="button" :disabled="activeLocalCheck" @click="reveal">定位文件</button>
            </div>
            <div class="utility-actions model-use">
              <button class="button primary" :disabled="activeLocalCheck" @click="useModel('recognition')">用于识别</button>
              <button class="button" :disabled="activeLocalCheck" @click="useModel('evaluation')">用于评估</button>
              <button class="button" :disabled="activeLocalCheck" @click="useModel('ai')">用于预标注</button>
              <button v-if="isCheckpoint" class="button" :disabled="activeLocalCheck" @click="useModel('training')">用于训练</button>
            </div>
          </div>
          <button v-else class="button primary" :disabled="busy || activeLocalCheck" @click="download">下载模型</button>
        </template>
      </section>
    </aside>
  </div>
</template>

<style scoped>
.model-filters { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; min-width: 0; }
.model-filters > .u025 { flex: 1 1 180px; }
.model-filters > .u416 { max-width: 100%; }
.model-name { overflow-wrap: anywhere; }
.model-local { border-top: 1px solid var(--utility-line); padding-top: 14px; display: grid; gap: 10px; }
.model-use { margin-top: 4px; }
</style>

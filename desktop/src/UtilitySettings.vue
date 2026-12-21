<script setup>
import { computed, ref, toRefs, watch } from 'vue'
import { api } from './bridge.js'
import LucianCheckbox from './LucianCheckbox.vue'
import LucianCopy from './LucianCopy.vue'
import LucianEmpty from './LucianEmpty.vue'
import LucianField from './LucianField.vue'
import LucianProgress from './LucianProgress.vue'
import LucianSegmented from './LucianSegmented.vue'
import ThemePalette from './ThemePalette.vue'
import {
  checkForUpdates, diagnostics, diagnosticsTask as environmentTask, preferences, runTask, savePreferences,
  updateRelease, updateTask,
} from './utilityState.js'

const props = defineProps({ page: String, appearance: String, palette: Object })
const emit = defineEmits(['appearance', 'navigate', 'palette'])
const repository = ref(preferences.modelRepository)
const repositoryError = ref('')
const repositoryMessage = ref('')
const saving = ref(false)
const { checks, chosen } = toRefs(diagnostics)
const detail = computed(() => checks.value.find((row) => row.name === chosen.value))
const attention = computed(() => checks.value.filter(({ status }) => ['warning', 'missing', 'error'].includes(status)).length)
const statuses = { ok: '可用', warning: '注意', missing: '未安装', error: '异常', info: '信息' }
const capabilities = ['CUDA', 'PyTorch', 'NVIDIA GPU', 'TorchVision', 'Ultralytics', 'ONNX Runtime', 'ONNX', 'OpenCV', 'FFmpeg', 'BoxLens', 'Python', '操作系统']
const appearances = [{ value: 'system', label: '跟随系统' }, { value: 'light', label: '浅色' }, { value: 'dark', label: '深色' }]
const detailText = computed(() => detail.value ? `${detail.value.name} · ${statuses[detail.value.status]}\n${detail.value.detail}` : '')

watch(() => preferences.modelRepository, (value) => { repository.value = value })

async function saveRepository() {
  saving.value = true
  repositoryError.value = ''
  repositoryMessage.value = ''
  try {
    const reply = await api.run('settings.repository', { repository: repository.value })
    savePreferences({ modelRepository: reply.repository })
    repository.value = reply.repository
    repositoryMessage.value = reply.repository ? '已保存模型仓库。' : '已清除模型仓库。'
  } catch (error) {
    repositoryError.value = error.message
  } finally {
    saving.value = false
  }
}

function updateChannel(includePrereleases) {
  savePreferences({ includePrereleases })
  void checkForUpdates()
}

async function openRelease() {
  try {
    await api.openExternal(updateRelease.value.url)
  } catch (error) {
    updateTask.error = error.message
  }
}

async function inspect() {
  if (environmentTask.controller) return
  const report = await runTask(environmentTask, 'environment.check', {}, '正在检查本机环境…')
  if (!report) return
  const components = new Map(report.rows.map((row) => [row.name, row]))
  checks.value = [...capabilities.filter((name) => components.has(name)).map((name) => components.get(name)),
    ...report.rows.filter((row) => !capabilities.includes(row.name))]
  if (!detail.value) chosen.value = checks.value[0]?.name || ''
  environmentTask.message = `已检查 ${checks.value.length} 项` + (attention.value ? ` · ${attention.value} 项需关注` : '')
}

</script>

<template>
  <div v-if="props.page === 'environment'" class="tool-layout utility-layout">
    <section class="panel utility-card">
      <header class="utility-card-head">
        <div class="utility-heading"><h2>运行库与设备</h2><p class="muted">核对 GPU、推理依赖和视频工具。</p></div>
        <button v-if="environmentTask.controller" class="button" @click="environmentTask.controller.abort()">取消</button>
        <button v-else-if="checks.length" class="button primary" @click="inspect">重新检测</button>
      </header>
      <div v-if="checks.length" class="utility-table-wrap">
        <table class="utility-table">
          <thead><tr><th scope="col">组件</th><th scope="col">状态</th><th scope="col">检测结果</th></tr></thead>
          <tbody>
            <tr v-for="check in checks" :key="check.name" :data-selected="chosen === check.name">
              <td><button class="utility-row-button" :aria-pressed="chosen === check.name" @click="chosen = check.name">{{ check.name }}</button></td>
              <td><span class="utility-status" :data-status="check.status">{{ statuses[check.status] }}</span></td>
              <td class="muted" :title="check.detail">{{ check.detail.split('\n')[0] }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <LucianEmpty v-else-if="!environmentTask.controller" title="等待检测"
        description="查看当前 Python、AI 运行库和 FFmpeg 的可用状态。" action="开始检测" @action="inspect" />
      <LucianProgress v-if="environmentTask.controller" :value="environmentTask.total ? environmentTask.done : undefined"
        :max="environmentTask.total || 100" aria-label="环境检测进度" />
      <p v-if="environmentTask.error || environmentTask.message" role="status" :class="environmentTask.error ? 'utility-error' : 'muted'">{{ environmentTask.error || environmentTask.message }}</p>
    </section>
    <aside class="tool-sidebar utility-sidebar">
      <section class="panel utility-card">
        <div class="utility-heading"><h2>检测详情</h2></div>
        <template v-if="detail">
          <strong>{{ detail.name }} <span class="utility-status" :data-status="detail.status">{{ statuses[detail.status] }}</span></strong>
          <LucianCopy :key="detail.name" class="utility-report-copy" :text="detailText" label="复制详情"
            @copied="environmentTask.message = '已复制检测详情。'" @error="environmentTask.error = $event.message">
            <pre class="utility-report mono">{{ detail.detail }}</pre>
          </LucianCopy>
        </template>
        <div v-else class="utility-detail-empty muted">检测后选择组件以查看版本与路径。</div>
      </section>
    </aside>
  </div>
  <div v-else class="utility-settings-grid">
    <section class="panel utility-card settings-workspace">
      <div class="utility-heading"><h2>工作区</h2></div>
      <div class="utility-form">
        <p>主题</p>
        <LucianSegmented :model-value="props.appearance || 'system'" label="主题" :options="appearances" @update:model-value="emit('appearance', $event)" />
      </div>
      <ThemePalette :model-value="props.palette" @update:model-value="emit('palette', $event)" />
      <div class="utility-actions"><button class="button" @click="emit('navigate', 'environment')">查看环境检测</button></div>
    </section>
    <section class="panel utility-card settings-repository">
      <div class="utility-heading"><h2>模型仓库</h2><p class="muted">从 GitHub Releases 读取 PyTorch 和 ONNX 模型。</p></div>
      <form class="utility-form" @submit.prevent="saveRepository">
        <LucianField v-model="repository" label="GitHub 仓库" placeholder="用户名/仓库名或仓库主页"
          :error="repositoryError" :valid="Boolean(repositoryMessage && repository)" :disabled="saving"
          @update:model-value="repositoryError = ''; repositoryMessage = ''" />
        <div class="utility-actions">
          <button type="submit" class="button primary" :disabled="saving">保存仓库</button>
          <button type="button" class="button" @click="emit('navigate', 'models')">打开模型目录</button>
        </div>
      </form>
      <p v-if="repositoryMessage" role="status" class="muted">{{ repositoryMessage }}</p>
    </section>
    <section class="panel utility-card settings-updates">
      <div class="utility-heading"><h2>版本更新</h2><p v-if="preferences.version" class="muted">BoxLens <span class="mono">{{ preferences.version }}</span></p></div>
      <form class="utility-form" @submit.prevent="checkForUpdates">
        <LucianCheckbox :model-value="preferences.includePrereleases === true" :disabled="Boolean(updateTask.controller)"
          @update:model-value="updateChannel">包含预发行版本</LucianCheckbox>
        <div class="utility-actions">
          <button v-if="updateTask.controller" type="button" class="button" @click="updateTask.controller.abort()">取消</button>
          <button v-else type="submit" class="button primary">检查更新</button>
          <button v-if="updateRelease" type="button" class="button" @click="openRelease">打开发行页</button>
        </div>
      </form>
      <LucianProgress v-if="updateTask.controller" :value="updateTask.total ? updateTask.done : undefined"
        :max="updateTask.total || 100" aria-label="检查更新进度" />
      <p v-if="updateTask.error || updateTask.message" role="status" :class="updateTask.error ? 'utility-error' : 'muted'">{{ updateTask.error || updateTask.message }}</p>
    </section>
  </div>
</template>

<style scoped>
.utility-settings-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-areas: "workspace updates" "repository updates"; align-items: start; gap: 16px; }
.settings-workspace { grid-area: workspace; }
.settings-repository { grid-area: repository; }
.settings-updates { grid-area: updates; }
.utility-report-copy :deep(.u008-box) { align-items: start; }
.utility-report-copy :deep(.u008-btn) { margin-top: 8px; }
.utility-report { margin: 0; font: inherit; white-space: pre-wrap; overflow-wrap: anywhere; }
@media (max-width: 880px) {
  .utility-settings-grid { grid-template-columns: minmax(0, 1fr); grid-template-areas: "workspace" "repository" "updates"; }
}
</style>

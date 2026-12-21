<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Activity, ArrowRight, AudioLines, Box, CircleGauge, ClipboardCheck,
  FolderOpen, GitBranch, House, Layers3, LayoutGrid, PanelLeftClose,
  PanelLeftOpen, Scaling, ScanLine, Search, Settings, SlidersHorizontal, SquarePen, Video, X,
} from '@lucide/vue'
import AppSidebar from './AppSidebar.vue'
import DatasetTools from './DatasetTools.vue'
import LucianAlert from './LucianAlert.vue'
import LucianBreadcrumb from './LucianBreadcrumb.vue'
import LucianCommandPalette from './LucianCommandPalette.vue'
import LucianEmpty from './LucianEmpty.vue'
import LucianFileDrop from './LucianFileDrop.vue'
import LucianProgress from './LucianProgress.vue'
import ModelTools from './ModelTools.vue'
import Overview from './Overview.vue'
import Utilities from './Utilities.vue'
import { activity, api, basename } from './bridge.js'
import { models } from './modelState.js'
import { applyPalette, loadPalette, savePalette, titleBarColor } from './themePalette.js'
import { checkForUpdates, loadPreferences, updateRelease } from './utilityState.js'

const groups = [
  { name: '工作区', pages: [['overview', '项目概览', House], ['annotation', '手工标注', SquarePen], ['video', '视频截帧', Video]] },
  { name: '数据集', pages: [['quality', '数据质检', ClipboardCheck], ['batch', '批量操作', Layers3], ['split', '数据集划分', GitBranch]] },
  { name: '模型', pages: [['ai', 'AI 标注', Scaling], ['recognition', '模型识别', ScanLine], ['training', '模型训练', AudioLines], ['evaluation', '测试集评估', CircleGauge], ['models', '模型库', Box]] },
]
const pages = groups.flatMap((group) => group.pages).concat([
  ['environment', '运行环境', Activity], ['settings', '设置', Settings],
])
const descriptions = {
  video: '从本地视频按时间或帧间隔提取图片。',
  annotation: '检查图片、编辑检测框与 YOLO 标签。',
  quality: '查找异常标签、缺失标注与相似图片。',
  batch: '预览批量修改后，导出副本或应用到当前数据集。',
  split: '生成、检查并导出训练集、验证集与测试集。',
  ai: '运行模型，复核候选框后再写入标签。',
  recognition: '对本地图片、视频或实时来源运行 YOLO 推理。',
  training: '配置训练参数并跟踪运行进度。',
  evaluation: '核对检出、误检与漏检，或比较两个模型。',
  models: '浏览发布的模型权重并管理本地下载。',
  environment: '检查 Python、FFmpeg 与模型运行依赖。',
}
const datasetPages = ['annotation', 'quality', 'batch', 'split']
const modelPages = ['ai', 'recognition', 'training', 'evaluation']
const utilityPages = ['video', 'models', 'settings', 'environment']
const page = ref('overview')
const title = computed(() => pages.find(([key]) => key === page.value)?.[1])
const project = ref(null)
const datasetTools = ref(null)
const busy = ref(false)
const connection = ref('starting')
const version = ref('')
const updateVersion = computed(() => updateRelease.value?.newer === true ? updateRelease.value.tag : '')
const openingNote = ref('')
const openingProgress = ref(null)
const error = ref('')
const activeTasks = computed(() => activity.filter((task) => task.status === 'running').length)
const taskStatus = { running: '运行中', done: '已完成', cancelled: '已取消', error: '失败' }
const activitiesOpen = ref(false)
const collapsed = ref(localStorage.getItem('boxlens.compact-navigation') === 'true')
const capabilities = window.matchMedia('(prefers-color-scheme: dark)')
const systemDark = ref(capabilities.matches)
const storedAppearance = localStorage.getItem('boxlens.appearance')
const appearance = ref(['system', 'dark', 'light'].includes(storedAppearance) ? storedAppearance : 'system')
const dark = computed(() => appearance.value === 'system' ? systemDark.value : appearance.value === 'dark')
const palette = ref(loadPalette())
const windowColor = computed(() => titleBarColor(palette.value, dark.value))
const recent = ref(loadRecent())
const openDialog = ref(null)
const dialogMode = ref('options')
const createImages = ref([])
const createImageError = ref('')
const createDirectory = ref('')
const classText = ref('')
const customPaths = ref({ images: '', labels: '', classesFile: '' })
const commandPalette = ref(null)
const yamlFilter = [{ name: 'YOLO 数据集', extensions: ['yaml', 'yml'] }]
const imageExtensions = ['jpg', 'jpeg', 'png', 'bmp']
const commandItems = [
  ['open', '打开数据集文件夹', FolderOpen, chooseDirectory],
  ['yaml', '打开数据集 YAML', FolderOpen, chooseYaml],
  ['create', '新建数据集', LayoutGrid, () => showOpenDialog('create')],
  ['custom', '自定义数据路径', SlidersHorizontal, () => showOpenDialog('custom')],
  ...pages.map(([key, label, icon]) => [key, label, icon, () => navigate(key)]),
]

watch(collapsed, (value) => localStorage.setItem('boxlens.compact-navigation', value))
watch(appearance, (value) => localStorage.setItem('boxlens.appearance', value))
watch([palette, dark], ([colors, isDark]) => {
  const root = document.documentElement
  root.dataset.theme = isDark ? 'dark' : 'light'
  applyPalette(root, colors, isDark)
}, { immediate: true })
watch([dark, windowColor], ([isDark, color]) => {
  api.theme(isDark, color)?.catch(() => {})
}, { immediate: true })
watch(palette, savePalette)

function loadRecent() {
  try {
    const value = JSON.parse(localStorage.getItem('boxlens.recent') ?? '[]')
    return Array.isArray(value) ? value.filter((item) => item?.path && item?.name) : []
  } catch {
    return []
  }
}

function remember(dataset, args) {
  const path = args.path || args.images || dataset.source
  recent.value = [{ path, name: dataset.name, args }, ...recent.value.filter((item) => item.path !== path)].slice(0, 5)
  localStorage.setItem('boxlens.recent', JSON.stringify(recent.value))
}

function replaceProject(value) {
  project.value = value
}

function canLeave() {
  return datasetTools.value?.canLeave() ?? true
}

function navigate(target) {
  if (target !== page.value && page.value === 'annotation' && !canLeave()) return false
  page.value = target
  activitiesOpen.value = false
  return true
}

function toggleSidebar() {
  collapsed.value = !collapsed.value
}

async function openDataset(args, action = 'dataset.open') {
  if (busy.value || !canLeave()) return false
  busy.value = true
  openingNote.value = action === 'dataset.open' ? '正在读取数据集…' : '正在创建数据集…'
  error.value = ''
  try {
    const result = await api.run(action, args, {
      progress: (event) => {
        if (event.message) openingNote.value = event.message
        if (Number.isFinite(event.done) && event.total > 0) openingProgress.value = event.done / event.total
      },
    })
    replaceProject(result)
    remember(result, action === 'dataset.create' ? { path: result.source } : args)
    page.value = 'overview'
    return true
  } catch (failure) {
    error.value = failure.message
    return false
  } finally {
    busy.value = false
    openingNote.value = ''
    openingProgress.value = null
  }
}

async function closeDataset() {
  if (busy.value || !canLeave()) return
  busy.value = true
  try {
    await api.run('dataset.close')
    replaceProject(null)
    page.value = 'overview'
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}

async function choose(options) {
  try {
    return await api.pick(options)
  } catch (failure) {
    error.value = failure.message
    return []
  }
}

async function chooseDirectory() {
  openDialog.value?.close()
  const [path] = await choose({ kind: 'directory', title: '打开 YOLO 数据集文件夹' })
  if (path) await openDataset({ path })
}

async function chooseYaml() {
  openDialog.value?.close()
  const [path] = await choose({ kind: 'file', title: '打开 YOLO 数据集 YAML', filters: yamlFilter })
  if (path) await openDataset({ path })
}

async function pathAction(path, reveal) {
  if (reveal) {
    try { await api.reveal(path) } catch (failure) { error.value = failure.message }
    return
  }
  await openDataset(recent.value.find((item) => item.path === path)?.args || { path })
}

async function openDemo() {
  try {
    const path = await api.demo()
    await openDataset({ path })
  } catch (failure) {
    error.value = failure.message
  }
}

async function drop(files) {
  try {
    const [path] = await api.dropPaths(files)
    if (path) await openDataset({ path })
  } catch (failure) {
    error.value = failure.message
  }
}

async function openSample(id) {
  if (!navigate('annotation')) return
  await nextTick()
  await datasetTools.value?.openSample(id)
}

function transferModel({ path, page: target }) {
  if (models[target] && navigate(target)) models[target].model = path
}

function showOpenDialog(mode = 'options') {
  dialogMode.value = mode
  if (!openDialog.value.open) openDialog.value.showModal()
}

async function chooseCreateImages() {
  const images = await choose({ kind: 'file', multiple: true, title: '选择图片', filters: [{ name: '图片', extensions: imageExtensions }] })
  if (images.length) {
    createImageError.value = ''
    createImages.value = images
  }
}

async function dropCreateImages(files) {
  try {
    const paths = await api.dropPaths(files)
    const images = paths.filter((path) => imageExtensions.includes(path.split('.').at(-1)?.toLowerCase()))
    if (images.length) createImages.value = images
    createImageError.value = images.length && images.length === paths.length
      ? ''
      : '请选择 JPG、JPEG、PNG 或 BMP 图片。'
  } catch (failure) {
    createImageError.value = failure.message
  }
}

async function chooseCreateDirectory() {
  const [folder] = await choose({ kind: 'directory', title: '选择空的目标文件夹' })
  if (folder) createDirectory.value = folder
}

async function createDataset() {
  const classes = classText.value.split(/\r?\n/).map((name) => name.trim()).filter(Boolean)
  if (!classes.length) return
  const args = { images: [...createImages.value], destination: createDirectory.value, classes }
  openDialog.value.close()
  if (await openDataset(args, 'dataset.create')) {
    createImages.value = []
    createImageError.value = ''
    classText.value = ''
    createDirectory.value = ''
  }
}

async function chooseCustom(key) {
  const file = key === 'classesFile'
  const [path] = await choose(file
    ? { kind: 'file', title: '选择类别表', filters: [{ name: '类别表', extensions: ['txt', 'yaml', 'yml'] }] }
    : { kind: 'directory', title: key === 'images' ? '选择图片目录' : '选择标签目录' })
  if (path) customPaths.value[key] = path
}

async function openCustom() {
  openDialog.value.close()
  await openDataset({ ...customPaths.value, path: customPaths.value.images })
}

function showCommands() {
  commandPalette.value.toggle()
}

function shortcuts(event) {
  if ((!event.ctrlKey && !event.metaKey) || event.altKey) return
  const action = { k: showCommands, o: () => showOpenDialog(), b: toggleSidebar }[event.key.toLowerCase()]
  if (action) {
    event.preventDefault()
    action()
  }
}

function systemTheme(event) { systemDark.value = event.matches }
function protectEdits(event) {
  if (datasetTools.value?.hasUnsaved()) {
    event.preventDefault()
    event.returnValue = ''
  }
}
let unsubscribe
onMounted(async () => {
  capabilities.addEventListener('change', systemTheme)
  window.addEventListener('keydown', shortcuts)
  window.addEventListener('beforeunload', protectEdits)
  unsubscribe = api.onOpen((path) => openDataset({ path }))
  const start = api.initialPath()
  try {
    const response = await api.run('system.ping')
    connection.value = 'ready'
    version.value = response.version
    void loadPreferences().then(checkForUpdates)
    const path = await start
    if (path) await openDataset({ path })
  } catch (failure) {
    connection.value = 'error'
    error.value = failure.message
  }
})
onBeforeUnmount(() => {
  capabilities.removeEventListener('change', systemTheme)
  window.removeEventListener('keydown', shortcuts)
  window.removeEventListener('beforeunload', protectEdits)
  unsubscribe?.()
})
</script>

<template>
  <div class="shell">
    <header class="window-bar">
      <div class="window-brand"><span class="brand-mark"><ScanLine :size="18" :stroke-width="2.45" /></span><strong>BoxLens</strong></div>
      <div class="window-name">框镜</div>
    </header>
    <AppSidebar :groups="groups" :page="page" :project="project" :collapsed="collapsed"
      :connection="connection" :version="version" :update-version="updateVersion" @open="showOpenDialog()"
      @navigate="navigate" @toggle="toggleSidebar" />
    <section class="workspace">
      <div class="toolbar">
        <div class="breadcrumbs">
          <button class="icon-button" :title="collapsed ? '展开导航 (Ctrl+B)' : '收起导航 (Ctrl+B)'"
            :aria-label="collapsed ? '展开导航' : '收起导航'" :aria-expanded="!collapsed"
            aria-controls="workspace-navigation" @click="toggleSidebar">
            <PanelLeftOpen v-if="collapsed" :size="18" /><PanelLeftClose v-else :size="18" />
          </button>
          <span class="bar-divider"></span>
          <LucianBreadcrumb :parent="project?.name || '工作区'" :current="title" @parent="navigate('overview')" />
        </div>
        <div class="toolbar-actions">
          <button class="button search-button" aria-label="搜索命令" @click="showCommands"><Search :size="15" /><span>搜索命令</span><kbd>Ctrl K</kbd></button>
          <button class="icon-button task-button" :class="{ 'task-open': activitiesOpen }" title="任务中心" aria-label="任务中心" :aria-expanded="activitiesOpen" @click="activitiesOpen = !activitiesOpen">
            <Activity :size="18" /><span v-if="activeTasks" class="task-count">{{ activeTasks }}</span>
          </button>
        </div>
      </div>
      <div v-if="activitiesOpen" class="panel activity-panel">
        <div class="section-heading"><h2>任务中心</h2><button class="icon-button" title="关闭任务中心" aria-label="关闭任务中心" @click="activitiesOpen = false"><X :size="16" /></button></div>
        <LucianEmpty v-if="!activity.length" title="本次运行暂无任务" compact />
        <div v-for="task in activity" :key="task.id" class="activity-row">
          <div><strong>{{ task.title }}</strong><span class="activity-status" :data-status="task.status">{{ taskStatus[task.status] }}</span></div>
          <p v-if="task.detail" class="muted">{{ task.detail }}</p>
          <LucianProgress v-if="task.status === 'running'" :value="task.total ? task.done : undefined"
            :max="task.total || 100" :aria-label="`${task.title}进度`" />
          <button v-if="task.status === 'running'" class="text-button" @click="api.cancel(task.id)">取消任务</button>
        </div>
      </div>
      <main class="workspace-scroll" @dragover.prevent @drop.prevent>
        <div class="workspace-content" :data-page="page">
          <Transition name="u072-collapse">
            <LucianAlert v-if="error || busy" :title="error ? '操作失败' : openingNote || '正在更新数据集…'"
              :detail="error" :error="Boolean(error)" :dismissible="Boolean(error)" @dismiss="error = ''">
              <LucianProgress v-if="busy && !error" class="workspace-progress" :value="openingProgress" :max="1" aria-label="数据集操作进度" />
            </LucianAlert>
          </Transition>
          <Overview v-if="page === 'overview'" :project="project" :recent="recent" :busy="busy" :progress="openingProgress"
            @open="chooseDirectory" @yaml="chooseYaml" @create="showOpenDialog('create')" @demo="openDemo"
            @navigate="navigate" @path="pathAction" @sample="openSample" @drop="drop" />
          <div v-else class="page-heading">
            <div><h1>{{ title }}</h1><p v-if="descriptions[page]">{{ descriptions[page] }}</p></div>
            <button v-if="datasetPages.includes(page) && !project" class="button primary" @click="showOpenDialog()"><FolderOpen :size="16" /> 打开数据集</button>
          </div>
          <DatasetTools v-show="datasetPages.includes(page)" ref="datasetTools" :page="page" :project="project" @project="replaceProject" @navigate="navigate" />
          <ModelTools v-show="modelPages.includes(page)" :page="page" :project="project" @project="replaceProject" @navigate="navigate" />
          <Utilities v-if="utilityPages.includes(page)" :page="page" :project="project" :appearance="appearance" :palette="palette"
            @navigate="navigate" @appearance="appearance = $event" @model="transferModel" @palette="palette = $event" />
        </div>
      </main>
    </section>
    <dialog ref="openDialog" class="app-dialog">
      <div class="section-heading">
        <h2>{{ { options: '打开数据集', create: '新建数据集', custom: '自定义数据路径' }[dialogMode] }}</h2>
        <button class="icon-button" aria-label="关闭" @click="openDialog.close()"><X :size="17" /></button>
      </div>
      <div v-if="dialogMode === 'options'" class="dialog-options">
        <button class="overview-link" @click="chooseDirectory"><span class="icon-tile"><FolderOpen :size="18" /></span><strong>打开文件夹</strong><ArrowRight :size="16" class="row-arrow" /></button>
        <button class="overview-link" @click="chooseYaml"><span class="icon-tile"><GitBranch :size="18" /></span><strong>打开 YAML</strong><ArrowRight :size="16" class="row-arrow" /></button>
        <button class="overview-link" @click="dialogMode = 'create'"><span class="icon-tile"><LayoutGrid :size="18" /></span><strong>新建数据集</strong><ArrowRight :size="16" class="row-arrow" /></button>
        <button class="overview-link" @click="dialogMode = 'custom'"><span class="icon-tile"><SlidersHorizontal :size="18" /></span><strong>自定义数据路径</strong><ArrowRight :size="16" class="row-arrow" /></button>
        <button v-if="project" class="text-button danger-text" @click="openDialog.close(); closeDataset()">关闭当前数据集</button>
      </div>
      <form v-else-if="dialogMode === 'create'" class="dialog-form" @submit.prevent="createDataset">
        <div class="dialog-image-choice">
          <LucianFileDrop compact title="选择源图片" description="也可将图片拖到这里"
            :selected="createImages.length ? `${createImages.length} 张 · ${basename(createImages[0])}` : undefined"
            @pick="chooseCreateImages" @drop="dropCreateImages" />
          <p v-if="createImageError" class="danger-text" role="alert">{{ createImageError }}</p>
        </div>
        <label>目标文件夹<span class="file-choice"><span class="field" :title="createDirectory">{{ createDirectory || '选择空文件夹' }}</span><button type="button" class="button" @click="chooseCreateDirectory">浏览</button></span></label>
        <label>类别<textarea v-model="classText" class="field" rows="4" placeholder="每行一个类别" required></textarea></label>
        <button type="submit" class="button primary" :disabled="!createImages.length || !createDirectory || !classText.trim()">创建并打开</button>
      </form>
      <form v-else class="dialog-form" @submit.prevent="openCustom">
        <label v-for="(label, key) in { images: '图片目录', labels: '标签目录', classesFile: '类别表' }" :key="key">
          {{ label }}<span class="file-choice"><span class="field" :title="customPaths[key]">{{ customPaths[key] || '请选择' }}</span><button type="button" class="button" @click="chooseCustom(key)">浏览</button></span>
        </label>
        <button class="button primary" :disabled="!Object.values(customPaths).every(Boolean)">打开数据集</button>
      </form>
    </dialog>
    <LucianCommandPalette ref="commandPalette" :items="commandItems" @execute="(item) => item[3]()" />
  </div>
</template>

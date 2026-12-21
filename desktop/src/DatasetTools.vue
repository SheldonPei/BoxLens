<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, basename, mediaUrl } from './bridge.js'
import DatasetSaveBar from './DatasetSaveBar.vue'
import DatasetSplitMeter from './DatasetSplitMeter.vue'
import LucianCheckbox from './LucianCheckbox.vue'
import LucianConfirm from './LucianConfirm.vue'
import LucianEmpty from './LucianEmpty.vue'
import LucianField from './LucianField.vue'
import LucianPagination from './LucianPagination.vue'
import LucianProgress from './LucianProgress.vue'
import LucianSearchRecovery from './LucianSearchRecovery.vue'
import LucianSegmented from './LucianSegmented.vue'
import LucianSelect from './LucianSelect.vue'

const props = defineProps({ page: String, project: Object })
const emit = defineEmits(['project', 'navigate'])
const STATUS = { annotated: '已标注', missing: '缺少标签', empty: '空标签', invalid: '异常', negative: '已确认无目标' }
const SPLIT = { train: '训练集', val: '验证集', test: '测试集' }
const ISSUE = {
  missing_label: '缺少标签', empty_label: '空标签', orphan_label: '未配对标签', broken_image: '损坏图片',
  duplicate_image: '重复图片', duplicate_box: '重复框', pair_collision: '配对冲突', read_only_label: '只读标签',
  split_conflict: '划分冲突', invalid_class: '类别越界', invalid_row: '异常行', invalid_encoding: '编码异常',
  invalid_coordinates: '坐标异常', label_read_error: '无法读取标签',
}
const ACTIONS = {
  drop_class: '删除指定类别的框', reclassify: '批量更改框类别', clear: '清空标签文件', delete_file: '删除整个标签文件',
  rename_class: '更改类别名称', merge_classes: '合并类别', reorder_classes: '重排类别编号', edit: '手工标注', ai: 'AI 标注',
}
const COLOR = ['#5ce2c1', '#a6a0fa', '#efae6b', '#7eb5ff', '#ea92ba', '#e2d875']
const PAGE_SIZE = 60
const ANNOTATION_MODES = [
  { value: 'draw', label: '绘制', shortcut: 'D' },
  { value: 'move', label: '选择', shortcut: 'V' },
]
const STATUS_OPTIONS = [{ value: '', label: '所有标注状态' }, ...Object.entries(STATUS).map(([value, label]) => ({ value, label }))]
const SIMILARITY_OPTIONS = [
  { value: 'exact', label: 'SHA-256 精确匹配' }, { value: 'phash', label: 'pHash 感知哈希' },
  { value: 'ssim', label: 'SSIM 结构相似度' }, { value: 'histogram', label: '颜色直方图' },
]
const BATCH_ACTIONS = Object.entries(ACTIONS).filter(([value]) => value !== 'edit' && value !== 'ai')
  .map(([value, label]) => ({ value, label }))
const BATCH_SCOPES = [
  { value: 'all', label: '整个数据集' }, { value: 'filtered', label: '按条件筛选' },
  { value: 'selection', label: '指定图片路径' },
]

const message = ref('')
const error = ref(false)
const operation = ref('')
const progress = ref(null)
const confirmation = ref(null)
let controller
function notice(text, failed = false) {
  message.value = text
  error.value = failed
}

async function run(name, action, options = {}) {
  if (operation.value) return undefined
  operation.value = name
  notice('')
  progress.value = null
  controller = new AbortController()
  try {
    return await api.run(`dataset.${action}`, { revision: props.project?.revision, ...options }, {
      signal: controller.signal,
      progress: update => { progress.value = update },
    })
  } catch (failure) {
    notice(controller.signal.aborted ? '任务已取消。' : (failure.message || String(failure)), !controller.signal.aborted)
    return undefined
  } finally {
    operation.value = ''
    progress.value = null
    controller = null
  }
}

function cancel() { controller?.abort() }

const query = ref('')
const filter = ref('')
const imageSuggestions = computed(() => {
  if (query.value && !filter.value) return [{ key: 'query', label: '图片搜索', count: props.project?.total }]
  if (filter.value && !query.value) return [{ key: 'status', label: STATUS[filter.value], count: props.project?.total }]
  return []
})
const listPage = ref(0)
const list = ref({ total: 0, samples: [] })
const listPending = ref(false)
let adjacentPage = 0
const sample = ref(null)
const boxes = ref([])
const saved = ref('[]')
const undo = ref([])
const selected = ref(-1)
const category = ref(0)
const mode = ref('draw')
const zoom = ref(1)
const artboard = ref(null)
const imageBroken = ref(false)
const gesture = ref(null)
const draft = ref(null)
const saveVersion = ref(0)
const saveWarning = ref(0)
const dirty = computed(() => JSON.stringify(boxes.value) !== saved.value)
const classes = computed(() => props.project?.classes ?? [])
const canEdit = computed(() => sample.value?.writable && !imageBroken.value && !operation.value)
const samplePosition = computed(() => list.value.samples.findIndex(row => row.id === sample.value?.id))
const hasPreviousSample = computed(() => samplePosition.value > 0 || listPage.value > 0)
const hasNextSample = computed(() => samplePosition.value < list.value.samples.length - 1 ||
  (listPage.value + 1) * PAGE_SIZE < list.value.total)
const percent = computed(() => progress.value?.total ? Math.min(100, (progress.value.done / progress.value.total) * 100) : 0)

function canLeave() {
  if (!dirty.value) return true
  if (!window.confirm('当前标注尚未保存。放弃这些修改？')) {
    saveWarning.value++
    return false
  }
  discardEdits()
  return true
}
defineExpose({ canLeave, openSample, hasUnsaved: () => dirty.value })

function discardEdits() { setSample(sample.value) }

function cloneBoxes() { return boxes.value.map(box => ({ ...box })) }
function checkpoint(previous = cloneBoxes()) { undo.value = [...undo.value.slice(-29), previous] }
function undoLast() {
  if (!undo.value.length || !canEdit.value) return
  boxes.value = undo.value.pop()
  selected.value = -1
}

function setSample(value) {
  imageBroken.value = false
  sample.value = value
  boxes.value = (value?.boxes ?? []).map(box => ({ ...box }))
  selected.value = -1
  saved.value = JSON.stringify(boxes.value)
  undo.value = []
}

let sampleRequest = 0
let pendingSample = ''
async function select(id, force = false) {
  if (!id || (!force && (id === sample.value?.id || !canLeave()))) return
  const request = ++sampleRequest
  pendingSample = id
  try {
    const result = await api.run('dataset.image', { id, revision: props.project?.revision })
    if (request === sampleRequest) setSample(result)
  } catch (failure) {
    if (request === sampleRequest) notice(failure.message || String(failure), true)
  } finally {
    if (request === sampleRequest) pendingSample = ''
  }
}

let listRequest = 0
async function loadList() {
  if (props.page !== 'annotation' || !props.project) return
  const request = ++listRequest
  listPending.value = true
  try {
    const value = await api.run('dataset.list', { revision: props.project.revision, query: query.value,
      status: filter.value, offset: listPage.value * PAGE_SIZE, limit: PAGE_SIZE })
    if (request !== listRequest) return
    if (!value.samples.length && listPage.value && value.total) {
      listPage.value = Math.max(0, Math.ceil(value.total / PAGE_SIZE) - 1)
      return
    }
    list.value = value
    if (adjacentPage && value.samples.length) {
      const item = adjacentPage > 0 ? value.samples[0] : value.samples.at(-1)
      adjacentPage = 0
      await select(item.id, true)
    } else if (!sample.value && !pendingSample && value.samples[0]) await select(value.samples[0].id, true)
  } catch (failure) {
    if (request === listRequest) notice(failure.message || String(failure), true)
  } finally {
    if (request === listRequest) listPending.value = false
  }
}

function openSample(id) {
  if (!canLeave()) return
  adjacentPage = 0
  if (props.page !== 'annotation') emit('navigate', 'annotation')
  return select(id, true)
}
const jumpToImage = openSample

function adjacent(offset) {
  const next = list.value.samples[samplePosition.value + offset]
  if (next) { select(next.id); return }
  const page = listPage.value + offset
  if (page < 0 || page * PAGE_SIZE >= list.value.total || !canLeave()) return
  adjacentPage = offset
  listPage.value = page
}

async function save(repair = false) {
  if (!canEdit.value || (!dirty.value && !repair)) return
  const resolveInvalid = sample.value.labelState === 'invalid'
  if (resolveInvalid && !window.confirm('标签中有异常行。保存可见标注后将修复这些行，原文件可从操作历史恢复。')) return
  const value = await run('保存标注', 'save', { id: sample.value.id, boxes: cloneBoxes(), resolveInvalid })
  if (value) {
    setSample(value.sample)
    emit('project', value.project)
    saveVersion.value++
  }
}

async function review() {
  if (!sample.value || !canLeave()) return
  const confirm = !sample.value.negative
  const value = await run('更新复核状态', 'review', { id: sample.value.id, confirm })
  if (value) {
    setSample(value.sample)
    emit('project', value.project)
    notice(confirm ? '已确认此图片没有目标。' : '已撤销负样本确认。')
  }
}

const clamp = (value, min = 0, max = 1) => Math.min(max, Math.max(min, value))
function point(event) {
  const rect = artboard.value.getBoundingClientRect()
  return { x: clamp((event.clientX - rect.left) / rect.width), y: clamp((event.clientY - rect.top) / rect.height) }
}
function bounds(box) {
  return { left: box.cx - box.width / 2, top: box.cy - box.height / 2,
    right: box.cx + box.width / 2, bottom: box.cy + box.height / 2 }
}
function boxFrom(a, b, classId) {
  return { class_id: classId, cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2,
    width: Math.abs(b.x - a.x), height: Math.abs(b.y - a.y) }
}
function startGesture(event, type = 'draw', index = -1, handle = '') {
  if (!canEdit.value || event.button !== 0 || !artboard.value) return
  if (type === 'draw' && mode.value !== 'draw') { selected.value = -1; return }
  if (type === 'draw' && !classes.value.length) return
  event.preventDefault()
  const start = point(event)
  if (index >= 0) selected.value = index
  gesture.value = { type, index, handle, start, original: cloneBoxes(), target: boxes.value[index] }
  artboard.value.setPointerCapture(event.pointerId)
}
function updateGesture(event) {
  const current = gesture.value
  if (!current) return
  const next = point(event)
  if (current.type === 'draw') { draft.value = boxFrom(current.start, next, category.value); return }
  const box = current.target
  if (current.type === 'move') {
    const cx = clamp(box.cx + next.x - current.start.x, box.width / 2, 1 - box.width / 2)
    const cy = clamp(box.cy + next.y - current.start.y, box.height / 2, 1 - box.height / 2)
    boxes.value[current.index] = { ...box, cx, cy }
    return
  }
  const edge = bounds(box)
  const oppositeX = current.handle.includes('l') ? edge.right : edge.left
  const oppositeY = current.handle.includes('t') ? edge.bottom : edge.top
  const fixed = { x: oppositeX, y: oppositeY }
  const snapped = {
    x: current.handle.includes('l') ? Math.min(next.x, fixed.x - 1 / sample.value.width) : Math.max(next.x, fixed.x + 1 / sample.value.width),
    y: current.handle.includes('t') ? Math.min(next.y, fixed.y - 1 / sample.value.height) : Math.max(next.y, fixed.y + 1 / sample.value.height),
  }
  boxes.value[current.index] = boxFrom(fixed, { x: clamp(snapped.x), y: clamp(snapped.y) }, box.class_id)
}
function finishGesture(event, aborted = false) {
  const current = gesture.value
  if (!current) return
  if (aborted) boxes.value = current.original
  else if (draft.value && draft.value.width >= 1 / sample.value.width && draft.value.height >= 1 / sample.value.height) {
    boxes.value.push(draft.value)
    selected.value = boxes.value.length - 1
  }
  if (JSON.stringify(current.original) !== JSON.stringify(boxes.value)) checkpoint(current.original)
  gesture.value = null
  draft.value = null
  if (artboard.value?.hasPointerCapture(event.pointerId)) artboard.value.releasePointerCapture(event.pointerId)
}
function boxStyle(box) {
  const edge = bounds(box)
  return { left: `${edge.left * 100}%`, top: `${edge.top * 100}%`, width: `${box.width * 100}%`,
    height: `${box.height * 100}%`, '--box-color': COLOR[box.class_id % COLOR.length] }
}
function deleteBox() {
  if (selected.value < 0 || !canEdit.value) return
  checkpoint()
  boxes.value.splice(selected.value, 1)
  selected.value = -1
}
function changeCategory(value) {
  if (!canEdit.value || selected.value < 0) return
  checkpoint()
  boxes.value[selected.value].class_id = Number(value)
}
function keydown(event) {
  if (props.page !== 'annotation') return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); save(); return }
  if (event.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName)) return
  if (event.key === 'Delete') deleteBox()
  if (event.key === 'Escape') selected.value = -1
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') { event.preventDefault(); undoLast(); return }
  if (event.key.toLowerCase() === 'd') mode.value = 'draw'
  if (event.key.toLowerCase() === 'v') mode.value = 'move'
}

const issueQuery = ref('')
const issueCode = ref('')
const issuePage = ref(0)
const issues = ref({ total: 0, counts: {}, issues: [] })
const issueSuggestions = computed(() => {
  if (issueQuery.value) {
    const count = issueCode.value ? issues.value.counts[issueCode.value] : props.project?.issueCount
    return [{ key: 'query', label: '路径或说明', count }]
  }
  if (issueCode.value) return [{ key: 'code', label: ISSUE[issueCode.value] || issueCode.value, count: props.project?.issueCount }]
  return []
})
const similarityMethod = ref('phash')
const similarityThreshold = ref(6)
const similarity = ref(null)
let qualityRequest = 0
async function loadIssues() {
  if (props.page !== 'quality' || !props.project) return
  const request = ++qualityRequest
  try {
    const result = await api.run('dataset.issues', { revision: props.project.revision, query: issueQuery.value,
      code: issueCode.value, offset: issuePage.value * PAGE_SIZE, limit: PAGE_SIZE })
    if (request === qualityRequest) issues.value = result
  } catch (failure) {
    if (request === qualityRequest) notice(failure.message || String(failure), true)
  }
}
async function refresh(duplicates = false) {
  const result = await run(duplicates ? '检测精确重复' : '完整性扫描', 'refresh', { verify: true, duplicates })
  if (result) {
    similarity.value = null
    setSample(null)
    issuePage.value = 0
    emit('project', result)
    notice(`扫描完成，发现 ${result.issueCount} 项问题。`)
  }
}
async function saveQuality() {
  const [destination] = await api.pick({ kind: 'save', title: '保存质检报告', defaultPath: 'boxlens-quality.csv',
    filters: [{ name: 'CSV 文件', extensions: ['csv'] }] })
  if (!destination) return
  const result = await run('导出质检报告', 'qualityExport', { destination, query: issueQuery.value, code: issueCode.value })
  if (result) notice(`报告已保存至 ${result.path}`)
}
async function compare() {
  const result = await run('检测相似图片', 'similar', { method: similarityMethod.value, threshold: similarityThreshold.value })
  if (result) similarity.value = result
}

const batchAction = ref('drop_class')
const batchScope = ref('all')
const batchQuery = ref('')
const batchStatus = ref('')
const batchSource = ref(0)
const batchTarget = ref(1)
const batchName = ref('')
const batchOrder = ref('')
const batchPaths = ref('')
const batchPlan = ref(null)
const operations = ref(null)
const output = ref('')
const outputFolder = ref('')
const globalBatch = computed(() => ['rename_class', 'merge_classes', 'reorder_classes'].includes(batchAction.value))
const hasSource = computed(() => ['drop_class', 'reclassify', 'rename_class', 'merge_classes'].includes(batchAction.value))
const hasTarget = computed(() => ['reclassify', 'merge_classes'].includes(batchAction.value))
const batchChanged = computed(() => batchPlan.value && (batchPlan.value.total > 0 ||
  JSON.stringify(batchPlan.value.classes) !== JSON.stringify(classes.value)))

async function generateBatch() {
  const action = batchAction.value
  const scope = globalBatch.value ? 'all' : batchScope.value
  const ids = scope === 'selection' ? batchPaths.value.split('\n').map(value => value.trim()).filter(Boolean) : undefined
  if (ids && !ids.length) { notice('请填写至少一个图片相对路径。', true); return }
  const order = batchOrder.value.trim().split(/[\s,，]+/).filter(Boolean).map(Number)
  batchPlan.value = await run('生成操作预览', 'batch', { action, scope, ids, source: batchSource.value, target: batchTarget.value,
    name: batchName.value, order, query: batchQuery.value, status: batchStatus.value }) ?? null
  operations.value = null
}

async function chooseDestination(suffix) {
  const [folder] = await api.pick({ kind: 'directory', title: '选择输出目录的上级文件夹', defaultPath: outputFolder.value || undefined })
  if (!folder) return ''
  const name = output.value.trim() || `${props.project.name || basename(props.project.root)}_${suffix}`
  if (!name || name === '.' || name === '..' || /[<>:"/\\|?*]|\.$/.test(name)) {
    notice('请输入有效的输出目录名称。', true)
    return ''
  }
  outputFolder.value = folder
  return `${folder.replace(/[\\/]$/, '')}/${name}`
}

async function applyBatch(inPlace) {
  const plan = batchPlan.value
  if (!plan || operation.value) return
  if (inPlace) {
    const accepted = await confirmation.value.confirm({
      title: '就地应用标签修改？',
      description: `将备份并修改 ${plan.total} 张图片的标签。可从操作历史恢复备份。`,
      action: '就地应用',
    })
    if (!accepted || plan !== batchPlan.value) return
  }
  const destination = inPlace ? undefined : await chooseDestination('edited')
  if (!inPlace && !destination) return
  const value = await run(inPlace ? '应用标签操作' : '导出修改副本', 'batchApply', { token: plan.token, inPlace, destination })
  if (value?.project) {
    setSample(null)
    emit('project', value.project)
    notice(operationSummary(value.result), value.result.failed > 0)
  } else if (value?.path) notice(`修改后的副本已导出至 ${value.path}`)
}

async function loadHistory() {
  const value = await run('读取操作历史', 'history')
  if (value) operations.value = value.operations
}

function operationSummary(value) {
  return `已处理 ${value.applied} 项，失败 ${value.failed} 项，未处理 ${value.pending} 项。${value.messages[0] || ''}`
}

async function restoreOperation(id) {
  const revision = props.project?.revision
  const accepted = await confirmation.value.confirm({
    title: '恢复备份中的标签？',
    description: '当前标签将替换为此操作保存的备份。',
    action: '恢复',
  })
  if (!accepted || revision !== props.project?.revision) return
  const value = await run('恢复标签操作', 'restore', { id })
  if (value) {
    setSample(null)
    emit('project', value.project)
    await nextTick()
    await loadHistory()
    notice(operationSummary(value.result), value.result.failed > 0)
  }
}

const ratios = ref([80, 10, 10])
const ratioError = computed(() => {
  const [train, validation, test] = ratios.value
  if ([train, validation, test].some(value => !Number.isInteger(value) || value < 0 || value > 100)) return '请输入 0–100 的整数。'
  if (!train || !validation) return '训练和验证比例必须大于 0。'
  if (train + validation + test !== 100) return '三个比例之和必须为 100%。'
  return ''
})
const seed = ref(42)
const includeUnreviewed = ref(true)
const stratify = ref(false)
const groups = ref('')
const splitPlan = ref(null)
const splitPage = ref(0)
const splitFilter = ref('')
const splitPairs = ref(null)
const splitExported = ref('')
async function pickGroups() {
  const [path] = await api.pick({ kind: 'file', title: '打开分组 CSV', filters: [{ name: 'CSV 文件', extensions: ['csv'] }] })
  if (path) groups.value = path
}
async function generateSplit() {
  if (ratioError.value) return
  splitFilter.value = ''
  splitPage.value = 0
  splitPairs.value = null
  splitPlan.value = await run('生成划分预览', 'split', { ratios: [...ratios.value], seed: seed.value, groups: groups.value,
    includeUnreviewed: includeUnreviewed.value, stratify: stratify.value, limit: PAGE_SIZE }) ?? null
}
async function readSplit() {
  if (!splitPlan.value) return
  const value = await run('读取划分预览', 'splitList', { token: splitPlan.value.token, split: splitFilter.value,
    offset: splitPage.value * PAGE_SIZE, limit: PAGE_SIZE })
  if (value) splitPlan.value = value
}
function changeSplitPage(page) {
  splitPage.value = page - 1
  readSplit()
}
async function moveSplit(id, destination) {
  if (!splitPlan.value) return
  const result = await run('调整划分', 'splitMove', { token: splitPlan.value.token, id, destination,
    split: splitFilter.value, offset: splitPage.value * PAGE_SIZE, limit: PAGE_SIZE })
  if (result) {
    splitPairs.value = null
    splitPlan.value = result
    notice('划分已更新，同组图片已一并移动。')
  } else await readSplit()
}
async function checkSplit() {
  const value = await run('检查跨集近重复', 'splitCheck', { token: splitPlan.value.token })
  if (value) splitPairs.value = value
}
async function exportSplit() {
  const destination = await chooseDestination('split')
  if (!destination) return
  const result = await run('导出数据集', 'splitExport', { token: splitPlan.value.token, destination })
  if (result) { splitExported.value = result.path; notice(`已导出至 ${result.path}`) }
}

watch(() => props.project?.projectId ?? props.project?.source, () => {
  ++sampleRequest
  pendingSample = ''
  adjacentPage = 0
  setSample(null)
  list.value = { total: 0, samples: [] }
  issues.value = { total: 0, counts: {}, issues: [] }
  similarity.value = null
  operations.value = null
  splitExported.value = ''
  category.value = 0
  zoom.value = 1
  listPage.value = 0
  issuePage.value = 0
})
watch(() => props.project?.revision, () => {
  batchPlan.value = null
  splitPlan.value = null
  splitPairs.value = null
  if (sample.value && !dirty.value) select(sample.value.id, true)
})
watch([query, filter], () => { listPage.value = 0 })
watch([issueQuery, issueCode], () => { issuePage.value = 0 })
watch([() => props.page, () => props.project?.revision, query, filter, listPage], (_value, _previous, cleanup) => {
  const timer = setTimeout(loadList, 120)
  cleanup(() => clearTimeout(timer))
}, { immediate: true })
watch([() => props.page, () => props.project?.revision, issueQuery, issueCode, issuePage], (_value, _previous, cleanup) => {
  const timer = setTimeout(loadIssues, 120)
  cleanup(() => clearTimeout(timer))
}, { immediate: true })
watch([batchAction, batchScope, batchSource, batchTarget, batchName, batchOrder, batchQuery, batchPaths, batchStatus],
  () => { batchPlan.value = null })
watch([ratios, seed, includeUnreviewed, stratify, groups], () => { splitPlan.value = null; splitPairs.value = null }, { deep: true })
watch(similarityMethod, value => { similarityThreshold.value = value === 'phash' ? 6 : value === 'exact' ? 100 : 85 })
onMounted(() => window.addEventListener('keydown', keydown))
onBeforeUnmount(() => window.removeEventListener('keydown', keydown))
</script>

<template>
  <LucianEmpty v-if="!project" class="panel" title="请先打开数据集"
    description="支持 YOLO 配置文件和数据集文件夹。" action="前往项目概览" @action="emit('navigate', 'overview')" />
  <div v-else class="ds-workspace">
    <LucianConfirm ref="confirmation" />
    <div v-if="operation || message" class="panel ds-banner" :class="{ 'ds-error': error }" :role="error ? 'alert' : 'status'">
      <div class="ds-banner-content"><strong v-if="operation">{{ operation }}</strong><span v-if="progress?.message">{{ progress.message }}</span><span v-if="message">{{ message }}</span></div>
      <LucianProgress v-if="operation" class="ds-progress" :value="progress?.total ? percent : undefined" :aria-label="operation" />
      <button v-if="operation" class="button" @click="cancel">取消</button>
      <button v-else class="ds-dismiss" aria-label="关闭提示" @click="notice('')">×</button>
    </div>

    <div v-if="page === 'annotation'" class="ds-annotation">
      <aside class="panel ds-panel ds-image-list">
        <header class="ds-heading"><h2>图片</h2><span class="muted mono">{{ list.total }}</span></header>
        <div class="ds-fields">
          <LucianField v-model="query" label="搜索图片" type="search" />
          <LucianSelect v-model="filter" label="标注状态" :options="STATUS_OPTIONS" />
        </div>
        <div class="ds-files" :aria-busy="listPending">
          <button v-for="row in list.samples" :key="row.id" class="ds-file" :class="{ 'ds-active': row.id === sample?.id }" :disabled="!!operation" @click="select(row.id)">
            <span class="ds-dot" :class="`ds-${row.status}`" /><span class="ds-ellipsis" :title="row.id">{{ row.id }}</span><small class="muted">{{ row.boxCount || '' }}</small>
          </button>
          <p v-if="listPending && !list.samples.length" class="muted" role="status">正在读取图片…</p>
          <LucianSearchRecovery v-else-if="!list.samples.length && (query || filter)" title="没有符合条件的图片"
            :suggestions="imageSuggestions" can-reset @remove="$event === 'query' ? query = '' : filter = ''" @reset="query = ''; filter = ''" />
          <p v-else-if="!list.samples.length" class="muted">没有可标注的图片。</p>
        </div>
        <LucianPagination v-if="list.total > PAGE_SIZE" class="ds-pagination" label="图片列表分页"
          :page="listPage + 1" :count="Math.ceil(list.total / PAGE_SIZE)" :disabled="!!operation || listPending"
          @update:page="listPage = $event - 1" />
      </aside>

      <section class="panel ds-panel ds-studio">
        <DatasetSaveBar :key="sample?.id" :dirty="dirty" :saving="operation === '保存标注'" :saved="saveVersion"
          :warning="saveWarning" :disabled="!canEdit" @save="save()" @discard="discardEdits" />
        <header class="ds-heading ds-studio-head">
          <div class="ds-ellipsis"><h2 class="ds-ellipsis" :title="sample?.id">{{ sample?.name || '标注画布' }}</h2><small v-if="sample?.width" class="muted mono">{{ sample.width }} × {{ sample.height }} px</small></div>
          <div class="ds-actions"><button class="button" :disabled="!hasPreviousSample || !!operation || listPending" aria-label="上一张" @click="adjacent(-1)">←</button><button class="button" :disabled="!hasNextSample || !!operation || listPending" aria-label="下一张" @click="adjacent(1)">→</button></div>
        </header>
        <div class="ds-toolbar">
          <LucianSegmented v-model="mode" :options="ANNOTATION_MODES" label="标注工具" />
          <button class="button" :disabled="!undo.length || !canEdit" @click="undoLast">撤销</button>
          <span class="ds-spacer" />
          <button class="button" aria-label="缩小画布" :disabled="zoom <= .5" @click="zoom = Math.max(.5, zoom - .25)">−</button>
          <button class="button mono" title="重置缩放" @click="zoom = 1">{{ Math.round(zoom * 100) }}%</button>
          <button class="button" aria-label="放大画布" :disabled="zoom >= 3" @click="zoom = Math.min(3, zoom + .25)">+</button>
        </div>
        <div class="ds-stage">
          <div v-if="sample?.width && !imageBroken" ref="artboard" class="ds-artboard" :class="{ 'ds-draw': canEdit && mode === 'draw' }"
            :style="{ width: `min(${zoom * 100}%, ${535 * zoom * sample.width / sample.height}px)`, aspectRatio: `${sample.width} / ${sample.height}` }"
            @pointerdown="startGesture($event)" @pointermove="updateGesture" @pointerup="finishGesture($event)" @pointercancel="finishGesture($event, true)">
            <img :src="mediaUrl(sample.path)" :alt="sample.name" draggable="false" @error="imageBroken = true" />
            <div v-for="(box, index) in boxes" :key="index" class="ds-box" :class="{ 'ds-selected-box': selected === index, 'ds-box-edit': mode === 'move' }" :style="boxStyle(box)" @pointerdown.stop="startGesture($event, mode === 'move' ? 'move' : 'draw', mode === 'move' ? index : -1)">
              <span>{{ classes[box.class_id] ?? box.class_id }}</span>
              <i v-for="handle in selected === index && mode === 'move' ? ['tl', 'tr', 'bl', 'br'] : []" :key="handle" class="ds-handle" :class="`ds-${handle}`" @pointerdown.stop="startGesture($event, 'resize', index, handle)" />
            </div>
            <div v-if="draft" class="ds-box ds-draft" :style="boxStyle(draft)" />
          </div>
          <div v-else class="empty-state ds-empty"><strong>{{ sample ? '无法显示此图片' : '选择一张图片' }}</strong><small class="muted">{{ sample ? sample.id : '图片及其 YOLO 标注将在此处显示。' }}</small></div>
        </div>
        <footer class="ds-footer muted"><span>{{ sample ? STATUS[sample.status] : '未选择图片' }}</span><span class="mono">{{ boxes.length }} 个框</span></footer>
      </section>

      <aside class="panel ds-panel ds-inspector">
        <header class="ds-heading"><h2>标注</h2><span class="muted mono">{{ boxes.length }}</span></header>
        <div class="ds-fields"><label>新建框类别<select v-model="category" class="field"><option v-for="(name, id) in classes" :key="id" :value="id">{{ id }} · {{ name }}</option></select></label></div>
        <div class="ds-box-list">
          <button v-for="(box, index) in boxes" :key="index" class="ds-file" :class="{ 'ds-active': selected === index }" @click="selected = index; mode = 'move'"><span class="ds-dot" :style="{ background: COLOR[box.class_id % COLOR.length] }" /><span class="ds-ellipsis">{{ classes[box.class_id] ?? box.class_id }}</span><small class="muted mono">{{ index + 1 }}</small></button>
          <p v-if="!boxes.length" class="muted ds-small">拖动画布绘制检测框。</p>
        </div>
        <div v-if="selected >= 0 && boxes[selected]" class="ds-fields ds-selection-actions">
          <label>当前框类别<select class="field" :value="boxes[selected].class_id" :disabled="!canEdit" @change="changeCategory($event.target.value)"><option v-for="(name, id) in classes" :key="id" :value="id">{{ id }} · {{ name }}</option></select></label>
          <button class="button ds-danger" :disabled="!canEdit" @click="deleteBox">删除当前框</button>
        </div>
        <div v-if="sample?.issues?.length" class="ds-fields ds-issue-notes"><p v-for="issue in sample.issues" :key="`${issue.code}-${issue.line}`" class="ds-small muted">{{ issue.line ? `第 ${issue.line} 行 · ` : '' }}{{ issue.message }}</p><button v-if="sample.labelState === 'invalid' && canEdit && !dirty" class="button" @click="save(true)">修复异常行</button></div>
        <div v-if="sample?.writable && ['missing','empty'].includes(sample.labelState) && !boxes.length" class="ds-fields"><button class="button" :disabled="!!operation" @click="review">{{ sample.negative ? '撤销负样本确认' : '确认无目标' }}</button></div>
      </aside>
    </div>

    <div v-else-if="page === 'quality'" class="ds-tool-columns">
      <aside class="panel ds-panel">
        <header class="ds-heading"><h2>检查</h2></header>
        <div class="ds-fields">
          <button class="button primary" :disabled="!!operation" @click="refresh(false)">完整性扫描</button>
          <button class="button" :disabled="!!operation" @click="refresh(true)">检测完全重复</button>
        </div>
        <header class="ds-heading ds-divider"><h2>相似度检测</h2></header>
        <div class="ds-fields">
          <LucianSelect v-model="similarityMethod" label="算法" :options="SIMILARITY_OPTIONS" />
          <label v-if="similarityMethod !== 'exact'">{{ similarityMethod === 'phash' ? '最大距离' : '相似度下限' }}<input v-model.number="similarityThreshold" type="number" min="0" :max="similarityMethod === 'phash' ? 64 : 100" class="field" /></label>
          <button class="button" :disabled="!!operation" @click="compare">查找相似图片</button>
        </div>
      </aside>
      <section class="panel ds-panel">
        <header class="ds-heading"><h2>{{ similarity ? '相似图片' : '问题列表' }}</h2><div class="ds-actions"><button v-if="similarity" class="button" @click="similarity = null">返回质检列表</button><button v-else class="button" :disabled="!!operation || !issues.total" @click="saveQuality">导出 CSV</button></div></header>
        <template v-if="similarity">
          <p class="ds-caption muted">{{ similarity.pairs.length }} 对相似图片<span v-if="similarity.skipped.length"> · {{ similarity.skipped.length }} 张无法读取</span><span v-if="similarity.truncated"> · 已达到显示上限</span></p>
          <div v-if="similarity.pairs.length" class="ds-table-wrap"><table class="ds-table"><thead><tr><th>图片 A</th><th>图片 B</th><th>分数</th></tr></thead><tbody><tr v-for="(pair, index) in similarity.pairs" :key="index"><td><button class="ds-link" @click="jumpToImage(pair.a.id)">{{ pair.a.id }}</button></td><td><button class="ds-link" @click="jumpToImage(pair.b.id)">{{ pair.b.id }}</button></td><td class="mono">{{ pair.score }}</td></tr></tbody></table></div>
          <div v-else class="ds-empty empty-state">未发现相似图片。</div>
        </template>
        <template v-else>
          <div class="ds-filter-row"><LucianField v-model="issueQuery" label="搜索路径或说明" type="search" /><select v-model="issueCode" class="field" aria-label="问题类型"><option value="">所有问题</option><option v-for="(count, code) in issues.counts" :key="code" :value="code">{{ ISSUE[code] || code }} · {{ count }}</option></select></div>
          <div v-if="issues.issues.length" class="ds-table-wrap"><table class="ds-table"><thead><tr><th>路径</th><th>问题</th><th>说明</th></tr></thead><tbody><tr v-for="(issue, index) in issues.issues" :key="index"><td><button v-if="issue.sample_key" class="ds-link" @click="jumpToImage(issue.sample_key)">{{ issue.sample_key }}</button><span v-else :title="issue.path">{{ basename(issue.path) }}</span></td><td>{{ ISSUE[issue.code] || issue.code }}</td><td class="muted">{{ issue.line ? `第 ${issue.line} 行 · ` : '' }}{{ issue.message }}</td></tr></tbody></table></div>
          <LucianSearchRecovery v-else-if="issueQuery || issueCode" class="ds-recovery" title="没有符合条件的问题"
            :suggestions="issueSuggestions" can-reset @remove="$event === 'query' ? issueQuery = '' : issueCode = ''" @reset="issueQuery = ''; issueCode = ''" />
          <div v-else class="ds-empty empty-state">没有符合条件的问题。</div>
          <LucianPagination v-if="issues.total > PAGE_SIZE" class="ds-pagination" label="质检问题分页"
            :page="issuePage + 1" :count="Math.ceil(issues.total / PAGE_SIZE)" @update:page="issuePage = $event - 1" />
        </template>
      </section>
    </div>

    <div v-else-if="page === 'batch'" class="ds-tool-columns">
      <aside class="panel ds-panel">
        <header class="ds-heading"><h2>操作参数</h2></header>
        <fieldset class="ds-fields" :disabled="!!operation">
          <LucianSelect v-model="batchAction" label="操作" :options="BATCH_ACTIONS" />
          <LucianSelect v-if="!globalBatch" v-model="batchScope" label="范围" :options="BATCH_SCOPES" />
          <template v-if="!globalBatch && batchScope === 'filtered'">
            <LucianField v-model="batchQuery" label="筛选文件名" />
            <LucianSelect v-model="batchStatus" label="筛选标注状态" :options="STATUS_OPTIONS" />
          </template>
          <textarea v-if="!globalBatch && batchScope === 'selection'" v-model="batchPaths" class="field" placeholder="每行一条图片相对路径" aria-label="图片相对路径" rows="4" />
          <label v-if="hasSource">源类别<select v-model="batchSource" class="field"><option v-for="(name, id) in classes" :key="id" :value="id">{{ id }} · {{ name }}</option></select></label>
          <label v-if="hasTarget">目标类别<select v-model="batchTarget" class="field"><option v-for="(name, id) in classes" :key="id" :value="id">{{ id }} · {{ name }}</option></select></label>
          <LucianField v-if="batchAction === 'rename_class'" v-model="batchName" label="新类别名" />
          <LucianField v-if="batchAction === 'reorder_classes'" v-model="batchOrder" label="新的类别编号顺序" :placeholder="classes.map((_name, id) => id).join(', ')" />
          <button class="button primary" :disabled="!!operation" @click="generateBatch">生成预览</button>
          <button class="button" :disabled="!!operation" @click="loadHistory">操作历史</button>
        </fieldset>
      </aside>
      <section class="panel ds-panel">
        <header class="ds-heading"><h2>{{ operations ? '操作历史' : '批量修改预览' }}</h2><button v-if="operations" class="button" @click="operations = null">返回预览</button></header>
        <template v-if="operations">
          <div v-if="operations.length" class="ds-table-wrap"><table class="ds-table"><thead><tr><th>操作</th><th>时间</th><th>已写入</th><th>失败</th><th></th></tr></thead><tbody><tr v-for="row in operations" :key="row.operation_id"><td>{{ ACTIONS[row.action] || row.action }}</td><td class="muted mono">{{ new Date(row.timestamp).toLocaleString() }}</td><td>{{ row.applied }}</td><td>{{ row.failed }}</td><td><button class="button" :disabled="!row.restorable || !!operation" @click="restoreOperation(row.operation_id)">恢复</button></td></tr></tbody></table></div>
          <div v-else class="ds-empty empty-state">暂时没有就地写入记录。</div>
        </template>
        <template v-else-if="batchPlan">
          <p class="ds-caption muted">{{ batchPlan.total }} 张计划修改 · {{ batchPlan.skippedTotal }} 张跳过<span v-if="batchPlan.changes.length < batchPlan.total"> · 显示前 {{ batchPlan.changes.length }} 张</span></p>
          <p v-if="JSON.stringify(batchPlan.classes) !== JSON.stringify(classes)" class="ds-caption">新类别表 {{ batchPlan.classes.join('、') }}</p>
          <div v-if="batchPlan.changes.length || batchPlan.skipped.length" class="ds-table-wrap"><table class="ds-table"><thead><tr><th>图片</th><th>原框数</th><th>新框数</th><th>计划变更</th></tr></thead><tbody><tr v-for="change in batchPlan.changes" :key="change.id"><td><button class="ds-link" @click="jumpToImage(change.id)">{{ change.id }}</button></td><td>{{ change.before }}</td><td>{{ change.after }}</td><td>{{ change.delete ? '删除标签' : '更新标签' }}</td></tr><tr v-for="[id, reason] in batchPlan.skipped" :key="id"><td>{{ id }}</td><td>—</td><td>—</td><td class="muted">{{ reason }}</td></tr></tbody></table></div>
          <div v-else class="ds-empty empty-state">没有需要修改的标签。</div>
          <div class="ds-filter-row"><LucianField v-model="output" label="输出文件夹名称（可选）" /><button class="button" :disabled="!batchChanged || !!operation" @click="applyBatch(false)">导出副本</button><button v-if="batchPlan.allowInPlace" class="button ds-danger" :disabled="!batchPlan.total || !!operation" @click="applyBatch(true)">就地应用</button></div>
        </template>
        <div v-else class="ds-empty empty-state">生成预览后可查看受影响的图片和标签。</div>
      </section>
    </div>

    <div v-else-if="page === 'split'" class="ds-tool-columns">
      <aside class="panel ds-panel">
        <header class="ds-heading"><h2>划分参数</h2></header>
        <fieldset class="ds-fields" :disabled="!!operation">
          <div class="ds-ratios"><label v-for="(name, id) in ['训练 %', '验证 %', '测试 %']" :key="name">{{ name }}<input v-model.number="ratios[id]" class="field" type="number" min="0" max="100" :aria-invalid="Boolean(ratioError)" :aria-describedby="ratioError ? 'ds-ratio-error' : undefined" /></label></div>
          <p v-if="ratioError" id="ds-ratio-error" class="ds-ratio-error" role="status">{{ ratioError }}</p>
          <label>随机种子<input v-model.number="seed" class="field" type="number" /></label>
          <LucianCheckbox v-model="includeUnreviewed">包含待复核的无框图片</LucianCheckbox>
          <LucianCheckbox v-model="stratify">按类别分层</LucianCheckbox>
          <button class="button" :title="groups" @click="pickGroups">{{ groups ? basename(groups) : '选择分组 CSV' }}</button>
          <button v-if="groups" class="button" @click="groups = ''">移除分组 CSV</button>
          <button class="button primary" :disabled="!!operation || Boolean(ratioError)" @click="generateSplit">生成划分预览</button>
        </fieldset>
      </aside>
      <section class="panel ds-panel">
        <header class="ds-heading"><h2>划分预览</h2><button v-if="splitPlan" class="button" :disabled="!!operation" @click="checkSplit">检查跨集近重复</button></header>
        <template v-if="splitPlan">
          <DatasetSplitMeter :counts="splitPlan.counts" :labels="SPLIT" />
          <p v-if="splitPlan.excludedTotal || splitPlan.missingGroups" class="ds-caption muted">排除 {{ splitPlan.excludedTotal }} 张<span v-if="splitPlan.missingGroups"> · {{ splitPlan.missingGroups }} 张未匹配分组</span></p>
          <template v-if="splitPairs">
            <header class="ds-heading ds-divider"><h2>{{ splitPairs.pairs.length }} 对跨集近重复</h2><button class="button" @click="splitPairs = null">返回划分列表</button></header>
            <div v-if="splitPairs.pairs.length" class="ds-table-wrap"><table class="ds-table"><thead><tr><th>图片 A</th><th>图片 B</th><th>距离</th></tr></thead><tbody><tr v-for="(pair, index) in splitPairs.pairs" :key="index"><td><button class="ds-link" @click="jumpToImage(pair.a.id)">{{ pair.a.id }}</button> · {{ SPLIT[pair.a.split] }}</td><td><button class="ds-link" @click="jumpToImage(pair.b.id)">{{ pair.b.id }}</button> · {{ SPLIT[pair.b.split] }}</td><td>{{ pair.score }}</td></tr></tbody></table></div>
          </template>
          <template v-else>
            <div class="ds-filter-row"><select v-model="splitFilter" class="field" aria-label="筛选划分" :disabled="!!operation" @change="splitPage = 0; readSplit()"><option value="">所有集合</option><option v-for="(label, key) in SPLIT" :key="key" :value="key">{{ label }}</option></select></div>
            <div v-if="splitPlan.entries.length" class="ds-table-wrap"><table class="ds-table"><thead><tr><th>图片</th><th>划分</th><th>分组</th><th>框数</th></tr></thead><tbody><tr v-for="row in splitPlan.entries" :key="row.id"><td><button class="ds-link" @click="jumpToImage(row.id)">{{ row.id }}</button></td><td><select class="field ds-inline-field" :value="row.split" :aria-label="`${row.id} 所属划分`" :disabled="!!operation" @change="moveSplit(row.id, $event.target.value)"><option v-for="(label, key, index) in SPLIT" v-show="ratios[index]" :key="key" :value="key">{{ label }}</option></select></td><td class="muted">{{ row.group || '—' }}</td><td>{{ row.boxes }}</td></tr></tbody></table></div>
            <LucianPagination v-if="splitPlan.total > PAGE_SIZE" class="ds-pagination" label="划分结果分页"
              :page="splitPage + 1" :count="Math.ceil(splitPlan.total / PAGE_SIZE)" :disabled="!!operation" @update:page="changeSplitPage" />
          </template>
          <div class="ds-filter-row"><LucianField v-model="output" label="输出文件夹名称（可选）" /><button class="button primary" :disabled="!!operation" @click="exportSplit">导出数据集</button><button v-if="splitExported" class="button" @click="api.reveal(splitExported)">查看导出目录</button></div>
        </template>
        <div v-else class="ds-empty empty-state">预览将显示集合大小、类别覆盖及分组归属。</div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.ds-workspace { display: grid; gap: 14px; min-width: 0; }
.ds-annotation { display: grid; grid-template-columns: minmax(145px, .85fr) minmax(300px, 3fr) minmax(145px, .85fr); gap: 12px; min-width: 0; }
.ds-tool-columns { display: grid; grid-template-columns: minmax(202px, 240px) minmax(0, 1fr); gap: 14px; align-items: start; }
.ds-panel { min-width: 0; overflow: hidden; }
.ds-heading { min-height: 57px; display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 10px 15px; }
.ds-heading h2 { margin: 0; color: inherit; font-size: 14px; font-weight: 700; }
.ds-heading small { display: block; margin-top: 4px; font-size: 11px; }
.ds-divider { border-top: 1px solid var(--line, #253342); }
.ds-studio-head { min-height: 66px; }
.ds-fields { padding: 0 13px 14px; display: grid; gap: 9px; }
fieldset.ds-fields { min-width: 0; margin: 0; border: 0; }
.ds-fields > label:not(.u433), .ds-ratios label { display: grid; gap: 6px; font-size: 12px; }
.ds-fields .field, .ds-filter-row .field { width: 100%; min-width: 0; }
.ds-actions, .ds-toolbar, .ds-filter-row { display: flex; align-items: center; gap: 7px; }
.ds-toolbar, .ds-filter-row, .ds-pagination { padding: 9px 13px; }
.ds-toolbar { border-top: 1px solid var(--line, #253342); border-bottom: 1px solid var(--line, #253342); flex-wrap: wrap; }
.ds-filter-row .field:first-child, .ds-filter-row .u025 { flex: 1; min-width: 106px; }
.ds-filter-row .field:not(:first-child) { width: auto; }
.ds-recovery { margin: 0 13px 13px; }
.ds-spacer { flex: 1; }
.ds-ellipsis { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; min-width: 0; }
.ds-files, .ds-box-list { max-height: 506px; overflow: auto; padding: 0 8px 8px; }
.ds-files p, .ds-box-list p { padding: 4px 6px; }
.ds-box-list { max-height: 410px; }
.ds-file { display: flex; width: 100%; align-items: center; gap: 8px; padding: 8px 7px; border: 1px solid transparent; border-radius: 6px; background: transparent; text-align: left; text-wrap: nowrap; color: inherit; font: inherit; font-size: 12px; cursor: pointer; }
.ds-file small { margin-left: auto; }
.ds-file:hover, .ds-active { background: color-mix(in srgb, var(--accent, #5ce2c1), transparent 90%); }
.ds-active { border-color: color-mix(in srgb, var(--accent, #5ce2c1), transparent 67%); }
.ds-dot { width: 6px; height: 6px; flex: 0 0 6px; border-radius: 50%; background: #657588; }
.ds-annotated, .ds-negative { background: var(--accent, #5ce2c1); }
.ds-missing, .ds-empty.ds-dot { background: #e4b575; }
.ds-invalid { background: #ee91a0; }
.ds-stage { display: grid; grid-template-columns: minmax(0, 1fr); align-items: safe center; justify-items: safe center; background: var(--canvas, #0a111a); min-height: 410px; max-height: 580px; padding: 13px; overflow: auto; }
.ds-artboard { position: relative; touch-action: none; user-select: none; align-self: center; flex-shrink: 0; }
.ds-artboard img { width: 100%; height: 100%; display: block; object-fit: fill; image-orientation: from-image; pointer-events: none; }
.ds-draw { cursor: crosshair; }
.ds-box { position: absolute; border: 2px solid var(--box-color); color: #081519; background: color-mix(in srgb, var(--box-color), transparent 91%); }
.ds-box span { position: absolute; left: -2px; top: -2px; padding: 1px 4px; background: var(--box-color); font-size: 10px; font-weight: 700; max-width: min(125px, 28vw); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none; }
.ds-box-edit { cursor: move; }
.ds-selected-box { outline: 1px solid #f7fffc; }
.ds-handle { position: absolute; width: 9px; height: 9px; border: 1px solid #112131; background: var(--box-color); }
.ds-tl { top: -5px; left: -5px; cursor: nwse-resize; }
.ds-tr { top: -5px; right: -5px; cursor: nesw-resize; }
.ds-bl { bottom: -5px; left: -5px; cursor: nesw-resize; }
.ds-br { bottom: -5px; right: -5px; cursor: nwse-resize; }
.ds-draft { pointer-events: none; border-style: dashed; }
.ds-footer { display: flex; justify-content: space-between; gap: 12px; border-top: 1px solid var(--line, #253342); padding: 9px 14px; font-size: 11px; }
.ds-small { margin: 3px 0; font-size: 11px; }
.ds-issue-notes { gap: 3px; }
.ds-danger { color: #ef9aa9; }
.ds-empty { min-height: 160px; display: grid; justify-items: center; align-content: center; gap: 6px; padding: 20px; text-align: center; }
.ds-empty p { margin: 0 0 8px; }
.ds-banner { display: flex; align-items: center; gap: 12px; padding: 8px 12px; font-size: 13px; }
.ds-banner-content { flex: 1; display: grid; gap: 4px; min-width: 0; overflow-wrap: anywhere; }
.ds-banner .ds-progress { flex: none; width: min(28%, 110px); }
.ds-error, .ds-ratio-error { color: var(--danger); }
.ds-dismiss, .ds-link { border: 0; background: none; color: inherit; cursor: pointer; }
.ds-dismiss { font-size: 20px; }
.ds-link { color: var(--accent, #5ce2c1); padding: 0; text-align: left; font: inherit; overflow-wrap: anywhere; }
.ds-link:hover { text-decoration: underline; }
.ds-caption { font-size: 12px; margin: 6px 14px 13px; }
.ds-table-wrap { max-height: 430px; overflow: auto; }
.ds-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.ds-table th, .ds-table td { padding: 9px 13px; border-top: 1px solid var(--line, #253342); text-align: left; overflow-wrap: anywhere; }
.ds-table th { white-space: nowrap; }
.ds-table th, .ds-table td:last-child { min-width: 36px; }
.ds-table tbody tr:hover { background: color-mix(in srgb, var(--accent, #5ce2c1), transparent 97%); }
.ds-ratios { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
.ds-ratio-error { font-size: 12px; }
.ds-inline-field { max-width: 95px; }
@media (max-width: 1120px) {
  .ds-annotation { grid-template-columns: minmax(130px, 165px) minmax(280px, 1fr); }
  .ds-inspector { grid-column: 1 / -1; }
  .ds-inspector .ds-box-list { max-height: 150px; }
}
@media (max-width: 760px) {
  .ds-annotation, .ds-tool-columns { grid-template-columns: minmax(0, 1fr); }
  .ds-filter-row, .ds-heading { flex-wrap: wrap; }
  .ds-stage { min-height: 260px; }
  .ds-files { max-height: 210px; }
}
</style>

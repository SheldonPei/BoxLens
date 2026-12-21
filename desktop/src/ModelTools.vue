<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { api, basename, mediaUrl } from './bridge.js'
import LucianCheckbox from './LucianCheckbox.vue'
import LucianConfirm from './LucianConfirm.vue'
import LucianDisclosure from './LucianDisclosure.vue'
import LucianEmpty from './LucianEmpty.vue'
import LucianField from './LucianField.vue'
import LucianFileDrop from './LucianFileDrop.vue'
import LucianMetric from './LucianMetric.vue'
import LucianProgress from './LucianProgress.vue'
import LucianSearchRecovery from './LucianSearchRecovery.vue'
import ModelPathField from './ModelPathField.vue'
import ModelTrainingLog from './ModelTrainingLog.vue'
import { models, modelTask, modelFeedback } from './modelState.js'

const props = defineProps({ page: { type: String, required: true }, project: { type: Object, default: null } })
const emit = defineEmits(['navigate', 'project'])

const pageState = computed(() => models[props.page])
const feedback = computed(() => modelFeedback[props.page] || {})
const active = computed(() => modelTask.value?.page === props.page)
const busy = computed(() => modelTask.value !== null)
const recognition = models.recognition
const evaluation = models.evaluation
const training = models.training
const ai = models.ai

const checkpoint = [{ name: 'YOLO 权重', extensions: ['pt'] }]
const detector = [{ name: 'YOLO 检测模型', extensions: ['pt', 'onnx'] }]
const yaml = [{ name: '数据集 YAML', extensions: ['yaml', 'yml'] }]
const videos = [{ name: '视频', extensions: ['mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v', 'wmv', 'ts'] }]
const images = [{ name: '图片', extensions: ['jpg', 'jpeg', 'png', 'webp', 'bmp', 'tif', 'tiff'] }]
const recognitionSources = [
  ['images', '图片'], ['video', '本地视频'], ['camera', '摄像头'], ['desktop', '主显示器'], ['stream', '网络视频流'],
]
const recognitionFilters = [['all', '所有结果'], ['found', '有目标'], ['empty', '无目标'], ['failed', '失败']]
const evaluationFilters = [['all', '全部'], ['tp', '正确检出'], ['fp', '含误检'], ['fn', '含漏检']]
const aiFilters = [['all', '所有图片'], ['found', '有候选框'], ['empty', '无候选框']]
const advancedTraining = [
  ['lr0', '初始学习率', 0.00001, 1, 0.0001], ['lrf', '最终学习率比例', 0.00001, 1, 0.0001],
  ['momentum', '动量', 0, 0.999, 0.001], ['weight_decay', '权重衰减', 0, 1, 0.0001],
  ['patience', '早停等待轮次', 0, 10000, 1], ['workers', '数据加载线程', 0, 32, 1],
  ['seed', '随机种子', 0, 2147483647, 1], ['hsv_h', '色相变化', 0, 1, 0.01],
  ['hsv_s', '饱和度变化', 0, 1, 0.01], ['hsv_v', '亮度变化', 0, 1, 0.01],
  ['degrees', '最大旋转角度', 0, 180, 0.1], ['translate', '平移', 0, 1, 0.01], ['scale', '缩放', 0, 1, 0.01],
  ['fliplr', '水平翻转', 0, 1, 0.01], ['flipud', '垂直翻转', 0, 1, 0.01],
  ['mosaic', 'Mosaic', 0, 1, 0.01], ['mixup', 'MixUp', 0, 1, 0.01],
]

const confirmDialog = ref(null)
const publishConfirm = ref(null)
const dialogContent = ref(null)
const enlarged = ref(null)
const enlargedSrc = ref('')
const largeError = ref('')
const resultsSearch = ref(null)
const liveMetrics = ref([])
let answer
let evaluationPreviewRequest = 0

const filepath = (state, key, title, filters, kind = 'file') =>
  choose({ kind, title, filters }, (paths) => { state[key] = paths[0] })

async function choose(options, apply) {
  const page = props.page
  try {
    const paths = await api.pick(options)
    if (paths?.length) apply(paths)
  } catch (error) {
    modelFeedback[page] = { error: error.message }
  }
}

function ask(title, message, action) {
  dialogContent.value = { title, message, action }
  confirmDialog.value.showModal()
  return new Promise(resolve => { answer = resolve })
}

function closeConfirm() {
  answer?.(confirmDialog.value?.returnValue === 'confirm')
  answer = null
  if (confirmDialog.value) confirmDialog.value.returnValue = ''
}

function confirmWeights(paths) {
  const checkpoints = paths.filter(path => path?.toLowerCase().endsWith('.pt'))
  return checkpoints.length === 0 || ask('确认模型来源',
    `${checkpoints.map(basename).join('、')}\n\n加载 .pt 文件可能执行其中的代码。只有你自己训练或从可信发布者获取的权重才应加载。`, '确认并继续')
}

onBeforeUnmount(() => { answer?.(false) })
watch(() => props.page, () => {
  if (confirmDialog.value?.open) confirmDialog.value.close()
  if (enlarged.value?.open) enlarged.value.close()
  answer?.(false)
  answer = null
})

async function run(action, args, label, finished, onProgress) {
  if (modelTask.value) return
  const page = props.page
  const controller = new AbortController()
  const task = { page, controller }
  modelTask.value = task
  modelFeedback[page] = { message: label, done: 0, total: 0 }
  try {
    const result = await api.run(action, args, {
      signal: controller.signal,
      progress(payload) {
        if (modelTask.value !== task) return
        const status = modelFeedback[page]
        if (payload.message) status.message = payload.message
        if (Number.isFinite(payload.done)) status.done = payload.done
        if (Number.isFinite(payload.total)) status.total = payload.total
        onProgress?.(payload)
      },
    })
    if (controller.signal.aborted && !result?.project) {
      modelFeedback[page].message = '已停止'
    } else {
      modelFeedback[page].message = finished?.(result) || '已完成'
    }
  } catch (error) {
    modelFeedback[page] = controller.signal.aborted ? { message: '已停止' } : { error: error.message }
    if (!controller.signal.aborted && ['model.train', 'model.trainingResume'].includes(action)) appendTrainingLog(error.message, true)
  } finally {
    if (modelTask.value === task) modelTask.value = null
  }
}

function stop() {
  modelFeedback[props.page].message = '正在停止…'
  modelTask.value?.controller.abort()
}

function resetInputs(target, fields) {
  Object.assign(target, fields)
}

const recognitionReady = computed(() => {
  const source = recognition[recognition.kind]
  return recognition.model && (
    recognition.kind === 'desktop' || recognition.kind === 'camera' && Number.isInteger(source) ||
    recognition.kind === 'images' && source.length > 0 || typeof source === 'string' && source.trim()
  )
})

function filterResults(rows, search, filter, matchesSearch, matchesFilter) {
  const term = search.trim().toLowerCase()
  return rows.filter(item => (!term || matchesSearch(item, term)) && (filter === 'all' || matchesFilter(item, filter)))
}

function resultSuggestions(state, rows, filters, matchesSearch, matchesFilter) {
  const suggestions = []
  if (state.search.trim()) {
    const count = filterResults(rows, '', state.filter, matchesSearch, matchesFilter).length
    suggestions.push({ key: 'search', label: state.search.trim(), count })
  }
  if (state.filter !== 'all') {
    const count = filterResults(rows, state.search, 'all', matchesSearch, matchesFilter).length
    suggestions.push({ key: 'filter', label: filters.find(([key]) => key === state.filter)?.[1], count })
  }
  return suggestions
}

async function clearResultFilter(state, key) {
  if (key !== 'filter') state.search = ''
  if (key !== 'search') state.filter = 'all'
  await nextTick()
  resultsSearch.value?.focus({ preventScroll: true })
}

const matchesRecognitionSearch = (item, term) =>
  item.path.toLowerCase().includes(term) || item.detections.some(box => box.label.toLowerCase().includes(term))
const matchesRecognitionFilter = (item, filter) =>
  filter === 'failed' ? Boolean(item.error) : !item.error && Boolean(item.detections.length) === (filter === 'found')
const recognitionRows = computed(() =>
  filterResults(recognition.results, recognition.search, recognition.filter, matchesRecognitionSearch, matchesRecognitionFilter))
const recognitionSuggestions = computed(() =>
  resultSuggestions(recognition, recognition.results, recognitionFilters, matchesRecognitionSearch, matchesRecognitionFilter))
const selectedRecognition = computed(() => recognitionRows.value.find(item => item.path === recognition.selected) || recognitionRows.value[0])
const newestRecognition = computed(() => recognition.results.at(-1))
const recognitionStats = computed(() => {
  if (recognition.kind !== 'images') return recognition.frame
  const result = selectedRecognition.value || newestRecognition.value
  if (!result) return null
  return { device: result.device, elapsed: result.elapsed, detections: result.detections.length }
})
const targetHistory = computed(() => liveMetrics.value.map(frame => frame.detections))
const timeHistory = computed(() => liveMetrics.value.map(frame => frame.elapsed))
const fpsHistory = computed(() => liveMetrics.value.map(frame => frame.fps))

async function startRecognition() {
  if (busy.value || !recognitionReady.value || !await confirmWeights([recognition.model])) return
  resetInputs(recognition, { results: [], selected: '', search: '', filter: 'all', raw: '', frame: null, metadata: null })
  liveMetrics.value = []
  await run('model.recognize', {
    kind: recognition.kind, source: recognition[recognition.kind], model: recognition.model, trusted: true,
    options: { ...recognition.options },
  }, '正在加载模型…', result => recognition.kind === 'images'
    ? `已完成 ${result.count} 张${result.failed ? `，失败 ${result.failed} 张` : ''}`
    : `已完成 ${result.count} 帧`, event => {
    if (event.event === 'image') recognition.results.push(event.item)
    else if (event.event === 'model') recognition.metadata = event
    else if (event.event === 'raw') recognition.raw = event.image
    else if (event.event === 'frame') {
      recognition.frame = event
      const { elapsed, fps, detections } = event
      liveMetrics.value = [...liveMetrics.value.slice(-23), { elapsed, fps, detections }]
    }
  })
}

async function enlargeRecognition() {
  const result = selectedRecognition.value
  if (!result?.preview) return
  enlargedSrc.value = result.preview
  largeError.value = ''
  enlarged.value.showModal()
  if (busy.value) return
  try {
    const response = await api.run('model.recognitionImage', { path: result.path })
    if (enlarged.value?.open && enlargedSrc.value === result.preview) enlargedSrc.value = response.image
  } catch (error) {
    largeError.value = error.message
  }
}

const evaluationRun = computed(() => evaluation.result?.runs[evaluation.run])
const matchesImageKey = (item, term) => item.key.toLowerCase().includes(term)
const matchesEvaluationFilter = (item, filter) => item[filter] > 0
const evaluationRows = computed(() =>
  filterResults(evaluationRun.value?.rows || [], evaluation.search, evaluation.filter, matchesImageKey, matchesEvaluationFilter))
const evaluationSuggestions = computed(() =>
  resultSuggestions(evaluation, evaluationRun.value?.rows || [], evaluationFilters, matchesImageKey, matchesEvaluationFilter))
const selectedEvaluation = computed(() => evaluationRows.value.find(item => item.key === evaluation.selected) || evaluationRows.value[0])
const percent = (value) => value == null ? '—' : `${(value * 100).toFixed(1)}%`

watch([() => selectedEvaluation.value?.key, () => evaluation.run, () => props.page, busy], async ([key, selectedRun, page, running]) => {
  const request = ++evaluationPreviewRequest
  if (page !== 'evaluation' || running) return
  evaluation.preview = ''
  if (!key) return
  try {
    const result = await api.run('model.evaluationImage', { run: selectedRun, key })
    if (evaluationPreviewRequest === request) evaluation.preview = result.image
  } catch (error) {
    if (evaluationPreviewRequest === request) modelFeedback.evaluation = { error: error.message }
  }
}, { immediate: true })

function pickEvaluationSource(folder) {
  choose({ kind: folder ? 'directory' : 'file', title: folder ? '选择独立的测试集目录' : '选择测试集 YAML',
    filters: folder ? undefined : yaml }, (paths) => resetInputs(evaluation, { source: paths[0], standalone: folder }))
}

async function startEvaluation() {
  if (busy.value || !evaluation.model || !await confirmWeights([evaluation.model, evaluation.comparison])) return
  resetInputs(evaluation, { result: null, selected: '', run: 0, preview: '', report: '', search: '', filter: 'all' })
  await run('model.evaluate', { model: evaluation.model, comparison: evaluation.comparison,
    source: evaluation.source, standalone: evaluation.standalone, trusted: true,
    options: { ...evaluation.options } }, '正在打开测试集…', (result) => {
    evaluation.result = result
    return `已评估 ${result.runs[0].rows.length} 张，跳过 ${result.runs[0].skipped.length} 张`
  })
}

function exportEvaluation() {
  choose({ kind: 'directory', title: '选择报告保存位置' }, ([directory]) => {
    run('model.evaluationExport', { directory }, '正在导出报告…', result => {
      evaluation.report = result
      return '评估报告已保存'
    })
  })
}

watch([() => props.page, () => props.project?.source, busy], async ([page, , running]) => {
  if (page !== 'training' || training.data || running) return
  try {
    const { data } = await api.run('model.trainingDefaults', {})
    if (data && !training.data) training.data = data
  } catch (error) {
    modelFeedback.training = { error: error.message }
  }
}, { immediate: true })

const trainingReady = computed(() => training.data && training.model && training.output)
const logClock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
let logSequence = 0
function appendTrainingLog(text, error = false) {
  const now = new Date()
  training.logs.push({ id: ++logSequence, time: logClock.format(now), timestamp: now.toISOString(), text, error })
  if (training.logs.length > 1200) training.logs.shift()
}

function trainingProgress(event) {
  if (event.directory) training.outputPath = event.directory
  if (event.message) appendTrainingLog(event.message)
}

function finishedTraining(result) {
  training.result = result
  training.outputPath = result.directory
  return `已完成 ${result.epochs_completed} 轮训练`
}

async function startTraining() {
  if (busy.value || !trainingReady.value || !await confirmWeights([training.model])) return
  resetInputs(training, { logs: [], result: null, outputPath: '' })
  await run('model.train', { model: training.model, data: training.data, output: training.output, trusted: true,
    options: { ...training.options } }, '正在启动训练…', finishedTraining, trainingProgress)
}

function historyTraining() {
  run('model.trainingHistory', { output: training.output }, '正在读取训练记录…', result => {
    training.history = result
    return result.length ? `${result.length} 次训练` : '该目录没有训练记录'
  })
}

async function resumeTraining(item) {
  if (busy.value || !item.last || !await confirmWeights([item.last])) return
  resetInputs(training, { logs: [], result: null, outputPath: item.directory })
  await run('model.trainingResume', { directory: item.directory, output: training.output, trusted: true },
    '正在恢复训练…', finishedTraining, trainingProgress)
}

async function exportTraining(weights) {
  if (!await confirmWeights([weights])) return
  choose({ kind: 'save', title: '保存 ONNX 模型', filters: [{ name: 'ONNX', extensions: ['onnx'] }] }, ([destination]) => {
    run('model.trainingExport', { model: weights, trusted: true, destination, image_size: training.options.imgsz },
      '正在导出 ONNX…', result => { training.outputPath = result; return 'ONNX 已导出' })
  })
}

function evaluateTraining() {
  evaluation.model = training.result.best
  evaluation.source = training.data
  evaluation.standalone = false
  emit('navigate', 'evaluation')
}

const matchesAiFilter = (item, filter) => Boolean(item.boxes.length) === (filter === 'found')
const aiRows = computed(() =>
  filterResults(ai.result?.items || [], ai.search, ai.filter, matchesImageKey, matchesAiFilter))
const aiSuggestions = computed(() =>
  resultSuggestions(ai, ai.result?.items || [], aiFilters, matchesImageKey, matchesAiFilter))
const selectedAi = computed(() => aiRows.value.find(item => item.key === ai.selected) || aiRows.value[0])
watch(() => props.project?.source, () => resetInputs(ai, { result: null, selected: '', review: null }), { flush: 'sync' })

async function startAi() {
  if (busy.value || !props.project || !ai.model || !await confirmWeights([ai.model])) return
  resetInputs(ai, { result: null, selected: '', search: '', filter: 'found', ignored: {}, review: null, destination: '' })
  await run('model.aiPredict', { model: ai.model, scope: ai.scope, trusted: true, options: { ...ai.options } },
    '正在生成候选框…', result => {
      ai.result = result
      ai.mapping = result.mapping
      return `已预测 ${result.items.length} 张，跳过 ${result.skipped.length} 张`
    })
}

function setCandidate(item, index, accepted) {
  const rejected = ai.ignored[item.key] || []
  ai.ignored[item.key] = accepted ? rejected.filter(value => value !== index) : [...rejected, index]
  ai.review = null
}

function previewAi(onlySelected = false) {
  ai.review = null
  run('model.aiPreview', {
    token: ai.result.token, ignored: JSON.parse(JSON.stringify(ai.ignored)), mapping: { ...ai.mapping },
    append: ai.append, keys: onlySelected ? [selectedAi.value?.key] : null,
  }, '正在生成写入预览…', result => {
    ai.review = result
    return result.changes.length ? `预览包含 ${result.changes.length} 张图片` : '无可写入的候选框'
  })
}

async function applyAi(inPlace) {
  const review = ai.review
  if (!review?.changes.length) return
  async function apply(directory) {
    await run('model.aiApply', { token: review.token, directory, confirmed: inPlace }, '正在保存标签…', result => {
      if (result.project) {
        emit('project', result.project)
        resetInputs(ai, { result: null, selected: '', review: null })
      }
      if (result.path) ai.destination = result.path
      return result.operation
        ? `已写入 ${result.operation.applied} 张，失败 ${result.operation.failed} 张，未处理 ${result.operation.pending} 张`
        : '已导出数据集副本'
    })
  }
  if (!inPlace) {
    choose({ kind: 'directory', title: '选择副本保存位置' }, ([directory]) => apply(directory))
  } else if (await publishConfirm.value.confirm({
    title: '确认就地写入',
    description: `将更新 ${review.changes.length} 张图片的标签。写入记录可在操作历史中恢复。`,
    action: '就地写入',
  }) && props.page === 'ai' && ai.review === review) {
    await apply(null)
  }
}

function boxStyle(box) {
  return { left: `${(box.cx - box.width / 2) * 100}%`, top: `${(box.cy - box.height / 2) * 100}%`,
    width: `${box.width * 100}%`, height: `${box.height * 100}%` }
}

function elapsed(ms) { return Number.isFinite(ms) ? `${ms.toFixed(1)} ms` : '—' }

function matches(path, filters) {
  return filters[0].extensions.includes(path.split('.').at(-1)?.toLowerCase())
}

async function dropFiles(files) {
  if (busy.value || !files?.length) return
  const page = props.page
  try {
    const paths = await api.dropPaths(files)
    if (page !== props.page) return
    const model = paths.find(path => matches(path, ['recognition', 'training'].includes(page) ? checkpoint : detector))
    if (model) pageState.value.model = model
    if (page === 'recognition') {
      const pictures = paths.filter(path => matches(path, images))
      const video = paths.find(path => matches(path, videos))
      if (pictures.length) resetInputs(recognition, { kind: 'images', images: pictures })
      else if (video) resetInputs(recognition, { kind: 'video', video })
    } else if (page === 'evaluation' || page === 'training') {
      const data = paths.find(path => matches(path, yaml))
      if (data && page === 'evaluation') resetInputs(evaluation, { source: data, standalone: false })
      else if (data) training.data = data
    }
  } catch (error) {
    modelFeedback[page] = { error: error.message }
  }
}
</script>

<template>
  <div v-if="pageState" class="model-tools" @dragover.prevent @drop.prevent="dropFiles($event.dataTransfer?.files)">
    <div class="tool-layout model-grid">
      <aside class="panel tool-sidebar model-settings">
        <h2>{{ { recognition: '识别设置', evaluation: '评估设置', training: '训练设置', ai: '预测设置' }[page] }}</h2>
        <LucianFileDrop title="选择模型权重" :selected="pageState.model && basename(pageState.model)" compact :disabled="busy"
          :description="['recognition', 'training'].includes(page) ? '拖放或浏览 .pt 文件' : '拖放或浏览 .pt 或 .onnx 文件'"
          @drop="dropFiles"
          @pick="filepath(pageState, 'model', '选择模型权重', ['recognition', 'training'].includes(page) ? checkpoint : detector)" />

        <template v-if="page === 'recognition'">
          <label class="field">输入来源
            <select v-model="recognition.kind" :disabled="busy">
              <option v-for="[value, label] in recognitionSources" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <ModelPathField v-if="recognition.kind === 'images'" label="识别图片" :disabled="busy"
            :value="recognition.images.length > 1 ? `${recognition.images.length} 张图片` : recognition.images[0]"
            @pick="choose({ kind: 'file', title: '选择识别图片', multiple: true, filters: images }, paths => recognition.images = paths)" />
          <ModelPathField v-if="recognition.kind === 'video'" label="视频文件" :value="recognition.video" :disabled="busy"
            @pick="filepath(recognition, 'video', '选择视频文件', videos)" />
          <label v-if="recognition.kind === 'camera'" class="field">设备编号
            <input v-model.number="recognition.camera" :disabled="busy" type="number" min="0" step="1">
          </label>
          <LucianField v-if="recognition.kind === 'stream'" v-model="recognition.stream" label="视频流地址"
            :disabled="busy" type="url" placeholder="rtsp:// 或 https://" />
          <div class="model-fields">
            <label class="field">模式
              <select v-model="recognition.options.mode" :disabled="busy">
                <option value="auto">自动</option><option value="detect">目标检测</option><option value="segment">实例分割</option>
              </select>
            </label>
            <label class="field">设备
              <select v-model="recognition.options.device" :disabled="busy">
                <option value="auto">自动</option><option value="cpu">CPU</option><option value="cuda:0">CUDA:0</option>
              </select>
            </label>
          </div>
          <LucianDisclosure key="inference-options" title="推理参数">
            <div class="model-fields">
              <label class="field">置信度<input v-model.number="recognition.options.confidence" :disabled="busy" type="number" min="0" max="1" step="0.01"></label>
              <label class="field">NMS IoU<input v-model.number="recognition.options.iou" :disabled="busy" type="number" min="0" max="1" step="0.01"></label>
              <label class="field">输入尺寸<input v-model.number="recognition.options.image_size" :disabled="busy" type="number" min="1" step="32"></label>
              <label class="field">最大检测数<input v-model.number="recognition.options.max_detections" :disabled="busy" type="number" min="1" step="1"></label>
              <label class="field">图片处理线程<input v-model.number="recognition.options.workers" :disabled="busy" type="number" min="1" max="8" step="1"></label>
            </div>
          </LucianDisclosure>
          <button class="button primary" :disabled="busy || !recognitionReady" @click="startRecognition">开始识别</button>
          <div v-if="recognition.metadata" class="model-metadata muted">
            {{ recognition.metadata.task === 'segment' ? '实例分割' : '目标检测' }} · {{ recognition.metadata.classes.length }} 类
            <span class="mono">{{ elapsed(recognition.metadata.elapsed) }}</span>
          </div>
        </template>

        <template v-else-if="page === 'evaluation'">
          <ModelPathField label="对比模型（可选）" :value="evaluation.comparison" clearable :disabled="busy"
            @pick="filepath(evaluation, 'comparison', '选择对比模型', detector)" @clear="evaluation.comparison = ''" />
          <ModelPathField label="测试集" :value="evaluation.source" :hint="project ? '当前项目 · test' : '未选择'" clearable :disabled="busy"
            @pick="pickEvaluationSource(false)" @clear="resetInputs(evaluation, { source: '', standalone: false })" />
          <button class="button" :disabled="busy" @click="pickEvaluationSource(true)">选择独立测试集目录</button>
          <div class="model-fields">
            <label class="field">置信度<input v-model.number="evaluation.options.confidence" :disabled="busy" type="number" min="0" max="1" step="0.01"></label>
            <label class="field">匹配 IoU<input v-model.number="evaluation.options.match_iou" :disabled="busy" type="number" min="0.01" max="1" step="0.01"></label>
            <label class="field">输入尺寸<input v-model.number="evaluation.options.image_size" :disabled="busy" type="number" min="1" step="32"></label>
            <label class="field">类别匹配
              <select v-model="evaluation.options.class_matching" :disabled="busy"><option value="name">名称</option><option value="id">编号</option></select>
            </label>
          </div>
          <LucianCheckbox v-model="evaluation.options.missing_as_negative" :disabled="busy">将缺失标签视为负样本</LucianCheckbox>
          <button class="button primary" :disabled="busy || !evaluation.model || !(project || evaluation.source)" @click="startEvaluation">运行评估</button>
        </template>

        <template v-else-if="page === 'training'">
          <ModelPathField label="数据集 YAML" :value="training.data" :disabled="busy" @pick="filepath(training, 'data', '选择数据集 YAML', yaml)" />
          <ModelPathField label="输出目录" :value="training.output" :disabled="busy"
            @pick="filepath(training, 'output', '选择训练输出目录', undefined, 'directory')" />
          <div class="model-fields">
            <label class="field">轮次<input v-model.number="training.options.epochs" :disabled="busy" type="number" min="1" max="10000"></label>
            <label class="field">输入尺寸<input v-model.number="training.options.imgsz" :disabled="busy" type="number" min="32" max="4096" step="32"></label>
            <label class="field">批大小<input v-model.number="training.options.batch" :disabled="busy" type="number" min="1" max="4096"></label>
            <label class="field">设备
              <select v-model="training.options.device" :disabled="busy">
                <option value="auto">自动</option><option value="cpu">CPU</option><option value="gpu">NVIDIA GPU</option>
              </select>
            </label>
          </div>
          <LucianDisclosure key="training-options" title="高级参数">
            <div class="model-fields">
              <label class="field model-span">优化器
                <select v-model="training.options.optimizer" :disabled="busy">
                  <option v-for="optimizer in ['auto', 'SGD', 'Adam', 'AdamW', 'RMSProp']" :key="optimizer">{{ optimizer }}</option>
                </select>
              </label>
              <label v-for="[key, label, min, max, step] in advancedTraining" :key="key" class="field">{{ label }}
                <input v-model.number="training.options[key]" :disabled="busy" type="number" :min="min" :max="max" :step="step">
              </label>
              <LucianCheckbox v-model="training.options.plots" class="model-span" :disabled="busy">生成训练图表</LucianCheckbox>
            </div>
          </LucianDisclosure>
          <button class="button primary" :disabled="busy || !trainingReady" @click="startTraining">开始训练</button>
          <button class="button" :disabled="busy || !training.output" @click="historyTraining">读取训练历史</button>
        </template>

        <template v-else>
          <label class="field">预测范围
            <select v-model="ai.scope" :disabled="busy"><option value="unlabeled">未标注图片</option><option value="all">整个数据集</option></select>
          </label>
          <div class="model-fields">
            <label class="field">置信度<input v-model.number="ai.options.confidence" :disabled="busy" type="number" min="0" max="1" step="0.01"></label>
            <label class="field">NMS IoU<input v-model.number="ai.options.iou" :disabled="busy" type="number" min="0" max="1" step="0.01"></label>
            <label class="field">输入尺寸<input v-model.number="ai.options.image_size" :disabled="busy" type="number" min="1" step="32"></label>
          </div>
          <button class="button primary" :disabled="busy || !project || !ai.model" @click="startAi">生成候选框</button>
          <button v-if="!project" class="button" @click="emit('navigate', 'overview')">打开数据集</button>
          <LucianDisclosure v-if="ai.result?.classes.length" title="类别映射">
            <div class="model-mapping">
              <label v-for="(name, id) in ai.result.classes" :key="id" class="field">{{ name }}
                <select :value="ai.mapping[id] ?? ''" :disabled="busy" @change="ai.mapping[id] = $event.target.value; ai.review = null">
                  <option value="">忽略</option>
                  <option v-for="(target, number) in project?.classes || []" :key="number" :value="number">{{ target }}</option>
                </select>
              </label>
            </div>
          </LucianDisclosure>
          <template v-if="ai.result">
            <LucianCheckbox :model-value="ai.append" :disabled="busy" @update:model-value="ai.append = $event; ai.review = null">保留已有框并追加</LucianCheckbox>
            <button class="button" :disabled="busy" @click="previewAi()">预览全部写入</button>
            <button class="button" :disabled="busy || !selectedAi" @click="previewAi(true)">仅预览当前图片</button>
          </template>
        </template>
        <button v-if="active" class="button" :disabled="modelTask.controller.signal.aborted" @click="stop">停止任务</button>
        <LucianProgress v-if="active" :max="feedback.total || 100" :value="feedback.total > 0 ? feedback.done : undefined" aria-label="任务进度" />
        <p v-if="feedback.error" class="model-error" role="alert">{{ feedback.error }}</p>
        <p v-else-if="feedback.message" class="muted model-status" aria-live="polite">{{ feedback.message }}</p>
      </aside>

      <div v-if="page === 'recognition'" class="model-content">
        <div v-if="recognitionStats" class="model-kpis">
          <LucianMetric label="检测目标" :value="recognitionStats.detections" :points="recognition.kind === 'images' ? undefined : targetHistory"
            :live="active && recognition.kind !== 'images'" />
          <LucianMetric label="推理耗时" :value="elapsed(recognitionStats.elapsed)" :points="recognition.kind === 'images' ? undefined : timeHistory"
            :live="active && recognition.kind !== 'images'" />
          <div class="panel"><span>设备</span><strong>{{ recognitionStats.device || '—' }}</strong></div>
          <LucianMetric v-if="recognitionStats.fps" label="识别帧率" :value="`${recognitionStats.fps.toFixed(1)} fps`" :points="fpsHistory" :live="active" />
        </div>
        <section v-if="recognition.kind !== 'images'" class="model-live">
          <div class="panel model-output">
            <h2>原始画面</h2>
            <div class="model-screen"><img v-if="recognition.raw" :src="recognition.raw" alt="原始画面"><p v-else class="muted">{{ active ? '等待输入画面…' : '启动识别后显示画面' }}</p></div>
          </div>
          <div class="panel model-output">
            <h2>识别结果</h2>
            <div class="model-screen"><img v-if="recognition.frame" :src="recognition.frame.image" alt="实时识别结果"><p v-else class="muted">{{ active ? '等待推理结果…' : '检测框与分割结果将在此显示' }}</p></div>
          </div>
        </section>
        <section v-else-if="recognition.results.length" class="panel model-output">
          <div class="model-heading">
            <h2>图片结果 <span class="muted">{{ recognitionRows.length }} / {{ recognition.results.length }}</span></h2>
            <div class="model-quick">
              <input ref="resultsSearch" v-model="recognition.search" type="search" aria-label="搜索图片结果" placeholder="搜索文件名或类别">
              <select v-model="recognition.filter" aria-label="识别状态">
                <option v-for="[value, label] in recognitionFilters" :key="value" :value="value">{{ label }}</option>
              </select>
            </div>
          </div>
          <div v-if="recognitionRows.length" class="model-results">
            <div class="model-list">
              <button v-for="item in recognitionRows" :key="item.path" :class="{ selected: selectedRecognition?.path === item.path }"
                :title="item.path" @click="recognition.selected = item.path">
                <img v-if="item.preview" :src="item.preview" loading="lazy" alt="">
                <div><b>{{ basename(item.path) }}</b><small>{{ item.error ? '识别失败' : `${item.detections.length} 个目标` }}</small></div>
              </button>
            </div>
            <div class="model-result-body">
              <button v-if="selectedRecognition?.preview" class="model-screen model-enlarge" title="查看大图" @click="enlargeRecognition">
                <img :src="selectedRecognition.preview" alt="图片识别结果">
              </button>
              <p v-else-if="selectedRecognition?.error" class="model-error">{{ selectedRecognition.error }}</p>
              <div v-if="selectedRecognition?.detections.length" class="model-tags">
                <span v-for="(box, index) in selectedRecognition.detections" :key="index">{{ box.label }} <b>{{ percent(box.confidence) }}</b></span>
              </div>
            </div>
          </div>
          <LucianSearchRecovery v-else :suggestions="recognitionSuggestions" can-reset
            @remove="clearResultFilter(recognition, $event)" @reset="clearResultFilter(recognition)" />
        </section>
        <LucianEmpty v-else class="panel" title="图片识别"
          :description="active ? '正在读取图片和加载模型…' : '选择本地权重与图片后开始识别。'" />
      </div>

      <div v-else-if="page === 'evaluation'" class="model-content">
        <template v-if="evaluationRun">
          <div class="model-kpis">
            <LucianMetric v-for="[label, value] in [['正确检出', evaluationRun.tp], ['误检', evaluationRun.fp], ['漏检', evaluationRun.fn],
              ['查准率', percent(evaluationRun.precision)], ['召回率', percent(evaluationRun.recall)], ['mAP50–95', percent(evaluationRun.map50_95)]]"
              :key="label" :label="label" :value="value" />
          </div>
          <section v-if="evaluation.result.runs.length > 1" class="panel model-output">
            <h2>模型对比</h2>
            <table class="model-table"><thead><tr><th>模型</th><th>查准率</th><th>召回率</th><th>mAP50</th><th>mAP50–95</th></tr></thead>
              <tbody><tr v-for="(item, index) in evaluation.result.runs" :key="item.model">
                <td><button class="text-button" :aria-pressed="evaluation.run === index" @click="evaluation.run = index">{{ basename(item.model) }}</button></td>
                <td>{{ percent(item.precision) }}</td><td>{{ percent(item.recall) }}</td><td>{{ percent(item.map50) }}</td><td>{{ percent(item.map50_95) }}</td>
              </tr></tbody>
            </table>
          </section>
          <section class="panel model-output">
            <div class="model-heading">
              <h2>测试图片 <span class="muted">{{ evaluationRows.length }}</span></h2>
              <div class="model-quick">
                <select v-if="evaluation.result.runs.length > 1" v-model.number="evaluation.run" aria-label="查看模型">
                  <option v-for="(item, index) in evaluation.result.runs" :key="item.model" :value="index">{{ basename(item.model) }}</option>
                </select>
                <input ref="resultsSearch" v-model="evaluation.search" type="search" aria-label="搜索测试图片" placeholder="搜索文件名">
                <select v-model="evaluation.filter" aria-label="筛选评估结果">
                  <option v-for="[value, label] in evaluationFilters" :key="value" :value="value">{{ label }}</option>
                </select>
              </div>
            </div>
            <div v-if="evaluationRows.length" class="model-results">
              <div class="model-list">
                <button v-for="item in evaluationRows" :key="item.key" :class="{ selected: selectedEvaluation?.key === item.key }" :title="item.key"
                  @click="evaluation.selected = item.key"><div><b>{{ item.key }}</b><small>TP {{ item.tp }} · FP {{ item.fp }} · FN {{ item.fn }}</small></div></button>
              </div>
              <div class="model-screen"><img v-if="evaluation.preview" :src="evaluation.preview" alt="真实标注、正确检出、误检与漏检的四宫格对照"><p v-else class="muted">选择图片查看四宫格</p></div>
            </div>
            <LucianSearchRecovery v-else :suggestions="evaluationSuggestions"
              :can-reset="Boolean(evaluation.search.trim() || evaluation.filter !== 'all')"
              :title="evaluationRun.rows.length ? undefined : '没有可评估的测试图片'"
              @remove="clearResultFilter(evaluation, $event)" @reset="clearResultFilter(evaluation)" />
            <div class="model-actions">
              <button class="button" :disabled="busy" @click="exportEvaluation">导出报告</button>
              <button v-if="evaluation.report" class="button" @click="api.reveal(evaluation.report)">打开报告位置</button>
            </div>
          </section>
          <LucianDisclosure :title="`类别指标 · ${evaluationRun.classes.length} 类`">
            <div class="model-table-scroll"><table class="model-table"><thead><tr><th>类别</th><th>TP</th><th>FP</th><th>FN</th><th>查准率</th><th>召回率</th><th>AP50</th><th>AP50–95</th></tr></thead>
              <tbody><tr v-for="item in evaluationRun.classes" :key="item.name"><td>{{ item.name }}</td><td>{{ item.tp }}</td><td>{{ item.fp }}</td><td>{{ item.fn }}</td>
                <td>{{ percent(item.precision) }}</td><td>{{ percent(item.recall) }}</td><td>{{ percent(item.ap50) }}</td><td>{{ percent(item.ap50_95) }}</td></tr></tbody>
            </table></div>
          </LucianDisclosure>
          <LucianDisclosure v-if="evaluationRun.skipped.length" :title="`跳过 ${evaluationRun.skipped.length} 张`">
            <ul class="model-skipped"><li v-for="[name, error] in evaluationRun.skipped" :key="name">{{ name }} · {{ error }}</li></ul>
          </LucianDisclosure>
        </template>
        <LucianEmpty v-else class="panel" title="测试结果" description="运行评估后查看查准率、召回率及逐图对照。" />
      </div>

      <div v-else-if="page === 'training'" class="model-content">
        <ModelTrainingLog :entries="training.logs" :done="feedback.done" :total="feedback.total" />
        <section v-if="training.result || training.outputPath" class="panel model-output">
          <h2>输出文件</h2>
          <p class="mono muted model-output-path">{{ training.outputPath }}</p>
          <div class="model-actions">
            <button class="button" @click="api.reveal(training.outputPath)">打开输出位置</button>
            <button v-if="training.result?.metrics" class="button" @click="api.reveal(training.result.metrics)">定位 results.csv</button>
            <button v-if="training.result?.best" class="button" :disabled="busy" @click="evaluateTraining">评估 best.pt</button>
            <button v-if="training.result?.best" class="button" :disabled="busy" @click="exportTraining(training.result.best)">导出 ONNX</button>
          </div>
        </section>
        <section v-if="training.history.length" class="panel model-output">
          <h2>训练历史</h2>
          <table class="model-table"><thead><tr><th>输出目录</th><th>轮次</th><th>设备</th><th>操作</th></tr></thead>
            <tbody><tr v-for="item in training.history" :key="item.directory"><td :title="item.directory">{{ basename(item.directory) }}</td>
              <td>{{ item.completed }} / {{ item.epochs }}</td><td>{{ item.device }}</td>
              <td><div class="model-actions"><button class="button" @click="api.reveal(item.directory)">打开位置</button>
                <button class="button" :disabled="busy || !item.last || item.completed >= item.epochs" @click="resumeTraining(item)">续训</button>
                <button v-if="item.best" class="button" :disabled="busy" @click="exportTraining(item.best)">导出 ONNX</button></div></td></tr></tbody>
          </table>
        </section>
      </div>

      <div v-else class="model-content">
        <section v-if="ai.result" class="panel model-output">
          <div class="model-heading">
            <h2>候选框审核 <span class="muted">{{ aiRows.length }} / {{ ai.result.items.length }}</span></h2>
            <div class="model-quick">
              <input ref="resultsSearch" v-model="ai.search" type="search" aria-label="搜索候选结果" placeholder="搜索文件名">
              <select v-model="ai.filter" aria-label="筛选候选结果">
                <option v-for="[value, label] in aiFilters" :key="value" :value="value">{{ label }}</option>
              </select>
            </div>
          </div>
          <div v-if="aiRows.length" class="model-results">
            <div class="model-list">
              <button v-for="item in aiRows" :key="item.key" :class="{ selected: selectedAi?.key === item.key }"
                :title="item.key" @click="ai.selected = item.key"><div><b>{{ item.key }}</b><small>{{ item.boxes.length }} 个候选框</small></div></button>
            </div>
            <div class="model-result-body">
              <div v-if="selectedAi" class="model-screen model-ai-screen">
                <div class="model-ai-image" :style="{ aspectRatio: selectedAi.size?.join(' / ') }">
                  <img :src="mediaUrl(selectedAi.path)" alt="候选框审核图片">
                  <i v-for="(box, index) in selectedAi.existing" :key="`existing-${index}`" class="model-box existing" :style="boxStyle(box)" aria-hidden="true"></i>
                  <template v-for="(box, index) in selectedAi.boxes" :key="index">
                    <i v-if="!ai.ignored[selectedAi.key]?.includes(index)" class="model-box" :style="boxStyle(box)" aria-hidden="true">
                      <span>{{ ai.result.classes[box.class_id] }}</span>
                    </i>
                  </template>
                </div>
              </div>
              <div v-if="selectedAi?.boxes.length" class="model-tags">
                <LucianCheckbox v-for="(box, index) in selectedAi.boxes" :key="index"
                  :model-value="!ai.ignored[selectedAi.key]?.includes(index)" :disabled="busy"
                  @update:model-value="setCandidate(selectedAi, index, $event)">
                  {{ ai.result.classes[box.class_id] }} · {{ percent(box.score) }}
                </LucianCheckbox>
              </div>
            </div>
          </div>
          <LucianSearchRecovery v-else :suggestions="aiSuggestions"
            :can-reset="Boolean(ai.search.trim() || ai.filter !== 'all')"
            :title="ai.result.items.length ? undefined : '没有可审核的候选结果'"
            @remove="clearResultFilter(ai, $event)" @reset="clearResultFilter(ai)" />
        </section>
        <LucianEmpty v-else class="panel" title="候选框"
          :description="project ? '导入检测模型后生成候选框，并逐图复核。' : '打开数据集后可批量生成候选框。'" />
        <section v-if="ai.review" class="panel model-output">
          <h2>写入预览</h2>
          <table v-if="ai.review.changes.length" class="model-table"><thead><tr><th>图片</th><th>原框数</th><th>写入后</th></tr></thead>
            <tbody><tr v-for="item in ai.review.changes" :key="item.key"><td>{{ item.key }}</td><td>{{ item.before }}</td><td>{{ item.after }}</td></tr></tbody>
          </table>
          <p v-else class="muted">当前方案无可写入的候选框。</p>
          <div v-if="ai.review.changes.length" class="model-actions">
            <button class="button primary" :disabled="busy" @click="applyAi(false)">导出副本</button>
            <button class="button" :disabled="busy" @click="applyAi(true)">就地写入</button>
            <button v-if="ai.destination" class="button" @click="api.reveal(ai.destination)">打开副本位置</button>
          </div>
        </section>
        <LucianDisclosure v-if="ai.result?.skipped.length || ai.review?.skipped.length" title="跳过的图片">
          <ul class="model-skipped"><li v-for="([name, error], index) in [...(ai.result?.skipped || []), ...(ai.review?.skipped || [])]" :key="index">{{ name }} · {{ error }}</li></ul>
        </LucianDisclosure>
      </div>
    </div>

    <dialog ref="confirmDialog" class="model-dialog" @close="closeConfirm">
      <h2>{{ dialogContent?.title }}</h2><p>{{ dialogContent?.message }}</p>
      <form method="dialog" class="model-actions"><button class="button" value="cancel" autofocus>取消</button><button class="button primary" value="confirm">{{ dialogContent?.action }}</button></form>
    </dialog>
    <LucianConfirm ref="publishConfirm" />
    <dialog ref="enlarged" class="model-dialog model-large">
      <form method="dialog"><button class="button" aria-label="关闭大图">关闭</button></form>
      <img v-if="enlargedSrc" :src="enlargedSrc" alt="全尺寸识别预览">
      <p v-if="largeError" class="model-error">{{ largeError }}</p>
    </dialog>
  </div>
</template>

<style scoped>
.model-tools { min-width: 0; }
.model-grid { grid-template-columns: minmax(220px, 270px) minmax(0, 1fr); align-items: start; }
.model-settings, .model-output { min-width: 0; padding: 16px; }
.model-settings, .model-content, .model-output { display: grid; align-content: start; gap: 14px; }
.model-content { min-width: 0; }
h2 { margin: 0; font-size: 15px; font-weight: 650; }
h2 .muted { margin-left: 6px; font-size: 12px; font-weight: 400; }
p { margin: 0; }
.model-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.model-settings label.field { display: grid; min-width: 0; gap: 6px; min-height: 0; padding: 0; border: 0; background: transparent; font-size: 12px; }
.model-settings .field :is(input, select), .model-quick :is(input, select) { min-width: 0; width: 100%; min-height: 34px; padding: 6px 8px; border: 1px solid var(--line); border-radius: 7px; background: var(--input); }
.model-span { grid-column: 1 / -1; }
.model-mapping { display: grid; gap: 9px; max-height: 270px; overflow: auto; }
.model-metadata { display: flex; justify-content: space-between; font-size: 12px; }
.model-status, .model-error { overflow-wrap: anywhere; font-size: 12px; line-height: 1.5; }
.model-error { color: var(--danger, #ff8b91); }
.model-kpis { display: flex; gap: 8px; flex-wrap: wrap; }
.model-kpis .u098 { flex: 1 1 112px; }
.model-kpis .panel { display: grid; gap: 5px; padding: 12px 14px; flex: 1 1 92px; min-width: fit-content; }
.model-kpis span { color: var(--muted, #a0a8b1); font-size: 11px; white-space: nowrap; }
.model-kpis strong { font-size: 18px; font-weight: 650; white-space: nowrap; }
.model-live { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.model-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
.model-quick, .model-actions { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; }
.model-quick :is(input, select) { width: auto; max-width: 170px; font-size: 12px; }
.model-quick input { width: 146px; }
.model-results { display: grid; grid-template-columns: minmax(125px, 0.7fr) minmax(200px, 2fr); gap: 12px; }
.model-list { max-height: min(49vh, 510px); overflow: auto; display: grid; gap: 3px; align-content: start; }
.model-list button { display: flex; align-items: center; gap: 8px; text-align: left; padding: 7px; color: inherit; background: transparent; border: 1px solid transparent; border-radius: 6px; cursor: pointer; min-width: 0; }
.model-list button.selected, .model-list button:hover { border-color: var(--border, #343e49); background: var(--surface-raised, #ffffff10); }
.model-list button img { width: 38px; height: 31px; object-fit: cover; border-radius: 3px; }
.model-list button div, .model-list button b { min-width: 0; }
.model-list button b { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 12px; }
.model-list button small { color: var(--muted, #a0a8b1); font-size: 11px; }
.model-result-body { display: grid; align-content: start; gap: 8px; min-width: 0; }
.model-screen { display: grid; place-items: center; width: 100%; min-width: 0; min-height: 210px; aspect-ratio: 16 / 10; background: #111317; border: 1px solid var(--border, #2a343d); border-radius: 7px; overflow: hidden; color: #b9c0c9; }
.model-screen p { color: inherit; text-align: center; padding: 10px; font-size: 12px; }
.model-screen > img { width: 100%; height: 100%; object-fit: contain; min-height: 0; }
.model-enlarge { cursor: zoom-in; padding: 0; }
.model-tags { display: flex; flex-wrap: wrap; gap: 6px; max-height: 150px; overflow: auto; }
.model-tags > * { border-radius: 5px; border: 1px solid var(--border, #343e49); padding: 4px 7px; font-size: 11px; }
.model-tags b { margin-left: 4px; }
.model-table-scroll { overflow-x: auto; }
.model-table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12px; }
.model-table :is(th, td) { padding: 7px 6px; border-bottom: 1px solid var(--border, #343e49); overflow-wrap: anywhere; }
.model-table th { color: var(--muted, #a0a8b1); font-weight: 500; }
.model-skipped { max-height: 200px; overflow: auto; margin: 9px 0 0; padding-left: 18px; font-size: 12px; }
.model-output-path { overflow-wrap: anywhere; font-size: 12px; }
.model-ai-screen { display: flex; align-items: center; justify-content: center; aspect-ratio: auto; padding: 9px; }
.model-ai-image { position: relative; width: auto; max-width: 100%; display: grid; }
.model-ai-image img { display: block; max-width: 100%; max-height: 430px; width: auto; height: auto; object-fit: contain; }
.model-box { position: absolute; border: 1.5px solid #a2f6b3; pointer-events: none; }
.model-box.existing { border-color: #77b2ff; }
.model-box span { position: absolute; top: 0; left: 0; background: #a2f6b3; color: #112116; font-style: normal; font-size: 10px; white-space: nowrap; padding: 1px 3px; transform: translateY(-100%); }
.model-dialog { max-width: min(440px, 85vw); color: var(--text, #eef2f0); background: var(--surface, #20262c); border: 1px solid var(--border, #343e49); padding: 20px; border-radius: 10px; }
.model-dialog::backdrop { background: #05070bb8; }
.model-dialog p { white-space: pre-line; margin: 12px 0 16px; line-height: 1.6; font-size: 13px; }
.model-dialog .model-actions { justify-content: flex-end; }
.model-large { max-width: min(1200px, 90vw); max-height: 90vh; }
.model-large form { display: flex; justify-content: flex-end; margin-bottom: 8px; }
.model-large img { display: block; max-width: 100%; max-height: 77vh; object-fit: contain; }
@media (max-width: 1000px) { .model-live { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 760px) {
  .model-grid, .model-results { grid-template-columns: minmax(0, 1fr); }
  .model-list { max-height: 180px; }
}
</style>

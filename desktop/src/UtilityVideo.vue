<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { api, basename, mediaUrl } from './bridge.js'
import LucianField from './LucianField.vue'
import LucianFileDrop from './LucianFileDrop.vue'
import LucianProgress from './LucianProgress.vue'
import LucianSegmented from './LucianSegmented.vue'
import VideoTimeline from './VideoTimeline.vue'
import { preferences, runTask, savePreferences, videoOptions as options, videoTask as task, videoWorkspace as queue } from './utilityState.js'

const props = defineProps({ project: Object })
const extensions = [
  'mp4', 'm4v', 'mov', 'mkv', 'webm', 'avi', 'wmv', 'flv', 'mpeg', 'mpg', 'ts', 'm2ts',
  'mts', 'vob', '3gp', '3g2', 'asf', 'ogv', 'rm', 'rmvb', 'f4v', 'mxf', 'dv',
]
const labels = {
  ready: '待处理', pending: '排队中', running: '正在截帧',
  done: '已完成', failed: '失败', cancelled: '已取消',
}
const samplingModes = [{ value: 'seconds', label: '按时间' }, { value: 'frames', label: '按帧数' }]
const imageFormats = [{ value: 'jpg', label: 'JPG' }, { value: 'png', label: 'PNG' }]
const selected = computed(() => queue.rows.find((row) => row.source === queue.selected))
const retryable = computed(() => queue.rows.filter((row) => ['failed', 'cancelled'].includes(row.status)))
const totalFrames = computed(() => queue.rows.reduce((total, row) => total + row.frames, 0))
const busy = computed(() => Boolean(task.controller))
const preview = reactive({ still: false, image: '', duration: 0, chapters: [], seconds: 0, error: '', loading: false, playbackFailed: false })
const player = ref(null)
const dragged = ref(false)
let previewController
let dragDepth = 0

function displayTime(seconds) {
  const all = Math.max(0, Math.floor(seconds || 0))
  const parts = [Math.floor(all / 60) % 60, all % 60].map((value) => String(value).padStart(2, '0'))
  if (all >= 3600) parts.unshift(String(Math.floor(all / 3600)))
  return parts.join(':')
}

async function stillAt(seconds = 0) {
  if (!selected.value) return
  previewController?.abort()
  const controller = previewController = new AbortController()
  Object.assign(preview, { still: true, loading: true, seconds, error: '' })
  try {
    const result = await api.run('video.preview', { path: selected.value.source, seconds }, { signal: controller.signal })
    if (controller.signal.aborted) return
    Object.assign(preview, {
      image: 'data:image/jpeg;base64,' + result.image,
      duration: result.duration || 0,
      chapters: result.chapters,
    })
  } catch (error) {
    if (!controller.signal.aborted) preview.error = error.message
  } finally {
    if (previewController === controller) preview.loading = false
  }
}

watch(() => queue.selected, () => {
  previewController?.abort()
  Object.assign(preview, { still: false, image: '', duration: 0, chapters: [], seconds: 0, error: '', loading: false, playbackFailed: false })
})
onBeforeUnmount(() => previewController?.abort())

function onPlaybackError() {
  preview.playbackFailed = true
  stillAt()
}

function backToPlayback() {
  previewController?.abort()
  Object.assign(preview, { still: false, error: '' })
}

function setPlaybackTime(event) {
  if (preview.seconds > 0) event.target.currentTime = preview.seconds
}

function reportError(error) {
  task.message = ''
  task.error = error.message || String(error)
}

async function addPaths(kind) {
  try {
    const paths = await api.pick({
      kind,
      multiple: true,
      title: kind === 'file' ? '选择视频文件' : '选择视频目录',
      ...(kind === 'file' ? { filters: [{ name: '视频', extensions }] } : {}),
    })
    await importPaths(paths)
  } catch (error) {
    reportError(error)
  }
}

async function importPaths(paths) {
  if (!paths.length || busy.value) return
  const result = await runTask(task, 'video.scan', {
    paths, existing: queue.rows.map((row) => row.source),
  }, '正在查找视频文件…')
  if (!result) return
  queue.rows.push(...result.paths.map((source) => ({ source, status: 'ready', frames: 0 })))
  if (!selected.value && result.paths.length) queue.selected = result.paths[0]
  const added = result.paths.length ? `已添加 ${result.paths.length} 个视频` : '没有找到可添加的新视频。'
  task.message = added + (result.inaccessible ? ` · ${result.inaccessible} 处无法读取` : '')
}

function enterDropZone(event) {
  if (!event.dataTransfer.types.includes('Files')) return
  dragDepth++
  dragged.value = !busy.value
}

function leaveDropZone() {
  dragDepth = Math.max(0, dragDepth - 1)
  if (!dragDepth) dragged.value = false
}

async function acceptDrop(event) {
  await importDroppedFiles(event.dataTransfer.files)
}

async function importDroppedFiles(files) {
  dragDepth = 0
  dragged.value = false
  if (busy.value || !files.length) return
  try {
    await importPaths(await api.dropPaths(files))
  } catch (error) {
    reportError(error)
  }
}

function removeSelected() {
  const index = queue.rows.findIndex((item) => item.source === queue.selected)
  if (index === -1) return
  queue.rows.splice(index, 1)
  queue.selected = queue.rows[Math.min(index, queue.rows.length - 1)]?.source || ''
}

function clearQueue() {
  queue.rows = []
  queue.selected = ''
  task.message = ''
  task.error = ''
}

async function chooseOutput() {
  const [directory] = await api.pick({
    kind: 'directory', title: '选择截帧输出目录',
    defaultPath: preferences.videoDirectory || props.project?.root || props.project?.source,
  })
  if (directory) savePreferences({ videoDirectory: directory })
  return directory
}

async function showOutput(path) {
  try {
    await api.reveal(path)
  } catch (error) {
    reportError(error)
  }
}

function updateRow(result) {
  const index = queue.rows.findIndex((row) => row.source === result.source)
  if (index !== -1) queue.rows[index] = result
}

async function extract(rows) {
  try {
    const directory = preferences.videoDirectory || await chooseOutput()
    if (!directory || !rows.length || busy.value) return
    const edge = options.max_edge.trim()
    const interval = options.intervals[options.mode].trim()
    if (!interval) throw new Error('请输入采样间隔。')
    if (edge && (!/^\d{1,5}$/.test(edge) || Number(edge) < 1 || Number(edge) > 16384)) {
      throw new Error('长边上限请输入 1 到 16384 之间的整数，或留空。')
    }
    const previous = rows.slice()
    for (const row of previous) updateRow({ source: row.source, status: 'pending', frames: 0 })
    const result = await runTask(task, 'video.export', {
      paths: previous.map((row) => row.source),
      directory,
      options: {
        mode: options.mode, interval, image_format: options.image_format,
        layout: preferences.videoLayout, max_edge: edge ? Number(edge) : null, workers: options.workers,
      },
    }, '正在准备截帧…', (event) => {
      if (event.kind === 'video') updateRow(event.video)
    })
    if (result) {
      result.videos.forEach(updateRow)
      task.message = result.summary
    } else {
      for (const row of previous) {
        const current = queue.rows.find((item) => item.source === row.source)
        if (['pending', 'running'].includes(current?.status)) updateRow(row)
      }
    }
  } catch (error) {
    reportError(error)
  }
}
</script>

<template>
  <div class="tool-layout utility-layout">
    <section class="panel utility-card video-queue" :data-dragged="dragged" @dragenter="enterDropZone" @dragleave="leaveDropZone" @dragover.prevent @drop.prevent="acceptDrop">
      <header class="utility-card-head">
        <div class="utility-heading">
          <h2>视频队列</h2>
          <p v-if="queue.rows.length" class="muted">{{ queue.rows.length }} 个视频<span v-if="totalFrames"> · {{ totalFrames.toLocaleString() }} 张已导出</span></p>
        </div>
        <div class="utility-actions">
          <button class="button" :disabled="busy" @click="addPaths('directory')">导入目录</button>
          <button v-if="queue.rows.length" class="button primary" :disabled="busy" @click="addPaths('file')">添加视频</button>
        </div>
      </header>

      <LucianFileDrop v-if="!queue.rows.length" full-width :disabled="busy" :busy="busy"
        :progress="task.total ? task.done / task.total : undefined" title="添加视频"
        description="点击选择视频，或拖入视频文件或目录。"
        @pick="addPaths('file')" @drop="importDroppedFiles" />
      <template v-else>
        <div class="utility-table-wrap">
          <table class="utility-table">
            <thead><tr><th scope="col">视频</th><th scope="col">状态</th><th scope="col">已导出</th></tr></thead>
            <tbody>
              <tr v-for="row in queue.rows" :key="row.source" :data-selected="queue.selected === row.source">
                <td><button class="utility-row-button" :title="row.source" :aria-pressed="queue.selected === row.source" @click="queue.selected = row.source">{{ basename(row.source) }}</button></td>
                <td><span class="utility-status" :data-status="row.status">{{ labels[row.status] }}</span></td>
                <td class="mono">{{ row.frames ? row.frames.toLocaleString() : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="utility-actions video-queue-actions">
          <button class="button" :disabled="busy || !selected" @click="removeSelected">移除所选</button>
          <button class="button" :disabled="busy" @click="clearQueue">清空队列</button>
        </div>
      </template>

      <div v-if="selected" class="video-preview">
        <div class="utility-card-head video-preview-head">
          <strong>视频预览</strong>
          <button v-if="!preview.still" class="button" @click="stillAt(player?.currentTime || 0)">查看单帧</button>
          <button v-else-if="!preview.playbackFailed" class="button" @click="backToPlayback">返回播放</button>
          <button v-if="selected.output" class="button" @click="showOutput(selected.output)">打开此视频的输出目录</button>
        </div>
        <div class="video-display">
          <video v-if="!preview.still" :key="selected.source" ref="player" :src="mediaUrl(selected.source)" preload="metadata" controls playsinline @loadedmetadata="setPlaybackTime" @error="onPlaybackError" />
          <img v-else-if="preview.image" :src="preview.image" :alt="`视频在 ${displayTime(preview.seconds)} 的画面`">
          <span v-else class="muted">{{ preview.loading ? '正在读取画面…' : '暂无可用预览' }}</span>
        </div>
        <div v-if="preview.still && preview.duration > 0" class="video-timeline">
          <VideoTimeline :value="preview.seconds" :max="Math.max(0, preview.duration - .25)" :duration="preview.duration" @seek="stillAt" />
          <select v-if="preview.chapters.length" class="field" aria-label="跳转至章节" @change="stillAt(Number($event.target.value))">
            <option disabled selected value="">跳转至章节</option>
            <option v-for="chapter in preview.chapters" :key="chapter.seconds" :value="chapter.seconds">{{ chapter.title }}</option>
          </select>
        </div>
        <p v-if="selected.error || preview.error" class="utility-error">{{ selected.error || preview.error }}</p>
      </div>
    </section>

    <aside class="tool-sidebar utility-sidebar">
      <section class="panel utility-card">
        <div class="utility-heading"><h2>截帧设置</h2></div>
        <div class="utility-form">
          <div class="utility-form-grid">
            <div class="video-choice">
              <p>采样方式</p>
              <LucianSegmented v-model="options.mode" label="采样方式" :options="samplingModes" :disabled="busy" />
            </div>
            <div class="video-choice">
              <p>图片格式</p>
              <LucianSegmented v-model="options.image_format" label="图片格式" :options="imageFormats" :disabled="busy" />
            </div>
            <LucianField v-model="options.intervals[options.mode]" :label="options.mode === 'seconds' ? '间隔（秒）' : '间隔（帧）'"
              :inputmode="options.mode === 'seconds' ? 'decimal' : 'numeric'" :disabled="busy" />
            <LucianField v-model="options.max_edge" label="长边上限" inputmode="numeric" placeholder="原始尺寸" :disabled="busy" />
          </div>
          <label>并发视频数<select v-model.number="options.workers" class="field" :disabled="busy"><option v-for="n in 4" :key="n" :value="n">{{ n }}</option></select></label>
          <label>保存方式<select :value="preferences.videoLayout" class="field" :disabled="busy" @change="savePreferences({ videoLayout: $event.target.value })"><option value="per_video">每个视频一个文件夹</option><option value="flat">所有画面存入同一文件夹</option></select></label>
          <div class="utility-path">
            <LucianField :model-value="preferences.videoDirectory" label="输出目录" readonly placeholder="选择输出目录" />
            <button type="button" class="button" :disabled="busy" aria-label="选择输出目录" @click="chooseOutput().catch(reportError)">选择</button>
          </div>
        </div>
        <div class="utility-actions video-run">
          <button v-if="busy" class="button" :disabled="task.controller.signal.aborted" @click="task.controller.abort()">取消</button>
          <button v-else class="button primary" :disabled="!queue.rows.length" @click="extract(queue.rows)">开始截帧</button>
          <button v-if="retryable.length" class="button" :disabled="busy" @click="extract(retryable)">重试 {{ retryable.length }} 项</button>
          <button v-if="preferences.videoDirectory && !busy" class="button" @click="showOutput(preferences.videoDirectory)">打开输出目录</button>
        </div>
        <LucianProgress v-if="busy" :value="task.total ? task.done : undefined" :max="task.total || 100" aria-label="视频处理进度" />
        <p v-if="task.error || task.message" role="status" :class="task.error ? 'utility-error' : 'muted'">{{ task.error || task.message }}</p>
      </section>
    </aside>
  </div>
</template>

<style scoped>
.video-queue[data-dragged="true"] { outline: 1px solid var(--utility-accent); outline-offset: -1px; }
.video-queue-actions { justify-content: flex-end; }
.video-preview { border-top: 1px solid var(--utility-line); padding-top: 14px; display: grid; gap: 10px; }
.video-preview-head { justify-content: flex-start; }
.video-preview-head strong { margin-right: auto; }
.video-display { min-height: 180px; height: clamp(180px, 30vh, 360px); background: #0a0e14; border-radius: 9px; display: grid; place-items: center; overflow: hidden; }
.video-display video, .video-display img { width: 100%; height: 100%; min-height: 0; object-fit: contain; }
.video-display > .muted { color: #a8b2bd; }
.video-timeline { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 12px; }
.video-timeline select { width: auto; max-width: 160px; }
.video-choice { display: grid; align-content: start; gap: 6px; min-width: 0; }
.utility-path > .button { align-self: center; }
@media (max-width: 600px) { .utility-card .utility-form-grid { grid-template-columns: 1fr; } }
</style>

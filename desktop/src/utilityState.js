import { reactive, shallowRef } from 'vue'
import { api } from './bridge.js'

const storageKey = 'boxlens.utility-preferences'
const defaults = {
  version: '',
  modelRepository: '',
  modelDirectory: '',
  includePrereleases: false,
  videoDirectory: '',
  videoLayout: 'per_video',
  receipts: {},
}

let stored = {}
try {
  stored = JSON.parse(localStorage.getItem(storageKey) || '{}') || {}
} catch {
  // A malformed preference file must not prevent the tools from loading.
}
delete stored.updateRepository

export const preferences = reactive({ ...defaults, ...stored })
let loading

export function loadPreferences() {
  loading ??= api.run('settings.defaults', {}).then((legacy) => {
    Object.assign(preferences, legacy, stored, { version: legacy.version })
    preferences.receipts = { ...legacy.receipts, ...stored.receipts }
  }).catch(() => {
    loading = null
  })
  return loading
}

export function savePreferences(patch) {
  Object.assign(stored, patch)
  Object.assign(preferences, patch)
  localStorage.setItem(storageKey, JSON.stringify(stored))
}

export const videoWorkspace = reactive({ rows: [], selected: '' })
export const videoTask = createTask()
export const videoOptions = reactive({
  mode: 'seconds', intervals: { seconds: '1', frames: '30' },
  image_format: 'jpg', max_edge: '', workers: 2,
})
export const modelCatalog = reactive({ repository: '', models: [], selectedKey: '', search: '', format: 'all', fetched: false })
export const catalogTask = createTask()
export const diagnostics = reactive({ checks: [], chosen: '' })
export const diagnosticsTask = createTask()
export const updateTask = createTask()
export const updateRelease = shallowRef(null)

export async function checkForUpdates() {
  if (updateTask.controller) return
  updateRelease.value = null
  const pending = runTask(updateTask, 'settings.update', {
    includePrereleases: preferences.includePrereleases === true,
  }, '正在检查 GitHub Releases…')
  const signal = updateTask.controller.signal
  const reply = await pending
  if (signal.aborted) {
    updateTask.message = '已取消。'
    return
  }
  if (!reply) return
  const release = reply.update
  if (!release?.tag || !release.url || typeof release.newer !== 'boolean') {
    updateTask.error = 'GitHub 发行版本信息不完整。'
    return
  }
  updateRelease.value = release
  updateTask.message = release.newer
    ? `发现新版本 ${release.tag}。`
    : `当前版本无需更新。此通道最新版本为 ${release.tag}。`
}

export function createTask() {
  return reactive({ controller: null, message: '', error: '', done: 0, total: 0 })
}

export async function runTask(task, action, args, starting, onProgress) {
  const controller = new AbortController()
  Object.assign(task, { controller, message: starting, error: '', done: 0, total: 0 })
  try {
    return await api.run(action, args, {
      signal: controller.signal,
      progress(event) {
        if (event.message) task.message = event.message
        if (event.done !== undefined) task.done = event.done
        if (event.total !== undefined) task.total = event.total
        onProgress?.(event)
      },
    })
  } catch (error) {
    if (controller.signal.aborted || error.name === 'AbortError') {
      task.message = '已取消。'
    } else {
      task.error = error.message || String(error)
    }
    return null
  } finally {
    task.controller = null
  }
}

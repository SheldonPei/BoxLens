import { reactive } from 'vue'

const pending = new Map()
const native = window.boxlens
export const activity = reactive([])

const titles = {
  'dataset.open': '打开数据集', 'dataset.create': '创建数据集', 'dataset.refresh': '扫描数据集',
  'dataset.save': '保存标注', 'dataset.similar': '检查相似图片', 'dataset.batchApply': '应用批量操作',
  'dataset.restore': '恢复标签', 'dataset.splitCheck': '检查跨集重复', 'dataset.splitExport': '导出数据集',
  'video.scan': '导入视频', 'video.export': '导出视频帧', 'environment.check': '检查运行环境',
  'models.download': '下载模型', 'model.recognize': '模型识别', 'model.evaluate': '测试集评估',
  'model.train': '模型训练', 'model.trainingResume': '继续训练', 'model.trainingExport': '导出 ONNX',
  'model.aiPredict': '生成 AI 标注', 'model.aiApply': '写入 AI 标注', 'model.evaluationExport': '导出评估',
}

native?.onProgress((id, payload) => {
  const task = pending.get(id)
  if (task) {
    if (task.entry) {
      if (typeof payload.message === 'string') task.entry.detail = payload.message
      if (Number.isFinite(payload.done)) task.entry.done = payload.done
      if (Number.isFinite(payload.total)) task.entry.total = payload.total
    }
    task.progress?.(payload)
  }
})

function connection() {
  if (!native) throw new Error('请在 BoxLens 桌面窗口中使用本地功能。')
  return native
}

export const basename = (file = '') => String(file ?? '').replace(/[\\/]+$/, '').split(/[\\/]/).pop()
export const mediaUrl = (file) => file ? `boxlens-media://local/${encodeURIComponent(file)}` : ''

export const api = {
  async run(action, args = {}, { signal, progress } = {}) {
    const local = connection()
    if (signal?.aborted) throw new DOMException('任务已取消。', 'AbortError')
    const id = globalThis.crypto.randomUUID()
    let entry
    if (titles[action]) {
      activity.unshift({ id, title: titles[action], status: 'running', detail: '', done: 0, total: 0 })
      entry = activity[0]
      if (activity.length > 50) {
        const past = activity.findLastIndex((item) => item.status !== 'running')
        if (past >= 0) activity.splice(past, 1)
      }
    }
    pending.set(id, { progress, entry })
    const cancel = () => local.cancel(id)
    signal?.addEventListener('abort', cancel, { once: true })
    try {
      const reply = await local.request(id, action, JSON.parse(JSON.stringify(args)))
      if (reply.cancelled) throw new DOMException(reply.error, 'AbortError')
      if (reply.error) throw new Error(reply.error)
      if (entry) entry.status = 'done'
      return reply.result
    } catch (error) {
      if (entry) {
        entry.status = error.name === 'AbortError' ? 'cancelled' : 'error'
        entry.detail = error.message
      }
      throw error
    } finally {
      pending.delete(id)
      signal?.removeEventListener('abort', cancel)
    }
  },
  cancel: (id) => connection().cancel(id),
  pick: (options) => connection().pick(JSON.parse(JSON.stringify(options))),
  reveal: (file) => connection().reveal(file),
  openExternal: (url) => connection().openExternal(url),
  theme: (dark, color) => native?.theme(dark, color),
  initialPath: () => native?.initialPath(),
  onOpen: (callback) => native?.onOpen(callback),
  demo: () => connection().demo(),
  dropPaths: (files) => connection().dropPaths(Array.from(files)),
}

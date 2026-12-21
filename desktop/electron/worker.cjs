const { spawn } = require('node:child_process')
const { existsSync } = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')

class Worker {
  constructor(app, root, report) {
    this.root = root
    this.app = app
    this.report = report
    this.pending = new Map()
  }

  start() {
    if (this.process) return this.process
    const packaged = this.app.isPackaged
    const venv = process.platform === 'win32'
      ? path.join(this.root, '.venv', 'Scripts', 'python.exe')
      : path.join(this.root, '.venv', 'bin', 'python')
    const exe = packaged
      ? path.join(process.resourcesPath, 'boxlens-worker', process.platform === 'win32' ? 'boxlens-worker.exe' : 'boxlens-worker')
      : process.env.BOXLENS_PYTHON || (existsSync(venv) ? venv : 'python')
    this.lastError = ''
    const processRoot = packaged ? this.app.getPath('userData') : this.root
    const child = spawn(exe, packaged ? [] : ['-u', '-m', 'boxlens.desktop'], {
      cwd: processRoot,
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, PYTHONUTF8: '1', PYTHONUNBUFFERED: '1', MPLBACKEND: 'Agg' },
    })
    this.process = child
    child.stderr.setEncoding('utf8')
    child.stderr.on('data', (chunk) => {
      this.lastError = (this.lastError + chunk).slice(-3000)
      console.error(chunk.trimEnd())
    })
    createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', (line) => this.read(line))
    child.on('error', (error) => this.disconnect(child, error.message))
    child.on('exit', (code) => this.disconnect(child, this.lastError.trim() || `Python 进程退出（${code ?? '信号'}）。`))
    child.stdin.on('error', (error) => this.disconnect(child, error.message))
    return child
  }

  read(line) {
    let message
    try {
      message = JSON.parse(line)
    } catch {
      console.error('Unexpected BoxLens worker output:', line.slice(0, 200))
      return
    }
    const task = this.pending.get(message.id)
    if (!task) return
    if (Object.hasOwn(message, 'event')) {
      this.report(task.sender, message.id, message.event)
      return
    }
    this.pending.delete(message.id)
    task.resolve(message)
  }

  disconnect(child, error) {
    if (this.process !== child) return
    this.process = null
    for (const task of this.pending.values()) task.resolve({ error })
    this.pending.clear()
  }

  request(sender, id, action, args) {
    if (this.pending.has(id)) return { error: '重复的任务编号。' }
    const child = this.start()
    return new Promise((resolve) => {
      this.pending.set(id, { sender, resolve })
      child.stdin.write(JSON.stringify({ id, action, args }) + '\n')
    })
  }

  cancel(sender, id) {
    if (this.pending.get(id)?.sender === sender) {
      this.process?.stdin.write(JSON.stringify({ id, cancel: true }) + '\n')
    }
  }

  async stop() {
    const child = this.process
    if (!child) return
    await new Promise((resolve) => {
      const timer = setTimeout(() => {
        if (process.platform === 'win32' && child.pid) {
          const cleanup = spawn('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
          cleanup.on('error', () => child.kill())
        } else child.kill()
        resolve()
      }, 4000)
      child.once('exit', () => {
        clearTimeout(timer)
        resolve()
      })
      child.stdin.end()
    })
  }
}

module.exports = { Worker }

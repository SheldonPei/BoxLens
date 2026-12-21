const {
  app, BrowserWindow, dialog, ipcMain, nativeTheme, net, protocol, shell,
} = require('electron')
const { constants } = require('node:fs')
const { cp, mkdir, stat } = require('node:fs/promises')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { Worker } = require('./worker.cjs')

const desktop = path.resolve(__dirname, '..')
const root = path.dirname(desktop)
const devUrl = !app.isPackaged ? process.env.BOXLENS_DEV_URL : undefined
const renderer = path.join(desktop, 'renderer', 'index.html')
const controlColors = {
  dark: { color: '#2C2F32', symbolColor: '#C5C8CD', height: 40 },
  light: { color: '#DBDEE1', symbolColor: '#434750', height: 40 },
}
const mediaPaths = new Set()
const mediaSuffixes = new Set(['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.mp4', '.webm', '.mkv', '.mov', '.avi', '.m4v', '.mpeg', '.mpg', '.wmv', '.ts', '.flv', '.m2ts', '.mts', '.3gp', '.ogv'])
let window
let demoCopy
let closing = false

function inputPath(argv, cwd) {
  const args = argv.slice(app.isPackaged ? 1 : 2)
  const value = args.find((argument) => argument && !argument.startsWith('-'))
  return value ? path.resolve(cwd, value) : null
}

let initialPath = inputPath(process.argv, process.cwd())
const worker = new Worker(app, root, (sender, id, event) => {
  if (!sender.isDestroyed()) {
    registerMedia(event)
    sender.send('boxlens:progress', id, event)
  }
})

protocol.registerSchemesAsPrivileged([
  { scheme: 'boxlens-media', privileges: { standard: true, secure: true, stream: true, supportFetchAPI: true } },
])

function registerMedia(value) {
  if (typeof value === 'string' && path.isAbsolute(value) && mediaSuffixes.has(path.extname(value).toLowerCase())) {
    mediaPaths.add(path.normalize(value))
  } else if (value && typeof value === 'object') {
    for (const item of Object.values(value)) registerMedia(item)
  }
}

function managedSender(event) {
  const frame = event.senderFrame
  const expected = devUrl ? new URL(devUrl).origin : pathToFileURL(renderer).href
  const url = frame?.url
  if (event.sender !== window?.webContents || frame?.parent || !url ||
      (devUrl ? new URL(url).origin !== expected : url !== expected)) {
    throw new Error('无法验证工作台窗口。')
  }
}

function handle(channel, callback) {
  ipcMain.handle(`boxlens:${channel}`, (event, ...args) => {
    managedSender(event)
    return callback(event, ...args)
  })
}

function createWindow() {
  const controls = nativeTheme.shouldUseDarkColors ? controlColors.dark : controlColors.light
  window = new BrowserWindow({
    width: 1410,
    height: 915,
    minWidth: 980,
    minHeight: 640,
    show: false,
    title: 'BoxLens · 框镜',
    icon: path.join(__dirname, 'boxlens.ico'),
    titleBarStyle: 'hidden',
    titleBarOverlay: controls,
    backgroundColor: controls.color,
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
    },
  })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', (event) => event.preventDefault())
  window.webContents.on('will-prevent-unload', (event) => {
    const discard = dialog.showMessageBoxSync(window, {
      type: 'warning', title: '未保存的标注', message: '关闭工作台并放弃未保存的标注？',
      buttons: ['继续编辑', '放弃并关闭'], defaultId: 0, cancelId: 0,
    })
    if (discard === 1) event.preventDefault()
  })
  window.webContents.session.setPermissionRequestHandler((_sender, _permission, callback) => callback(false))
  window.once('ready-to-show', () => window?.show())
  window.on('closed', () => { window = null })
  if (devUrl) window.loadURL(devUrl)
  else window.loadFile(renderer)
}

function wire() {
  protocol.handle('boxlens-media', async (request) => {
    let file
    try {
      const url = new URL(request.url)
      if (url.hostname !== 'local' || request.method !== 'GET') return new Response(null, { status: 404 })
      file = path.normalize(decodeURIComponent(url.pathname.slice(1)))
      if (!mediaPaths.has(file) || !(await stat(file)).isFile()) return new Response(null, { status: 404 })
      return await net.fetch(pathToFileURL(file).href, { headers: request.headers, bypassCustomProtocolHandlers: true })
    } catch {
      return new Response(null, { status: 404 })
    }
  })
  handle('run', async (event, id, action, args) => {
    if (typeof id !== 'string' || !/^[\w.-]{1,80}$/.test(id) || typeof action !== 'string' ||
        !/^(?:dataset|model|video|environment|models|settings|system)\.[a-z][\w]*$/i.test(action) ||
        !args || typeof args !== 'object' || Array.isArray(args)) return { error: '无效的工作台请求。' }
    const response = await worker.request(event.sender, id, action, args)
    registerMedia(response.result)
    return response
  })
  ipcMain.on('boxlens:cancel', (event, id) => {
    try {
      managedSender(event)
      worker.cancel(event.sender, id)
    } catch { /* Ignore IPC from a destroyed or untrusted frame. */ }
  })
  handle('pick', async (_event, { kind = 'file', title, defaultPath, multiple = false, filters } = {}) => {
    if (kind === 'save') {
      const response = await dialog.showSaveDialog(window, { title, defaultPath, filters })
      return response.canceled ? [] : [response.filePath]
    }
    const properties = [kind === 'directory' ? 'openDirectory' : 'openFile']
    if (multiple) properties.push('multiSelections')
    const response = await dialog.showOpenDialog(window, { title, defaultPath, properties, filters })
    const files = response.canceled ? [] : response.filePaths
    registerMedia(files)
    return files
  })
  handle('drop', (_event, files) => {
    const paths = files.filter((file) => typeof file === 'string' && path.isAbsolute(file))
    registerMedia(paths)
    return paths
  })
  handle('initial-path', () => {
    const value = initialPath
    initialPath = null
    return value
  })
  handle('demo', async () => {
    const source = app.isPackaged ? path.join(process.resourcesPath, 'demo') : path.join(desktop, 'demo')
    const workspace = path.join(app.getPath('userData'), 'examples', '齿轮检测')
    demoCopy ??= (async () => {
      await mkdir(workspace, { recursive: true })
      await cp(source, workspace, { recursive: true, force: false, mode: constants.COPYFILE_EXCL })
      return workspace
    })().catch((error) => {
      demoCopy = null
      throw error
    })
    return demoCopy
  })
  handle('reveal', async (_event, file) => {
    if (typeof file !== 'string' || !path.isAbsolute(file)) return
    const info = await stat(file)
    if (info.isDirectory()) {
      const error = await shell.openPath(file)
      if (error) throw new Error(error)
    } else shell.showItemInFolder(file)
  })
  handle('external', (_event, value) => {
    const url = new URL(value)
    if (url.protocol === 'https:' && !url.username && !url.password) return shell.openExternal(url.href)
  })
  handle('theme', (_event, dark, color) => {
    if (process.platform === 'darwin') return
    const controls = dark === true ? controlColors.dark : controlColors.light
    const background = typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color) ? color : controls.color
    window.setTitleBarOverlay({ ...controls, color: background })
  })
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', (_event, argv, cwd) => {
    const next = inputPath(argv, cwd)
    if (!window) return
    if (window.isMinimized()) window.restore()
    window.focus()
    if (next) {
      if (window.webContents.isLoading()) initialPath = next
      else window.webContents.send('boxlens:open', next)
    }
  })
  app.whenReady().then(() => {
    wire()
    createWindow()
  })
  app.on('window-all-closed', () => app.quit())
  app.on('before-quit', (event) => {
    if (closing) return
    event.preventDefault()
    closing = true
    worker.stop().finally(() => app.quit())
  })
}

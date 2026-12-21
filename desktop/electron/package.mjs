import { access, cp, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { packager } from '@electron/packager'

const require = createRequire(import.meta.url)
const desktop = fileURLToPath(new URL('../', import.meta.url))
const root = path.dirname(path.resolve(desktop))
const [workerPath, outputPath] = process.argv.slice(2)
if (!workerPath || !outputPath) throw new Error('Usage: npm run package -- <worker folder> <output folder>')
const worker = path.resolve(workerPath)
const output = path.resolve(outputPath)
const build = path.join(root, 'build')
const executable = process.platform === 'win32' ? 'boxlens-worker.exe' : 'boxlens-worker'
await access(path.join(worker, executable))
await mkdir(build, { recursive: true })
const stage = await mkdtemp(path.join(build, 'desktop-app-'))
try {
  await mkdir(path.join(stage, 'electron'))
  for (const file of ['main.cjs', 'preload.cjs', 'worker.cjs', 'boxlens.ico']) {
    await cp(path.join(desktop, 'electron', file), path.join(stage, 'electron', file))
  }
  await cp(path.join(desktop, 'renderer'), path.join(stage, 'renderer'), { recursive: true })
  const { name, productName, version, description, author, license, main } = JSON.parse(await readFile(path.join(desktop, 'package.json'), 'utf8'))
  await writeFile(path.join(stage, 'package.json'), JSON.stringify({ name, productName, version, description, author, license, main }))
  const paths = await packager({
    asar: true,
    dir: stage,
    out: output,
    name: productName,
    overwrite: true,
    prune: false,
    appVersion: version,
    electronVersion: require('electron/package.json').version,
    electronZipDir: process.env.BOXLENS_ELECTRON_ZIP_DIR,
    icon: process.platform === 'win32' ? path.join(desktop, 'electron', 'boxlens.ico') : undefined,
    extraResource: [worker, path.join(desktop, 'demo'), path.join(root, 'LICENSE')],
  })
  for (const packagedPath of paths) console.log(packagedPath)
} finally {
  await rm(stage, { recursive: true, force: true })
}

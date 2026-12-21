import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const require = createRequire(import.meta.url)
const desktop = fileURLToPath(new URL('../', import.meta.url))
const server = await createServer({ server: { host: '127.0.0.1' } })
await server.listen()
const child = spawn(process.execPath, [require.resolve('electron/cli.js'), desktop, ...process.argv.slice(2)], {
  env: { ...process.env, BOXLENS_DEV_URL: server.resolvedUrls.local[0] },
  stdio: 'inherit',
})

child.once('error', async (error) => {
  console.error(error)
  process.exitCode = 1
  await server.close()
})
child.once('exit', async (code) => {
  process.exitCode = code ?? 0
  await server.close()
})
process.on('SIGINT', () => child.kill())
process.on('SIGTERM', () => child.kill())

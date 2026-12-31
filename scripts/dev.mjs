// Runs Vite with live reload and Electron pointed at it.
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import path from 'node:path'
import { root } from './python.mjs'

const url = 'http://localhost:5173'
const vite = spawn(process.execPath, [path.join(root, 'frontend/node_modules/vite/bin/vite.js'), '--port', '5173', '--strictPort'],
  { cwd: path.join(root, 'frontend'), stdio: 'inherit' })
vite.on('exit', (code) => process.exit(code ?? 1))
for (let i = 0; i < 100; i++) {
  if (await fetch(url).then((r) => r.ok, () => false)) break
  await new Promise((resolve) => setTimeout(resolve, 150))
}
const electron = createRequire(import.meta.url)('electron')
spawn(electron, ['.'], { cwd: root, stdio: 'inherit', env: { ...process.env, SUZARIS_DEV_URL: url } })
  .on('exit', () => vite.kill())

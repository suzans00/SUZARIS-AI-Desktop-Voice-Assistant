// Runs the project's own Python with the given arguments.
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const python = process.env.SUZARIS_PYTHON ??
  path.join(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python')

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  if (!existsSync(python)) {
    console.error('The Python environment is missing. Run "npm run setup" first.')
    process.exit(1)
  }
  process.exit(spawnSync(python, process.argv.slice(2), { stdio: 'inherit', cwd: root }).status ?? 1)
}

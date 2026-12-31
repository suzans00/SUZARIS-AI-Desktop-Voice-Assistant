// Creates the Python environment and installs every dependency.
import { execFileSync, execSync } from 'node:child_process'
import { copyFileSync, existsSync } from 'node:fs'
import path from 'node:path'
import { python, root } from './python.mjs'

function findPython() {
  const choices = process.platform === 'win32'
    ? [['py', '-3.13'], ['py', '-3.12'], ['py', '-3.11'], ['python']] : [['python3'], ['python']]
  for (const [command, ...args] of choices) {
    try {
      const version = execFileSync(command, [...args, '-c', 'import sys; print("%d.%d" % sys.version_info[:2])'],
        { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim()
      if (['3.11', '3.12', '3.13'].includes(version)) return [command, ...args]
    } catch { /* Try the next one. */ }
  }
  console.error('Python 3.11, 3.12 or 3.13 is needed. Get it from https://www.python.org/downloads/ and run this again.')
  process.exit(1)
}

if (!existsSync(python)) {
  console.log('Creating the Python environment')
  const [command, ...args] = findPython()
  execFileSync(command, [...args, '-m', 'venv', path.join(root, '.venv')], { stdio: 'inherit' })
}
console.log('Installing Python packages')
execFileSync(python, ['-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements-dev.txt'], { stdio: 'inherit', cwd: root })
console.log('Installing interface packages')
execSync('npm --prefix frontend install', { stdio: 'inherit', cwd: root })
if (!existsSync(path.join(root, '.env'))) copyFileSync(path.join(root, '.env.example'), path.join(root, '.env'))
console.log('\nReady. Run "npm start". You can add your API key in Settings, or in the .env file.')

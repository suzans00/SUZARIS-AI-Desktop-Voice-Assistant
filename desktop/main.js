'use strict'
const { app, BrowserWindow, Menu, Notification, Tray, dialog, globalShortcut, ipcMain, nativeImage, net, protocol,
  safeStorage, session, shell } = require('electron')
const { spawn } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const { createServer } = require('node:net')
const path = require('node:path')
const { pathToFileURL } = require('node:url')

const ROOT = path.join(__dirname, '..')
const DEV_URL = app.isPackaged ? '' : process.env.SUZARIS_DEV_URL || ''
const ORIGIN = DEV_URL ? new URL(DEV_URL).origin : 'app://suzaris'
const UI = path.join(ROOT, 'frontend', 'dist')
const ICON = path.join(ROOT, 'assets', 'icon.png')
const KEY_NAMES = { anthropic: 'ANTHROPIC_API_KEY', gemini: 'GEMINI_API_KEY', openai_compatible: 'OPENAI_API_KEY' }
const DEFAULT_HOTKEY = 'Control+Shift+Space'
const POLICY = [
  "default-src 'none'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "font-src 'self'", "img-src 'self' data:",
  "media-src 'self' blob:", "worker-src 'self'", "connect-src 'self' ws://127.0.0.1:* data: blob:",
  "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join('; ')

let window = null
let tray = null
let backend = null
let ready = null // Resolves with { port, token } once the backend answers.
let quitting = false
let crashes = []

if (!app.requestSingleInstanceLock()) app.quit()
app.setAppUserModelId('com.suzaris.desktop')
protocol.registerSchemesAsPrivileged([{ scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } }])

// Saved state -------------------------------------------------------------------------
const file = (name) => path.join(app.getPath('userData'), name)
function readJson(name) {
  try {
    return JSON.parse(fs.readFileSync(file(name), 'utf8'))
  } catch {
    return {}
  }
}
function writeJson(name, value) {
  fs.mkdirSync(app.getPath('userData'), { recursive: true })
  fs.writeFileSync(`${file(name)}.tmp`, JSON.stringify(value), { mode: 0o600 })
  fs.renameSync(`${file(name)}.tmp`, file(name))
}

/** API keys, encrypted with the user's Windows account (DPAPI). */
async function savedKeys() {
  const out = {}
  for (const [provider, value] of Object.entries(readJson('keys.json'))) {
    try {
      if (KEY_NAMES[provider]) out[KEY_NAMES[provider]] = (await safeStorage.decryptStringAsync(Buffer.from(value, 'base64'))).result
    } catch { /* Saved by another account, so it can't be read. */ }
  }
  return out
}

// Backend process -----------------------------------------------------------------------
function backendCommand() {
  if (app.isPackaged) {
    const name = process.platform === 'win32' ? 'suzaris-backend.exe' : 'suzaris-backend'
    return [path.join(process.resourcesPath, 'backend', name), []]
  }
  const venv = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
  return [process.env.SUZARIS_PYTHON || path.join(ROOT, venv), [path.join(ROOT, 'backend', 'main.py')]]
}

const freePort = () => new Promise((resolve, reject) => {
  const probe = createServer().once('error', reject).listen(0, '127.0.0.1', () => {
    const { port } = probe.address()
    probe.close(() => resolve(port))
  })
})

const report = (state, message = '') => window?.webContents.send('backend', { state, message })

function startBackend() {
  ready = launchBackend()
  ready.then(() => report('ready'), (error) => {
    if (!quitting) report('failed', error.message)
  })
  return ready
}

async function launchBackend() {
  report('starting')
  const port = await freePort()
  const token = crypto.randomBytes(32).toString('hex')
  const [command, args] = backendCommand()
  if (!fs.existsSync(command)) {
    throw new Error(app.isPackaged ? 'Part of SUZARIS is missing. Reinstall the app.' : 'The Python environment is missing. Run “npm run setup” first.')
  }
  const keys = await savedKeys()
  const child = spawn(command, [...args, '--port', String(port), '--parent', String(process.pid)], {
    env: { ...process.env, ...keys, SUZARIS_TOKEN: token, PYTHONUTF8: '1' }, stdio: 'ignore', windowsHide: true,
  })
  backend = child
  let ended = false
  child.once('error', () => (ended = true))
  child.once('exit', () => {
    ended = true
    if (backend !== child || quitting) return
    backend = null
    crashes = [...crashes.filter((at) => Date.now() - at < 60_000), Date.now()]
    if (crashes.length <= 3) setTimeout(startBackend, 800)
    else report('failed', 'SUZARIS keeps stopping. Open the log folder from the tray icon.')
  })
  for (let attempt = 0; attempt < 240 && !ended; attempt++) {
    try {
      if ((await net.fetch(`http://127.0.0.1:${port}/health`)).ok) return { port, token }
    } catch { /* Not listening yet. */ }
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error(ended ? 'SUZARIS couldn’t start. Trying again.' : 'SUZARIS is taking too long to start.')
}

function stopBackend() {
  const child = backend
  backend = null
  child?.kill()
}

// Window ----------------------------------------------------------------------------------
const colors = (dark) => ({ color: dark ? '#130f0c' : '#f6f0e4', symbolColor: dark ? '#f4ebdc' : '#17120e', height: 55 })

function createWindow() {
  const dark = readJson('desktop.json').dark === true
  window = new BrowserWindow({
    width: 1280, height: 820, minWidth: 1060, minHeight: 680, show: false, backgroundColor: colors(dark).color, icon: ICON,
    title: 'SUZARIS', titleBarStyle: 'hidden', titleBarOverlay: colors(dark),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, nodeIntegration: false,
      webSecurity: true, spellcheck: false, devTools: !app.isPackaged, backgroundThrottling: false,
      autoplayPolicy: 'no-user-gesture-required',
    },
  })
  window.once('ready-to-show', () => {
    if (!process.argv.includes('--hidden')) window.show()
  })
  window.on('close', (event) => {
    if (quitting) return
    event.preventDefault()
    window.hide()
    const state = readJson('desktop.json')
    if (!state.trayExplained) {
      notify('SUZARIS is still running', 'Say “Hey SUZARIS” or use the tray icon. Right-click it to quit.')
      writeJson('desktop.json', { ...state, trayExplained: true })
    }
  })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', (event) => event.preventDefault())
  window.webContents.on('will-attach-webview', (event) => event.preventDefault())
  void window.loadURL(DEV_URL || `${ORIGIN}/index.html`)
}

function showWindow() {
  if (!window) return
  if (window.isMinimized()) window.restore()
  window.show()
  window.focus()
}

function notify(title, body) {
  if (!Notification.isSupported()) return
  const note = new Notification({ title: String(title).slice(0, 100), body: String(body).slice(0, 300), icon: ICON })
  note.on('click', showWindow)
  note.show()
}

function createTray() {
  tray = new Tray(nativeImage.createFromPath(ICON).resize({ width: 20, height: 20 }))
  tray.setToolTip('SUZARIS')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Open SUZARIS', click: showWindow },
    { label: 'Talk', click: () => activate() },
    { type: 'separator' },
    { label: 'Open log folder', click: openLogs },
    { label: 'Quit', click: () => app.quit() },
  ]))
  tray.on('click', showWindow)
}

function activate() {
  showWindow()
  window?.webContents.send('activate')
}

function setHotkey(hotkey) {
  if (typeof hotkey !== 'string' || !/^((Control|Alt|Shift|Super)\+)*([A-Z0-9]|F\d{1,2}|Space)$/.test(hotkey)) return false
  const old = readJson('desktop.json').hotkey || DEFAULT_HOTKEY
  globalShortcut.unregisterAll()
  let ok = false
  try {
    ok = globalShortcut.register(hotkey, activate)
  } catch { /* Not a usable shortcut. */ }
  if (ok) writeJson('desktop.json', { ...readJson('desktop.json'), hotkey })
  else if (old !== hotkey) globalShortcut.register(old, activate)
  return ok
}

function openLogs() {
  const base = process.env.SUZARIS_DATA_DIR ||
    (process.platform === 'win32' ? path.join(process.env.LOCALAPPDATA || '', 'SUZARIS') : path.join(app.getPath('home'), '.local/share/suzaris'))
  void shell.openPath(base)
}

// IPC: a fixed list of narrow actions, accepted only from our own page -----------------------
const ours = (url) => (url || '').replace(/\/$/, '') === ORIGIN || (url || '').startsWith(`${ORIGIN}/`)
const trusted = (event) => event.sender === window?.webContents && event.senderFrame === window.webContents.mainFrame &&
  ours(event.senderFrame.url)
const handle = (channel, action) => ipcMain.handle(channel, (event, ...args) => {
  if (!trusted(event)) throw new Error('Not allowed.')
  return action(...args)
})
const on = (channel, action) => ipcMain.on(channel, (event, ...args) => trusted(event) && action(...args))

handle('connection', async () => ready)
handle('api-key', async (provider, key) => {
  if (!Object.hasOwn(KEY_NAMES, provider) || typeof key !== 'string' || key.length > 400 || /[^\x21-\x7e]/.test(key)) {
    return { ok: false, message: 'That doesn’t look like an API key.' }
  }
  const keys = readJson('keys.json')
  if (key) {
    if (!(await safeStorage.isAsyncEncryptionAvailable())) {
      return { ok: false, message: 'This computer can’t encrypt the key, so it wasn’t saved. Use the .env file instead.' }
    }
    keys[provider] = (await safeStorage.encryptStringAsync(key)).toString('base64')
  } else delete keys[provider]
  writeJson('keys.json', keys)
  // The key reaches the backend through its environment, so it starts again.
  stopBackend()
  await startBackend().catch(() => {})
  return { ok: true, message: key ? 'Key saved. Use Test connection to try it.' : 'Key removed.' }
})
handle('hotkey', setHotkey)
handle('startup', (enabled) => {
  if (!app.isPackaged) return false
  const args = ['--hidden']
  app.setLoginItemSettings({ openAtLogin: enabled === true, args })
  return app.getLoginItemSettings({ args }).openAtLogin === (enabled === true)
})
handle('pick-folder', async () => {
  const result = await dialog.showOpenDialog(window, { properties: ['openDirectory'], title: 'Choose a folder to search' })
  return result.canceled ? null : result.filePaths[0]
})
on('theme', (dark) => {
  writeJson('desktop.json', { ...readJson('desktop.json'), dark: dark === true })
  window.setBackgroundColor(colors(dark === true).color)
  window.setTitleBarOverlay?.(colors(dark === true))
})
on('notify', (title, body) => notify(title, body))
on('logs', openLogs)

// Start ------------------------------------------------------------------------------------
app.on('second-instance', showWindow)
app.on('before-quit', () => {
  quitting = true
  stopBackend()
})
app.on('will-quit', () => globalShortcut.unregisterAll())
app.on('window-all-closed', () => app.quit())

app.whenReady().then(() => {
  protocol.handle('app', async (request) => {
    const { hostname, pathname } = new URL(request.url)
    const target = path.normalize(path.join(UI, decodeURIComponent(pathname)))
    if (hostname !== 'suzaris' || !target.startsWith(UI + path.sep) || !fs.existsSync(target)) {
      return new Response('Not found', { status: 404 })
    }
    const response = await net.fetch(pathToFileURL(target).toString())
    const headers = new Headers(response.headers)
    headers.set('Content-Security-Policy', POLICY)
    headers.set('X-Content-Type-Options', 'nosniff')
    return new Response(response.body, { headers })
  })
  // Only our own page may use the microphone. Everything else is refused.
  session.defaultSession.setPermissionRequestHandler((contents, permission, done, details) =>
    done(permission === 'media' && ours(details.requestingUrl) && (details.mediaTypes || []).every((type) => type === 'audio')))
  session.defaultSession.setPermissionCheckHandler((contents, permission, origin, details) =>
    permission === 'media' && ours(origin) && details.mediaType !== 'video')
  Menu.setApplicationMenu(null)

  void startBackend().catch(() => {})
  createWindow()
  createTray()
  setHotkey(readJson('desktop.json').hotkey || DEFAULT_HOTKEY)
})

/** The narrow set of desktop features the preload script exposes. Absent in a plain browser. */
export interface DesktopBridge {
  connection(): Promise<{ port: number; token: string }>
  onBackend(listener: (status: { state: 'starting' | 'ready' | 'failed'; message: string }) => void): () => void
  onActivate(listener: () => void): () => void
  setApiKey(provider: string, key: string): Promise<{ ok: boolean; message: string }>
  setHotkey(hotkey: string): Promise<boolean>
  setLaunchAtStartup(on: boolean): Promise<boolean>
  setTheme(dark: boolean): void
  notify(title: string, body: string): void
  pickFolder(): Promise<string | null>
  openLogs(): void
}

declare global {
  interface Window { suzaris?: DesktopBridge }
}

export const desktop = window.suzaris

/** In a browser during development, the port and token come from Vite's environment. */
export async function connection(): Promise<{ port: number; token: string }> {
  if (desktop) return desktop.connection()
  return {
    port: Number(import.meta.env.VITE_SUZARIS_PORT ?? 8765),
    token: String(import.meta.env.VITE_SUZARIS_TOKEN ?? ''),
  }
}

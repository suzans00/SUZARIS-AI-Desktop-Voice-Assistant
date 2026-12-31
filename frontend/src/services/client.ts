import { connection } from './bridge'

type Message = { type: string } & Record<string, any>
type Listener = (message: Message) => void

/** One authenticated WebSocket to the local backend, with request/response on top. */
class Client {
  private socket: WebSocket | null = null
  private waiting = new Map<number, { resolve: (v: any) => void; reject: (e: Error) => void }>()
  private listeners = new Set<Listener>()
  private nextId = 1
  private retry = 400
  private stopped = false
  onStatus: (online: boolean) => void = () => {}

  start() {
    this.stopped = false
    void this.connect()
  }

  stop() {
    this.stopped = true
    this.socket?.close()
  }

  listen(listener: Listener) {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }

  get online() {
    return this.socket?.readyState === WebSocket.OPEN
  }

  private async connect() {
    if (this.stopped) return
    try {
      const { port, token } = await connection()
      const socket = new WebSocket(`ws://127.0.0.1:${port}/ws`)
      this.socket = socket
      socket.onopen = () => socket.send(JSON.stringify({ token }))
      socket.onmessage = (event) => this.receive(JSON.parse(event.data))
      socket.onclose = () => this.lost()
    } catch {
      this.lost()
    }
  }

  private lost() {
    this.socket = null
    for (const { reject } of this.waiting.values()) reject(new Error('The connection was lost.'))
    this.waiting.clear()
    this.onStatus(false)
    if (this.stopped) return
    setTimeout(() => void this.connect(), this.retry)
    this.retry = Math.min(this.retry * 1.6, 4000)
  }

  private receive(message: Message) {
    if (message.type === 'result') {
      const entry = this.waiting.get(message.id)
      this.waiting.delete(message.id)
      if (message.error) entry?.reject(new Error(message.error))
      else entry?.resolve(message.value)
      return
    }
    if (message.type === 'hello') {
      this.retry = 400
      this.onStatus(true)
    }
    for (const listener of this.listeners) listener(message)
  }

  call<T = void>(method: string, params: object = {}): Promise<T> {
    if (!this.online) return Promise.reject(new Error('SUZARIS is still starting.'))
    const id = this.nextId++
    return new Promise<T>((resolve, reject) => {
      this.waiting.set(id, { resolve, reject })
      this.socket!.send(JSON.stringify({ id, method, params }))
    })
  }

  sendAudio(samples: ArrayBuffer) {
    // Drop audio instead of queueing it if the backend falls behind.
    if (this.online && this.socket!.bufferedAmount < 256_000) this.socket!.send(samples)
  }
}

export const client = new Client()

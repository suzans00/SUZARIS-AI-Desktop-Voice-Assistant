import { client } from './client'

/** Captures the microphone with echo cancellation and streams 16 kHz audio to the backend. */
class Microphone {
  private context: AudioContext | null = null
  private stream: MediaStream | null = null
  private analyser: AnalyserNode | null = null
  private wave = new Float32Array(512)

  get on() {
    return this.context !== null
  }

  async start() {
    if (this.on) return
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    })
    const context = new AudioContext({ sampleRate: 16000 })
    try {
      await context.audioWorklet.addModule('/mic-worklet.js')
    } catch (error) {
      stream.getTracks().forEach((track) => track.stop())
      await context.close()
      throw error
    }
    const source = context.createMediaStreamSource(stream)
    const node = new AudioWorkletNode(context, 'mic-worklet', { numberOfOutputs: 0 })
    node.port.onmessage = (event) => client.sendAudio(event.data)
    const analyser = context.createAnalyser()
    analyser.fftSize = 512
    source.connect(node)
    source.connect(analyser)
    this.context = context
    this.stream = stream
    this.analyser = analyser
  }

  async stop() {
    this.stream?.getTracks().forEach((track) => track.stop())
    await this.context?.close()
    this.context = this.stream = this.analyser = null
  }

  /** The current waveform, or null when the microphone is off. */
  samples() {
    this.analyser?.getFloatTimeDomainData(this.wave)
    return this.analyser ? this.wave : null
  }

  level() {
    const samples = this.samples()
    if (!samples) return 0
    let sum = 0
    for (const s of samples) sum += s * s
    return Math.min(1, Math.sqrt(sum / samples.length) * 7)
  }
}

interface Track { expected: number | null; ended: number }

/** Plays spoken sentences back to back and reports when a reply has finished. */
class Player {
  private context: AudioContext | null = null
  private gain: GainNode | null = null
  private analyser: AnalyserNode | null = null
  private spectrum = new Uint8Array(128)
  private nextStart = 0
  private sources = new Set<AudioBufferSourceNode>()
  private tracks = new Map<number, Track>()
  private chain: Promise<void> = Promise.resolve()
  private generation = 0

  private setup() {
    if (!this.context) {
      this.context = new AudioContext()
      this.gain = this.context.createGain()
      this.analyser = this.context.createAnalyser()
      this.analyser.fftSize = 256
      this.analyser.smoothingTimeConstant = 0.75
      this.gain.connect(this.analyser)
      this.analyser.connect(this.context.destination)
    }
    void this.context.resume()
    return this.context
  }

  private track(turn: number) {
    let track = this.tracks.get(turn)
    if (!track) this.tracks.set(turn, (track = { expected: null, ended: 0 }))
    return track
  }

  play(turn: number, base64: string) {
    const generation = this.generation
    const context = this.setup()
    const track = this.track(turn)
    const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
    const decoded = context.decodeAudioData(bytes.buffer).catch(() => null)
    this.chain = this.chain.then(async () => {
      const buffer = await decoded
      if (generation !== this.generation) return
      if (!buffer) return this.ended(turn, track)
      const source = context.createBufferSource()
      source.buffer = buffer
      source.connect(this.gain!)
      const start = Math.max(context.currentTime + 0.02, this.nextStart)
      this.nextStart = start + buffer.duration + 0.12
      source.onended = () => {
        this.sources.delete(source)
        if (generation === this.generation) this.ended(turn, track)
      }
      this.sources.add(source)
      source.start(start)
    })
  }

  finish(turn: number, count: number) {
    const track = this.track(turn)
    track.expected = count
    this.check(turn, track)
  }

  private ended(turn: number, track: Track) {
    track.ended++
    this.check(turn, track)
  }

  private check(turn: number, track: Track) {
    if (track.expected === null || track.ended < track.expected) return
    this.tracks.delete(turn)
    client.call('playback.end', { turn }).catch(() => {})
  }

  stop() {
    this.generation++
    this.nextStart = 0
    this.tracks.clear()
    for (const source of this.sources) source.stop()
    this.sources.clear()
    this.volume(1)
  }

  /** Lower the voice while someone talks over it, then restore it if that was nothing. */
  volume(value: number) {
    if (this.context) this.gain!.gain.setTargetAtTime(value, this.context.currentTime, 0.04)
  }

  /** Loudness per frequency band, 0 to 1. */
  bands(out: Float32Array) {
    if (!this.analyser || !this.sources.size) return void out.fill(0)
    this.analyser.getByteFrequencyData(this.spectrum)
    for (let i = 0; i < out.length; i++) {
      out[i] = this.spectrum[1 + Math.floor((i / out.length) ** 1.4 * 70)] / 255
    }
  }

  /** A short two-note cue when the wake phrase is heard. */
  chime() {
    const context = this.setup()
    for (const [index, pitch] of [660, 990].entries()) {
      const oscillator = context.createOscillator()
      const envelope = context.createGain()
      const at = context.currentTime + index * 0.09
      oscillator.frequency.value = pitch
      envelope.gain.setValueAtTime(0, at)
      envelope.gain.linearRampToValueAtTime(0.06, at + 0.015)
      envelope.gain.exponentialRampToValueAtTime(0.0001, at + 0.22)
      oscillator.connect(envelope).connect(context.destination)
      oscillator.start(at)
      oscillator.stop(at + 0.25)
    }
  }
}

export const microphone = new Microphone()
export const player = new Player()

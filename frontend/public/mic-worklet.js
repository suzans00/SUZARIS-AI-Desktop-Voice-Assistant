// Packs microphone audio into 96 ms blocks of 16-bit samples.
class MicWorklet extends AudioWorkletProcessor {
  constructor() {
    super()
    this.block = new Int16Array(1536)
    this.used = 0
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0]
    if (!channel) return true
    for (let i = 0; i < channel.length; i++) {
      const sample = Math.max(-1, Math.min(1, channel[i]))
      this.block[this.used++] = sample * 32767
      if (this.used === this.block.length) {
        this.port.postMessage(this.block.buffer, [this.block.buffer])
        this.block = new Int16Array(1536)
        this.used = 0
      }
    }
    return true
  }
}
registerProcessor('mic-worklet', MicWorklet)

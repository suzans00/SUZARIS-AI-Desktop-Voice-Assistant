import { useEffect, useRef } from 'react'
import { microphone, player } from '../services/audio'
import type { CoreState } from '../services/types'

/** A line through the microphone button that carries whoever is talking. */
export function Waveform({ state }: { state: CoreState }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const current = useRef(state)
  current.current = state

  useEffect(() => {
    const element = canvas.current!
    const draw2d = element.getContext('2d')!
    const bands = new Float32Array(48)
    const heights = new Float32Array(120)
    let frame = 0
    let time = 0
    function draw() {
      frame = requestAnimationFrame(draw)
      if (document.hidden) return
      const ratio = Math.min(devicePixelRatio, 2)
      const { clientWidth: width, clientHeight: height } = element
      if (element.width !== Math.round(width * ratio)) {
        element.width = Math.round(width * ratio)
        element.height = Math.round(height * ratio)
      }
      draw2d.setTransform(ratio, 0, 0, ratio, 0, 0)
      draw2d.clearRect(0, 0, width, height)
      const mode = current.current
      const style = getComputedStyle(element)
      draw2d.fillStyle = style.getPropertyValue(
        mode === 'listening' ? '--cyan' : mode === 'speaking' ? '--gold' : mode === 'error' ? '--red' : '--line-strong')
      const wave = mode === 'listening' ? microphone.samples() : null
      if (mode === 'speaking') player.bands(bands)
      time += 0.05
      const count = Math.floor(width / 2 / 6)
      const gap = 52 // Room for the button.
      for (let i = 0; i < count; i++) {
        const away = i / count
        let target = 0
        if (wave) target = Math.abs(wave[(i * 7) % wave.length]) * 5
        else if (mode === 'speaking') target = bands[Math.min(47, Math.floor(away * 48))]
        else if (mode === 'thinking') target = 0.12 + 0.12 * Math.sin(time * 2 - i * 0.45)
        heights[i] += (Math.min(1, target) - heights[i]) * 0.3
        const tall = Math.max(2, heights[i] * height * 0.8 * (1 - away * 0.7))
        const x = gap + i * 6
        if (width / 2 + x > width) break
        draw2d.globalAlpha = 1 - away * 0.85
        for (const side of [width / 2 + x, width / 2 - x - 2]) {
          draw2d.beginPath()
          draw2d.roundRect(side, (height - tall) / 2, 2, tall, 1)
          draw2d.fill()
        }
      }
      draw2d.globalAlpha = 1
    }
    draw()
    return () => cancelAnimationFrame(frame)
  }, [])

  return <canvas ref={canvas} className="absolute inset-0 size-full" aria-hidden="true" />
}

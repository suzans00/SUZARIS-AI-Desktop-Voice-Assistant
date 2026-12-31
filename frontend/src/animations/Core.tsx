import { useEffect, useRef, useState } from 'react'
import { microphone, player } from '../services/audio'
import type { CoreState } from '../services/types'
import type { CoreInputs } from './coreScene'

const LABELS: Record<CoreState, string> = {
  idle: 'SUZARIS is ready', listening: 'SUZARIS is listening', thinking: 'SUZARIS is thinking',
  speaking: 'SUZARIS is speaking', error: 'SUZARIS ran into a problem',
}

export default function Core({ state }: { state: CoreState }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const inputs = useRef<CoreInputs>({ state, micLevel: () => microphone.level(), bands: (out) => player.bands(out) })
  const [failed, setFailed] = useState(false)
  inputs.current.state = state

  useEffect(() => {
    let dispose: (() => void) | undefined
    let gone = false
    // Three.js loads after the first paint, so the window appears quickly.
    import('./coreScene').then(({ createCoreScene }) => {
      if (!gone && canvas.current) dispose = createCoreScene(canvas.current, inputs.current)
    }).catch(() => setFailed(true))
    return () => {
      gone = true
      dispose?.()
    }
  }, [])

  return (
    <div className="core" data-state={state} role="img" aria-label={LABELS[state]}>
      <div className="core-halo" />
      {failed ? <div className="core-flat" /> : <canvas ref={canvas} className="relative size-full" />}
    </div>
  )
}

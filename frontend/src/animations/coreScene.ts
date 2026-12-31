import * as THREE from 'three'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import type { CoreState } from '../services/types'

/**
 * The SUZARIS core: an armillary sphere of lacquered red and gold rings around an
 * energy core. Each state is a set of target values, and the scene eases between
 * them, so every transition is smooth without separate animations.
 */
interface Pose { spin: number; energy: number; cyan: number; alarm: number; waves: number; dust: number; bars: number; open: number }

const POSES: Record<CoreState, Pose> = {
  idle: { spin: 0.16, energy: 0.35, cyan: 0, alarm: 0, waves: 0, dust: 0.12, bars: 0, open: 0 },
  listening: { spin: 0.3, energy: 0.75, cyan: 1, alarm: 0, waves: 1, dust: 0, bars: 0, open: 0.35 },
  thinking: { spin: 1.9, energy: 0.8, cyan: 0, alarm: 0, waves: 0, dust: 1, bars: 0, open: 1 },
  speaking: { spin: 0.4, energy: 0.7, cyan: 0.25, alarm: 0, waves: 0, dust: 0.2, bars: 1, open: 0.2 },
  error: { spin: 0.05, energy: 0.3, cyan: 0, alarm: 1, waves: 0, dust: 0, bars: 0, open: 0 },
}
const BARS = 96
const DUST = 220

export interface CoreInputs { state: CoreState; micLevel: () => number; bands: (out: Float32Array) => void }

function band(radius: number, width: number, thickness: number, material: THREE.Material) {
  const bevel = Math.min(width, thickness) * 0.28
  const [w, t] = [width / 2, thickness / 2]
  const profile = [
    [radius - t, -w + bevel], [radius - t + bevel, -w], [radius + t - bevel, -w], [radius + t, -w + bevel],
    [radius + t, w - bevel], [radius + t - bevel, w], [radius - t + bevel, w], [radius - t, w - bevel],
    [radius - t, -w + bevel],
  ].map(([x, y]) => new THREE.Vector2(x, y))
  const geometry = new THREE.LatheGeometry(profile, 128).toNonIndexed()
  geometry.computeVertexNormals()
  return new THREE.Mesh(geometry, material)
}

export function createCoreScene(canvas: HTMLCanvasElement, inputs: CoreInputs) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'low-power' })
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75))
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.05
  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 50)
  camera.position.set(0, 0.35, 9.2)
  camera.lookAt(0, 0, 0)

  const generator = new THREE.PMREMGenerator(renderer)
  const room = new RoomEnvironment()
  scene.environment = generator.fromScene(room, 0.03).texture
  room.dispose()
  generator.dispose()
  const key = new THREE.DirectionalLight('#fff1d6', 2.4)
  key.position.set(3, 5, 6)
  const glow = new THREE.PointLight('#ff8a3c', 6, 6, 1.6)
  scene.add(key, glow)

  const gold = new THREE.MeshStandardMaterial({ color: '#c99a45', metalness: 1, roughness: 0.24 })
  const paleGold = new THREE.MeshStandardMaterial({ color: '#e2c07a', metalness: 1, roughness: 0.32 })
  const red = new THREE.MeshPhysicalMaterial({
    color: '#7d0f16', metalness: 0.75, roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.12,
  })

  // Rings, outermost first. Each turns on its own axis.
  const rig = new THREE.Group()
  rig.rotation.set(0.35, 0, 0.41) // An armillary sphere leans like the Earth does.
  scene.add(rig)
  const meridian = band(1.98, 0.1, 0.05, gold)
  meridian.rotation.x = Math.PI / 2
  const wide = band(1.76, 0.34, 0.045, red)
  for (const y of [-0.185, 0.185]) {
    const trim = band(1.765, 0.035, 0.07, gold)
    trim.position.y = y
    wide.add(trim)
  }
  const scale = band(1.5, 0.15, 0.04, paleGold)
  const inner = band(1.27, 0.12, 0.05, red)
  const slim = band(1.09, 0.045, 0.045, gold)

  const ticks = new THREE.InstancedMesh(new THREE.BoxGeometry(0.014, 0.1, 0.02), red, 72)
  const holder = new THREE.Object3D()
  for (let i = 0; i < 72; i++) {
    const angle = (i / 72) * Math.PI * 2
    holder.position.set(Math.cos(angle) * 1.525, 0, Math.sin(angle) * 1.525)
    holder.rotation.y = -angle + Math.PI / 2
    holder.scale.set(1, i % 6 ? 0.55 : 1.1, 1)
    holder.updateMatrix()
    ticks.setMatrixAt(i, holder.matrix)
  }
  scale.add(ticks)

  const rings = [
    { mesh: wide, tilt: new THREE.Euler(0, 0, 0), axis: new THREE.Vector3(0.25, 1, 0.1).normalize(), rate: 0.7, spread: 0.55 },
    { mesh: scale, tilt: new THREE.Euler(1.12, 0, 0.35), axis: new THREE.Vector3(0.2, 1, 0).normalize(), rate: -1, spread: -0.8 },
    { mesh: inner, tilt: new THREE.Euler(-0.7, 0, 0.9), axis: new THREE.Vector3(1, 0.5, 0).normalize(), rate: 1.35, spread: 0.7 },
    { mesh: slim, tilt: new THREE.Euler(0.3, 0, -1.2), axis: new THREE.Vector3(0.4, 1, 0.6).normalize(), rate: -1.8, spread: -0.5 },
  ].map((ring) => {
    const pivot = new THREE.Group()
    ring.mesh.rotation.copy(ring.tilt)
    pivot.add(ring.mesh)
    rig.add(pivot)
    return { ...ring, pivot, angle: 0 }
  })
  const poles = [1, -1].map((side) => {
    const pin = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.36, 16), gold)
    pin.position.y = side * 2.12
    const knob = new THREE.Mesh(new THREE.SphereGeometry(0.075, 24, 16), side > 0 ? red : gold)
    knob.position.y = side * 0.2
    pin.add(knob)
    return pin
  })
  rig.add(meridian, ...poles)

  // Energy core.
  const uniforms = { uTime: { value: 0 }, uEnergy: { value: 0.3 }, uCyan: { value: 0 }, uAlarm: { value: 0 }, uPulse: { value: 0 } }
  const noise = /* glsl */ `
    vec3 hash(vec3 p){p=vec3(dot(p,vec3(127.1,311.7,74.7)),dot(p,vec3(269.5,183.3,246.1)),dot(p,vec3(113.5,271.9,124.6)));
      return -1.+2.*fract(sin(p)*43758.5453);}
    float noise(vec3 p){vec3 i=floor(p),f=fract(p),u=f*f*(3.-2.*f);
      return mix(mix(mix(dot(hash(i),f),dot(hash(i+vec3(1,0,0)),f-vec3(1,0,0)),u.x),
        mix(dot(hash(i+vec3(0,1,0)),f-vec3(0,1,0)),dot(hash(i+vec3(1,1,0)),f-vec3(1,1,0)),u.x),u.y),
        mix(mix(dot(hash(i+vec3(0,0,1)),f-vec3(0,0,1)),dot(hash(i+vec3(1,0,1)),f-vec3(1,0,1)),u.x),
        mix(dot(hash(i+vec3(0,1,1)),f-vec3(0,1,1)),dot(hash(i+vec3(1,1,1)),f-vec3(1,1,1)),u.x),u.y),u.z);}`
  const heart = new THREE.Mesh(
    new THREE.SphereGeometry(0.7, 72, 48),
    new THREE.ShaderMaterial({
      uniforms,
      vertexShader: /* glsl */ `
        uniform float uTime,uEnergy,uPulse; varying vec3 vNormal2,vView,vSpot; ${noise}
        void main(){
          float n=noise(normal*1.9+uTime*.35);
          vec3 moved=position*(1.+n*(.03+.07*uEnergy)+uPulse*.13);
          vec4 eye=modelViewMatrix*vec4(moved,1.);
          vNormal2=normalize(normalMatrix*normal); vView=normalize(-eye.xyz); vSpot=normal;
          gl_Position=projectionMatrix*eye; }`,
      fragmentShader: /* glsl */ `
        uniform float uTime,uEnergy,uCyan,uAlarm,uPulse; varying vec3 vNormal2,vView,vSpot; ${noise}
        void main(){
          float facing=clamp(dot(normalize(vNormal2),normalize(vView)),0.,1.);
          float flow=noise(vSpot*2.6+vec3(0.,uTime*.3,uTime*.18))+.5*noise(vSpot*6.-uTime*.4);
          float vein=smoothstep(.16,0.,abs(flow))*(.35+.65*uEnergy);
          vec3 deep=mix(vec3(.24,.015,.03),vec3(.0,.10,.16),uCyan);
          vec3 body=mix(vec3(.56,.04,.05),vec3(.0,.36,.46),uCyan);
          vec3 hot=mix(vec3(1.,.72,.30),vec3(.55,.97,1.),uCyan);
          vec3 color=mix(deep,body,pow(facing,1.3));
          color+=hot*vein*(.55+.5*uPulse);
          color+=hot*pow(facing,7.)*(.22+.75*uEnergy+.6*uPulse);
          color+=hot*pow(1.-facing,3.)*(.35+.4*uEnergy);
          color=mix(color,vec3(.75,.02,.02)*(.35+facing),uAlarm*(.35+.3*sin(uTime*5.)));
          gl_FragColor=vec4(color,1.); }`,
    }),
  )
  scene.add(heart)

  // Listening waves: thin cyan circles that leave the core and fade.
  const waves = Array.from({ length: 4 }, (_, i) => {
    const material = new THREE.MeshBasicMaterial({ color: '#12bfe0', transparent: true, depthWrite: false, toneMapped: false })
    const mesh = new THREE.Mesh(new THREE.RingGeometry(0.992, 1, 160), material)
    mesh.renderOrder = -1
    scene.add(mesh)
    return { mesh, material, phase: i / 4 }
  })

  // Speaking visualizer: bars around the sphere that follow the voice.
  const barMaterial = new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, toneMapped: false })
  const bars = new THREE.InstancedMesh(new THREE.PlaneGeometry(0.03, 1).translate(0, 0.5, 0), barMaterial, BARS)
  const bandColors = [new THREE.Color('#8e1b1f'), new THREE.Color('#c99a45'), new THREE.Color('#12bfe0')]
  for (let i = 0; i < BARS; i++) {
    const spot = Math.abs(1 - (2 * i) / BARS) * 2
    bars.setColorAt(i, bandColors[Math.floor(spot)]?.clone().lerp(bandColors[Math.min(2, Math.floor(spot) + 1)], spot % 1) ?? bandColors[2])
  }
  bars.renderOrder = -1
  scene.add(bars)
  const levels = new Float32Array(BARS / 2)
  const smooth = new Float32Array(BARS / 2)

  // Thinking particles on tilted orbits.
  const orbits = Array.from({ length: DUST }, () => ({
    radius: 1.15 + Math.random() * 1.25, angle: Math.random() * 6.283, rate: 0.6 + Math.random() * 1.5,
    tilt: (Math.random() - 0.5) * 1.5, turn: Math.random() * 6.283,
  }))
  const places = new Float32Array(DUST * 3)
  const dustGeometry = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(places, 3))
  const dustMaterial = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, uniforms: { uAlpha: { value: 0 }, uSize: { value: 1 } },
    vertexShader: `uniform float uSize; varying float vHue; void main(){ vec4 e=modelViewMatrix*vec4(position,1.);
      vHue=fract(float(gl_VertexID)*.618); gl_PointSize=uSize*(2.2+3.4*vHue)*(9./-e.z); gl_Position=projectionMatrix*e; }`,
    fragmentShader: `uniform float uAlpha; varying float vHue; void main(){ float d=length(gl_PointCoord-.5);
      vec3 c=mix(vec3(.62,.08,.09),vec3(.80,.58,.22),step(.35,vHue)); gl_FragColor=vec4(c,smoothstep(.5,.15,d)*uAlpha); }`,
  })
  const dust = new THREE.Points(dustGeometry, dustMaterial)
  dust.frustumCulled = false
  scene.add(dust)

  const pose: Pose = { ...POSES.idle }
  const cyanLight = new THREE.Color('#20d8f8')
  const warmLight = new THREE.Color('#ff8a3c')
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  let frame = 0
  let last = performance.now()
  let lastDraw = 0
  let time = 0
  let pulse = 0
  let shown = ''

  function resize() {
    const { clientWidth: width, clientHeight: height } = canvas
    if (!width || !height || shown === `${width}x${height}`) return
    shown = `${width}x${height}`
    renderer.setSize(width, height, false)
    camera.aspect = width / height
    // Keep the whole sphere in view when the space is narrow.
    camera.fov = width >= height ? 32 : THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(16)) / camera.aspect))
    camera.updateProjectionMatrix()
    dustMaterial.uniforms.uSize.value = (height / 420) * renderer.getPixelRatio()
  }

  function draw(now: number) {
    frame = requestAnimationFrame(draw)
    const target = POSES[inputs.state]
    const calm = reduced.matches
    const settled = inputs.state === 'idle' && Math.abs(pose.spin - target.spin) < 0.01
    if (now - lastDraw < (calm || settled ? 32 : 15)) return // About 30 frames a second at rest.
    lastDraw = now
    const delta = Math.min((now - last) / 1000, 0.1)
    last = now
    resize()
    const ease = 1 - Math.exp(-delta * 4)
    for (const name of Object.keys(pose) as (keyof Pose)[]) pose[name] += (target[name] - pose[name]) * ease
    const motion = calm ? 0.15 : 1
    time += delta * motion

    let loud = 0
    if (inputs.state === 'listening') loud = inputs.micLevel()
    inputs.bands(levels)
    if (inputs.state === 'speaking') loud = levels.reduce((sum, v) => sum + v, 0) / levels.length * 1.8
    pulse += (Math.min(1, loud) - pulse) * (1 - Math.exp(-delta * 14))

    for (const ring of rings) {
      ring.angle += delta * pose.spin * ring.rate * motion
      ring.pivot.quaternion.setFromAxisAngle(ring.axis, ring.angle)
      ring.mesh.rotation.x = ring.tilt.x + pose.open * ring.spread * 0.5
      ring.mesh.scale.setScalar(1 + pulse * 0.025)
    }
    rig.rotation.y = Math.sin(time * 0.25) * 0.12
    rig.position.y = heart.position.y = Math.sin(time * 0.7) * 0.035
    rig.position.x = pose.alarm * Math.sin(time * 38) * 0.012 * motion

    uniforms.uTime.value = time
    uniforms.uEnergy.value = pose.energy + Math.sin(time * 1.4) * 0.08
    uniforms.uCyan.value = pose.cyan
    uniforms.uAlarm.value = pose.alarm
    uniforms.uPulse.value = pulse
    glow.color.copy(warmLight).lerp(cyanLight, pose.cyan)
    glow.intensity = 5 + pose.energy * 9 + pulse * 14

    for (const wave of waves) {
      const progress = (time * 0.38 + wave.phase) % 1
      wave.mesh.scale.setScalar(2 + progress * (0.55 + pulse * 0.45))
      wave.material.opacity = pose.waves * (1 - progress) ** 1.5 * (0.45 + pulse * 0.55)
      wave.mesh.visible = wave.material.opacity > 0.01
      wave.mesh.lookAt(camera.position)
    }

    bars.visible = pose.bars > 0.02
    if (bars.visible) {
      barMaterial.opacity = Math.min(1, pose.bars * 1.1)
      for (let i = 0; i < BARS; i++) {
        const side = i < BARS / 2 ? i : BARS - 1 - i
        if (i < BARS / 2) smooth[side] += (levels[side] - smooth[side]) * (1 - Math.exp(-delta * 18))
        const angle = -Math.PI / 2 + (i / BARS) * Math.PI * 2
        holder.position.set(Math.cos(angle) * 2.14, Math.sin(angle) * 2.14, 0)
        holder.rotation.set(0, 0, angle - Math.PI / 2)
        holder.scale.set(1, (0.02 + smooth[side] * 0.42) * pose.bars, 1)
        holder.updateMatrix()
        bars.setMatrixAt(i, holder.matrix)
      }
      bars.instanceMatrix.needsUpdate = true
    }

    dust.visible = pose.dust > 0.02
    if (dust.visible) {
      dustMaterial.uniforms.uAlpha.value = pose.dust
      orbits.forEach((orbit, i) => {
        orbit.angle += delta * orbit.rate * (0.25 + pose.dust * 1.6) * motion
        const x = Math.cos(orbit.angle) * orbit.radius
        const z = Math.sin(orbit.angle) * orbit.radius
        const y = z * Math.sin(orbit.tilt)
        places[i * 3] = x * Math.cos(orbit.turn) - y * Math.sin(orbit.turn)
        places[i * 3 + 1] = x * Math.sin(orbit.turn) + y * Math.cos(orbit.turn)
        places[i * 3 + 2] = z * Math.cos(orbit.tilt)
      })
      dustGeometry.attributes.position.needsUpdate = true
    }
    renderer.render(scene, camera)
  }

  function visibility() {
    cancelAnimationFrame(frame)
    if (!document.hidden) {
      last = performance.now()
      frame = requestAnimationFrame(draw)
    }
  }
  document.addEventListener('visibilitychange', visibility)
  visibility()

  return () => {
    cancelAnimationFrame(frame)
    document.removeEventListener('visibilitychange', visibility)
    scene.traverse((item) => {
      if (item instanceof THREE.Mesh || item instanceof THREE.Points) {
        item.geometry.dispose()
        ;[item.material].flat().forEach((m) => m.dispose())
      }
    })
    scene.environment?.dispose()
    renderer.dispose()
  }
}

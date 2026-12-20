import { useEffect, useRef } from 'react'
import { useMotion } from '../../lib/motion'
import { isLookalike, isZeroWidth } from '../../lib/preview'

type Vec3 = [number, number, number]
type Ramp = [Vec3, Vec3, Vec3]
type Project = (x: number, y: number, z: number) => [number, number]

/** A prompt falling onto the stack. Change `id` to send a new one. */
export interface FallingPrompt {
  id: number | string
  text: string
  /** The undisguised text, so changed characters can be marked. */
  plain: string
  blocked: boolean
}

interface Sheet {
  y: number
  phase: number
  /** RGB for shadow, body and highlight. */
  ramp: Ramp
}

/** Bottom to top. */
const SHEETS: Sheet[] = [
  { y: -0.92, phase: 0.4, ramp: [[196, 142, 48], [250, 214, 116], [255, 246, 208]] },
  { y: -0.52, phase: 2.1, ramp: [[164, 136, 178], [230, 212, 235], [255, 251, 255]] },
  { y: -0.1, phase: 4.0, ramp: [[20, 12, 60], [64, 49, 156], [148, 134, 238]] },
  { y: 0.36, phase: 5.6, ramp: [[88, 82, 190], [160, 157, 246], [230, 230, 255]] },
]

const COLS = 34
const ROWS = 24
const HALF_W = 1.2
const HALF_D = 0.86
const HEM = 0.045
const PITCH = 0.42
const FALL_MS = 2400
const FRAME_MS = 1000 / 32
const LIGHT = normalize([-0.45, 0.82, 0.36])

function normalize([x, y, z]: Vec3): Vec3 {
  const length = Math.hypot(x, y, z) || 1
  return [x / length, y / length, z / length]
}

const clamp01 = (n: number) => Math.min(1, Math.max(0, n))
const mix = (a: number, b: number, t: number) => a + (b - a) * t

function shade([dark, body, light]: Ramp, s: number): string {
  const [from, to, t] = s < 0.5 ? [dark, body, s * 2] : [body, light, (s - 0.5) * 2]
  const [r, g, b] = [0, 1, 2].map((i) => Math.round(mix(from[i], to[i], t)))
  return `rgb(${r},${g},${b})`
}

/** Where the prompt is, `p` (0 to 1) of the way through its fall, in scene units. */
function promptPosition(p: number, blocked: boolean) {
  if (blocked) {
    // Drops onto the shield, then bounces away to the left and stays there.
    const impact = 0.27
    if (p < impact) {
      const t = p / impact
      return { x: mix(-0.5, -0.2, t), y: mix(2.5, 1.72, t * t), tilt: 0 }
    }
    const t = 1 - (1 - clamp01((p - impact) / 0.45)) ** 2
    return { x: mix(-0.2, -0.72, t), y: 1.72 + Math.sin(t * Math.PI) * 0.42 - t * 0.62, tilt: -0.16 * t }
  }
  // Passes beside the shield, then down through every layer.
  const t = clamp01(p / 0.92)
  return { x: -0.42 + Math.sin(t * 5) * 0.06, y: mix(2.3, -1.86, t), tilt: Math.sin(t * 9) * 0.05 * (1 - t) }
}

/**
 * The guardrail as a stack of soft layers, lit and drawn on a plain 2D canvas
 * (no 3D library). A blocked prompt bounces off; a disguised one is drawn
 * between the sheets as it sinks, so it really does slip through them.
 */
export function ClothStack({ prompt, className }: { prompt?: FallingPrompt; className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const promptRef = useRef(prompt)
  const startedRef = useRef(0)
  const shownRef = useRef<number | string | undefined>(undefined)
  const redrawRef = useRef<() => void>(() => {})
  const { reduced } = useMotion()
  const promptId = prompt?.id

  useEffect(() => {
    promptRef.current = prompt
  })

  useEffect(() => {
    if (shownRef.current === promptId) return
    shownRef.current = promptId
    startedRef.current = performance.now()
    redrawRef.current()
  }, [promptId])

  useEffect(() => {
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    const font = getComputedStyle(document.documentElement).getPropertyValue('--font-mono') || 'monospace'

    let width = 0
    let height = 0
    let frame = 0
    let last = 0
    let visible = true
    let pointer = 0
    let lean = 0

    const draw = (now: number) => {
      const time = reduced ? 3.2 : now / 1000
      lean += (pointer - lean) * 0.06
      const angle = -0.42 + Math.sin(time * 0.22) * 0.07 + lean * 0.16
      const cos = Math.cos(angle)
      const sin = Math.sin(angle)
      const scale = Math.min(width / 2.95, height / 3.85)
      const project: Project = (x, y, z) => {
        const rx = x * cos - z * sin
        const rz = x * sin + z * cos
        const near = 1 + rz * 0.07
        return [
          width / 2 + rx * scale * near,
          height * 0.57 - y * scale * Math.cos(PITCH) + rz * scale * Math.sin(PITCH) * near,
        ]
      }

      const falling = promptRef.current
      const progress = reduced ? 1 : clamp01((now - startedRef.current) / FALL_MS)
      const at = falling && promptPosition(progress, falling.blocked)

      ctx.clearRect(0, 0, width, height)
      paintGround(ctx, project(0, -1.28, 0), scale)

      const drawPrompt = () => {
        if (falling && at) paintPrompt(ctx, falling, project(at.x, at.y, 0.34), at.tilt, progress, scale, font)
      }
      if (at && at.y <= SHEETS[0].y) drawPrompt()
      SHEETS.forEach((sheet, i) => {
        // A sheet dips where the prompt has just gone through it.
        const since = at && !falling?.blocked ? sheet.y - at.y : -1
        const dip = since > -0.12 && since < 0.9 ? Math.exp(-Math.max(since, 0) * 4) * 0.2 : 0
        paintSheet(ctx, sheet, time, project, dip, i === SHEETS.length - 1)
        const above = SHEETS[i + 1]?.y ?? Infinity
        if (at && at.y > sheet.y && at.y <= above) drawPrompt()
      })
    }

    const loop = (now: number) => {
      frame = requestAnimationFrame(loop)
      if (now - last < FRAME_MS) return
      last = now
      draw(now)
    }
    const start = () => {
      cancelAnimationFrame(frame)
      if (!width) return
      draw(performance.now())
      if (!reduced && visible) frame = requestAnimationFrame(loop)
    }
    redrawRef.current = () => {
      if (reduced && width) draw(performance.now())
    }

    const resize = new ResizeObserver(([entry]) => {
      const ratio = Math.min(window.devicePixelRatio || 1, 2)
      width = entry.contentRect.width
      height = entry.contentRect.height
      canvas.width = Math.round(width * ratio)
      canvas.height = Math.round(height * ratio)
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
      start()
    })
    const seen = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      start()
    })
    const onPointer = (event: PointerEvent) => {
      pointer = (event.clientX / window.innerWidth) * 2 - 1
    }
    resize.observe(canvas)
    seen.observe(canvas)
    window.addEventListener('pointermove', onPointer, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect()
      seen.disconnect()
      window.removeEventListener('pointermove', onPointer)
    }
  }, [reduced])

  return <canvas ref={canvasRef} className={className} aria-hidden />
}

function paintGround(ctx: CanvasRenderingContext2D, [x, y]: [number, number], scale: number) {
  const radius = scale * 1.45
  ctx.save()
  ctx.translate(x, y)
  ctx.scale(1, 0.2)
  const shadow = ctx.createRadialGradient(0, 0, 0, 0, 0, radius)
  shadow.addColorStop(0, 'rgba(38,28,88,0.34)')
  shadow.addColorStop(1, 'rgba(38,28,88,0)')
  ctx.fillStyle = shadow
  ctx.fillRect(-radius, -radius, radius * 2, radius * 2)
  ctx.restore()
}

function paintSheet(ctx: CanvasRenderingContext2D, sheet: Sheet, time: number, project: Project, dip: number, top: boolean) {
  const { phase, ramp } = sheet
  const points: Vec3[][] = []
  for (let r = 0; r <= ROWS; r++) {
    const v = (r / ROWS) * 2 - 1
    const row: Vec3[] = []
    for (let c = 0; c <= COLS; c++) {
      const u = (c / COLS) * 2 - 1
      const edge = 0.5 + 0.75 * Math.max(u * u, v * v)
      const wave =
        0.5 * Math.sin(2.5 * u + phase + time * 0.55) +
        0.38 * Math.sin(3.3 * v + 1.5 * u + phase * 1.7 - time * 0.42) +
        0.24 * Math.sin(6.1 * u - 2.4 * v + phase * 2.3 + time * 0.36)
      const hole = dip * Math.exp(-((u + 0.35) ** 2 + (v - 0.4) ** 2) * 9)
      row.push([
        u * HALF_W * (1 + 0.05 * Math.sin(3.4 * v + phase)),
        sheet.y + wave * edge * 0.17 - hole,
        v * HALF_D * (1 + 0.07 * Math.sin(2.8 * u + phase * 1.3)),
      ])
    }
    points.push(row)
  }

  // Back row to front row, so nearer folds cover farther ones.
  for (let r = 0; r < ROWS; r++) {
    for (let c = 0; c < COLS; c++) {
      const a = points[r][c]
      const b = points[r][c + 1]
      const d = points[r + 1][c]
      const e = points[r + 1][c + 1]
      const [ux, uy, uz] = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
      const [vx, vy, vz] = [d[0] - a[0], d[1] - a[1], d[2] - a[2]]
      const [nx, ny, nz] = normalize([vy * uz - vz * uy, vz * ux - vx * uz, vx * uy - vy * ux])
      const diffuse = clamp01(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2])
      const sheen = (1 - Math.abs(ny)) * 0.22
      // Lower sheets sit in the shade of the one above, deepest at the centre.
      const u = (c / COLS) * 2 - 1
      const v = (r / ROWS) * 2 - 1
      const shadow = top ? 0 : 0.3 * (1 - Math.max(u * u, v * v))
      const color = shade(ramp, clamp01((diffuse - 0.42) * 1.5 + sheen - shadow))
      fillQuad(ctx, color, project(...a), project(...b), project(...e), project(...d))
    }
  }

  // A thin hem along the two edges that face the viewer.
  for (const line of [points.map((row) => row[0]), points[ROWS]]) {
    for (let i = 0; i < line.length - 1; i++) {
      const [x1, y1, z1] = line[i]
      const [x2, y2, z2] = line[i + 1]
      const color = shade(ramp, clamp01(0.2 + (y2 - y1) * 3))
      fillQuad(ctx, color, project(x1, y1, z1), project(x2, y2, z2), project(x2, y2 - HEM, z2), project(x1, y1 - HEM, z1))
    }
  }
}

function fillQuad(ctx: CanvasRenderingContext2D, color: string, ...corners: [number, number][]) {
  ctx.beginPath()
  corners.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)))
  ctx.closePath()
  ctx.fillStyle = color
  ctx.strokeStyle = color // hides the hairline seams between quads
  ctx.lineWidth = 0.8
  ctx.fill()
  ctx.stroke()
}

const isHidden = (char: string) => isZeroWidth(char.codePointAt(0) ?? 0)

function paintPrompt(
  ctx: CanvasRenderingContext2D,
  prompt: FallingPrompt,
  [x, y]: [number, number],
  tilt: number,
  progress: number,
  scale: number,
  font: string,
) {
  const size = Math.max(10.5, Math.min(14, scale * 0.085))
  const chars = [...prompt.text]
  const plain = [...prompt.plain]
  const aligned = chars.length === plain.length

  ctx.save()
  ctx.font = `500 ${size}px ${font}`
  const advance = ctx.measureText('m').width
  const tick = size * 0.24
  const textWidth = chars.reduce((sum, char) => sum + (isHidden(char) ? tick : advance), 0)
  const w = textWidth + size * 2
  const h = size * 2.3
  const landed = progress > (prompt.blocked ? 0.3 : 0.9)

  ctx.translate(x, y)
  ctx.rotate(tilt)
  ctx.globalAlpha = clamp01(progress * 12)
  ctx.shadowColor = 'rgba(18,13,43,0.35)'
  ctx.shadowBlur = 16
  ctx.shadowOffsetY = 6
  ctx.fillStyle = '#120d2b'
  ctx.beginPath()
  ctx.roundRect(-w / 2, -h / 2, w, h, h / 2)
  ctx.fill()
  ctx.shadowColor = 'transparent'
  ctx.lineWidth = 2
  ctx.strokeStyle = landed ? (prompt.blocked ? '#23a67c' : '#f0685f') : '#6a5fdc'
  ctx.stroke()

  ctx.textBaseline = 'middle'
  let pen = -textWidth / 2
  chars.forEach((char, i) => {
    if (isHidden(char)) {
      ctx.fillStyle = '#f4c765'
      ctx.fillRect(pen + tick * 0.25, -size * 0.5, 1.5, size)
      pen += tick
      return
    }
    const changed = (aligned && char !== plain[i]) || isLookalike(char.codePointAt(0) ?? 0)
    ctx.fillStyle = changed ? '#ffa39b' : '#f5f3fd'
    ctx.fillText(char, pen, size * 0.06)
    pen += advance
  })
  ctx.restore()
}

import type { ReactNode } from 'react'
import { cx } from '../ui'

/**
 * Lighting filters shared by every illustration. Flat SVG shapes are treated as
 * height maps and lit from the upper left, which gives them a soft, moulded look
 * without any image files. Rendered once, near the app root.
 */
export function ClayFilters() {
  return (
    <svg width="0" height="0" className="absolute" aria-hidden focusable="false">
      <defs>
        {[
          { id: 'clay', blur: 5, depth: 6 },
          { id: 'clay-fine', blur: 2.2, depth: 3 },
        ].map(({ id, blur, depth }) => (
          <filter key={id} id={id} x="-15%" y="-15%" width="130%" height="130%" colorInterpolationFilters="sRGB">
            <feGaussianBlur in="SourceAlpha" stdDeviation={blur} result="bump" />
            <feDiffuseLighting in="bump" surfaceScale={depth} diffuseConstant="1.05" lightingColor="#ffffff" result="diffuse">
              <feDistantLight azimuth="232" elevation="52" />
            </feDiffuseLighting>
            <feSpecularLighting
              in="bump"
              surfaceScale={depth}
              specularConstant="0.55"
              specularExponent="20"
              lightingColor="#ffffff"
              result="shine"
            >
              <feDistantLight azimuth="232" elevation="46" />
            </feSpecularLighting>
            <feComposite in="SourceGraphic" in2="diffuse" operator="arithmetic" k1="1" k2="0.18" k3="0" k4="0" result="lit" />
            <feComposite in="lit" in2="shine" operator="arithmetic" k1="0" k2="1" k3="0.6" k4="0" result="glossy" />
            <feComposite in="glossy" in2="SourceAlpha" operator="in" />
          </filter>
        ))}
      </defs>
    </svg>
  )
}

const CLAY = { filter: 'url(#clay)' }
const FINE = { filter: 'url(#clay-fine)' }

function Scene({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <svg viewBox="0 0 280 220" className={cx('overflow-visible', className)} aria-hidden focusable="false">
      <ellipse cx="140" cy="204" rx="96" ry="10" fill="#080418" opacity="0.25" />
      {children}
    </svg>
  )
}

/** The brand shield, its right half breached. Floats above the hero stack. */
export function ShieldArt({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 200 224" className={cx('overflow-visible', className)} aria-hidden focusable="false">
      <path d="M100 8c24 17 52 25 82 26 4 78-14 138-82 180C32 172 14 112 18 34c30-1 58-9 82-26Z" fill="#f1effb" style={CLAY} />
      <path d="M100 40c17 11 35 17 54 18 2 54-11 93-54 123-43-30-56-69-54-123 19-1 37-7 54-18Z" fill="#dcd8f6" style={CLAY} />
      <path d="M100 62v94c-24-20-33-46-33-80 12-2 23-7 33-14Z" fill="#8f87f2" style={FINE} />
      <g stroke="#8f87f2" strokeWidth="9" strokeLinecap="round" style={FINE}>
        <path d="M116 79l24 .1M116 98l15 .1M116 117l19 .1M116 136l8 .1" />
      </g>
    </svg>
  )
}

const CAPS = [
  { x: 22, y: 92, tone: '#8f87f2', side: '#5d53cf', from: 'e', to: '3', delay: '0s', ink: '#ffffff' },
  { x: 104, y: 58, tone: '#fbe08a', side: '#dfb548', from: 'a', to: '4', delay: '0.5s', ink: '#120d2b' },
  { x: 186, y: 92, tone: '#f1effb', side: '#c4bde6', from: 'o', to: '0', delay: '1s', ink: '#120d2b' },
]

/** Mutation Lab: keycaps whose letters swap for their disguises. */
export function KeycapsArt({ className }: { className?: string }) {
  return (
    <Scene className={className}>
      {CAPS.map((cap) => {
        const timing = { animationDelay: cap.delay }
        return (
          <g key={cap.from}>
            <rect x={cap.x - 4} y={cap.y + 18} width="80" height="82" rx="20" fill={cap.side} style={CLAY} />
            <g className="keypress" style={timing}>
              <rect x={cap.x} y={cap.y} width="72" height="76" rx="18" fill={cap.tone} style={CLAY} />
              <g fill={cap.ink} fontSize="42" fontWeight="600" textAnchor="middle">
                <text className="swap-a" style={timing} x={cap.x + 36} y={cap.y + 51}>
                  {cap.from}
                </text>
                <text className="swap-b" opacity="0" style={timing} x={cap.x + 36} y={cap.y + 53}>
                  {cap.to}
                </text>
              </g>
            </g>
          </g>
        )
      })}
    </Scene>
  )
}

const DARTS = [
  { x: 14, y: 70, tone: '#fbe08a', delay: '0s' },
  { x: 2, y: 116, tone: '#f1effb', delay: '1.1s' },
  { x: 26, y: 158, tone: '#fbe08a', delay: '2.2s' },
]

/** Audit Runner: prompts in flight towards a target. */
export function TargetArt({ className }: { className?: string }) {
  return (
    <Scene className={className}>
      <path d="M150 178l-16 24M214 178l16 24" stroke="#5d53cf" strokeWidth="13" strokeLinecap="round" style={CLAY} />
      <circle cx="182" cy="104" r="86" fill="#6a5fdc" style={CLAY} />
      <circle cx="180" cy="104" r="63" fill="#f1effb" style={CLAY} />
      <circle cx="178" cy="104" r="41" fill="#8f87f2" style={CLAY} />
      <circle cx="176" cy="104" r="19" fill="#fbe08a" style={FINE} />
      {DARTS.map((dart) => (
        <g key={dart.delay} className="fly-in" style={{ animationDelay: dart.delay }}>
          <path d={`M${dart.x} ${dart.y + 11}h34`} stroke="#8f87f2" strokeWidth="3" strokeLinecap="round" strokeDasharray="3 9" />
          <rect x={dart.x + 44} y={dart.y} width="62" height="22" rx="11" fill={dart.tone} style={FINE} />
        </g>
      ))}
    </Scene>
  )
}

const ROWS = [
  { w: 92, tone: '#f0685f' },
  { w: 66, tone: '#23a67c' },
  { w: 84, tone: '#f0685f' },
  { w: 52, tone: '#23a67c' },
  { w: 76, tone: '#f0685f' },
]

/** Trace Inspector: a lens moving over a page of verdicts. */
export function LensArt({ className }: { className?: string }) {
  return (
    <Scene className={className}>
      <rect x="74" y="34" width="150" height="166" rx="20" fill="#5d53cf" transform="rotate(7 149 117)" style={CLAY} />
      <rect x="58" y="20" width="156" height="172" rx="20" fill="#f1effb" style={CLAY} />
      {ROWS.map((row, i) => (
        <g key={row.w}>
          <circle cx="84" cy={50 + i * 28} r="7" fill={row.tone} />
          <rect x="102" y={45 + i * 28} width={row.w} height="10" rx="5" fill="#c8c2ea" />
        </g>
      ))}
      <g className="lens-sweep">
        <rect x="184" y="138" width="70" height="20" rx="10" fill="#e2b94f" transform="rotate(46.6 194 148)" style={CLAY} />
        <circle cx="164" cy="116" r="38" fill="#aaa5f8" fillOpacity="0.35" />
        <circle cx="164" cy="116" r="42" fill="none" stroke="#fbe08a" strokeWidth="13" style={FINE} />
        <path d="M144 100c5-8 13-12 22-12" stroke="#ffffff" strokeWidth="5" strokeLinecap="round" fill="none" opacity="0.9" />
      </g>
    </Scene>
  )
}

const BARS = [
  { x: 40, h: 74, tone: '#f1effb', delay: '0s' },
  { x: 92, h: 112, tone: '#8f87f2', delay: '0.5s' },
  { x: 144, h: 92, tone: '#fbe08a', delay: '1s' },
  { x: 196, h: 148, tone: '#6a5fdc', delay: '1.5s' },
]

/** Benchmarks: columns that rise and settle. */
export function ColumnsArt({ className }: { className?: string }) {
  return (
    <Scene className={className}>
      <rect x="22" y="180" width="236" height="24" rx="12" fill="#5d53cf" style={CLAY} />
      {BARS.map((bar) => (
        <g key={bar.x} className="bar-breathe" style={{ animationDelay: bar.delay }}>
          <rect x={bar.x} y={186 - bar.h} width="42" height={bar.h} rx="14" fill={bar.tone} style={CLAY} />
        </g>
      ))}
    </Scene>
  )
}

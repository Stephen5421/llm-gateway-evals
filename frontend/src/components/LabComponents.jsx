import React, { useEffect, useRef, useState } from 'react'
import { Box, Typography } from '@mui/material'

const SCRAMBLE_CHARS = '~<@>^=:][#@~)'

/**
 * ScrambleText (inspired by dqnamo.com/lab)
 * Reveals updated text through a brief encrypted character-scramble effect.
 */
export function ScrambleText({ text, mono = true, sx = {} }) {
  const target = String(text ?? '')
  const [display, setDisplay] = useState(target)
  const prevRef = useRef(target)

  useEffect(() => {
    if (prevRef.current === target) {
      setDisplay(target)
      return
    }
    prevRef.current = target
    let frame = 0
    const totalFrames = 10
    const timer = setInterval(() => {
      frame += 1
      const progress = frame / totalFrames
      const next = target
        .split('')
        .map((ch, idx) => {
          if (ch === ' ') return ' '
          if (idx / Math.max(1, target.length) <= progress) return ch
          return SCRAMBLE_CHARS[Math.floor(Math.random() * SCRAMBLE_CHARS.length)]
        })
        .join('')
      setDisplay(next)
      if (frame >= totalFrames) {
        clearInterval(timer)
        setDisplay(target)
      }
    }, 24)
    return () => clearInterval(timer)
  }, [target])

  return (
    <Box
      component="span"
      sx={{
        fontFamily: mono ? '"JetBrains Mono", monospace' : 'inherit',
        fontVariantNumeric: 'tabular-nums',
        ...sx,
      }}
    >
      {display}
    </Box>
  )
}

/**
 * LogoTraceLoader (inspired by dqnamo.com/lab)
 * Traced geometric SVG mark that animates its stroke while loading.
 */
export function LogoTraceLoader({ active = false, size = 18 }) {
  return (
    <Box
      component="svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      sx={{
        display: 'block',
        '& path': {
          strokeDasharray: 64,
          strokeDashoffset: active ? 64 : 0,
          animation: active ? 'traceDraw 1.1s linear infinite' : 'none',
        },
        '@keyframes traceDraw': {
          '0%': { strokeDashoffset: 64 },
          '50%': { strokeDashoffset: 0 },
          '100%': { strokeDashoffset: -64 },
        },
      }}
    >
      <path
        d="M12 2L20 7V17L12 22L4 17V7L12 2Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path
        d="M12 8V16M8 10L12 12L16 10"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Box>
  )
}

/**
 * TactileButton (inspired by dqnamo.com/lab)
 * Physical button with top highlight, firm edge shadow, compressible press depth, and smooth width.
 */
export function TactileButton({
  children,
  onClick,
  disabled = false,
  tone = 'neutral', // 'primary' | 'neutral' | 'danger' | 'accent'
  loading = false,
  icon = null,
  sx = {},
}) {
  const tones = {
    primary: {
      bg: '#F4F4F5',
      fg: '#09090B',
      border: '#D4D4D8',
      edge: '#71717A',
      hover: '#FFFFFF',
    },
    accent: {
      bg: '#10B981',
      fg: '#042F2E',
      border: '#34D399',
      edge: '#047857',
      hover: '#34D399',
    },
    danger: {
      bg: '#2A1215',
      fg: '#FCA5A5',
      border: 'rgba(248, 113, 113, 0.35)',
      edge: '#450A0A',
      hover: '#3B1519',
    },
    neutral: {
      bg: '#1E1E22',
      fg: '#E4E4E7',
      border: 'rgba(255,255,255,0.11)',
      edge: '#09090B',
      hover: '#27272C',
    },
  }
  const t = tones[tone] || tones.neutral

  return (
    <Box
      component="button"
      type="button"
      disabled={disabled || loading}
      onClick={onClick}
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 0.75,
        px: 1.5,
        py: 0.75,
        borderRadius: '8px',
        border: `1px solid ${t.border}`,
        bgcolor: t.bg,
        color: t.fg,
        fontFamily: 'inherit',
        fontSize: '0.78rem',
        fontWeight: 600,
        cursor: disabled || loading ? 'not-allowed' : 'pointer',
        opacity: disabled ? 0.5 : 1,
        boxShadow: `inset 0 1px 0 rgba(255,255,255,0.16), 0 2px 0 ${t.edge}`,
        transition: 'transform 90ms ease, box-shadow 90ms ease, background-color 140ms ease, width 180ms ease',
        whiteSpace: 'nowrap',
        userSelect: 'none',
        '&:hover:not(:disabled)': {
          bgcolor: t.hover,
        },
        '&:active:not(:disabled)': {
          transform: 'translateY(2px)',
          boxShadow: 'inset 0 1px 0 rgba(255,255,255,0.08), 0 0 0 transparent',
        },
        ...sx,
      }}
    >
      {loading ? <LogoTraceLoader active size={14} /> : icon}
      <span>{children}</span>
    </Box>
  )
}

/**
 * HoldToConfirmButton (inspired by dqnamo.com/lab)
 * Intentional destructive action that fills smoothly while held before triggering.
 */
export function HoldToConfirmButton({
  label = 'Hold to Reset',
  confirmLabel = 'Resetting...',
  durationMs = 650,
  disabled = false,
  onConfirm,
}) {
  const [progress, setProgress] = useState(0)
  const [holding, setHolding] = useState(false)
  const rafRef = useRef(null)
  const startRef = useRef(0)

  function cancelHold() {
    if (rafRef.current) cancelAnimationFrame(rafRef.current)
    rafRef.current = null
    setHolding(false)
    setProgress(0)
  }

  function startHold() {
    if (disabled) return
    setHolding(true)
    startRef.current = performance.now()
    const tick = (now) => {
      const pct = Math.min(1, (now - startRef.current) / durationMs)
      setProgress(pct)
      if (pct >= 1) {
        cancelHold()
        onConfirm?.()
        return
      }
      rafRef.current = requestAnimationFrame(tick)
    }
    rafRef.current = requestAnimationFrame(tick)
  }

  useEffect(() => () => rafRef.current && cancelAnimationFrame(rafRef.current), [])

  return (
    <Box
      component="button"
      type="button"
      disabled={disabled}
      onPointerDown={startHold}
      onPointerUp={cancelHold}
      onPointerLeave={cancelHold}
      onPointerCancel={cancelHold}
      onKeyDown={(e) => {
        if ((e.key === 'Enter' || e.key === ' ') && !disabled) onConfirm?.()
      }}
      title="Press and hold for ~0.7s to reset cache and traces"
      sx={{
        position: 'relative',
        overflow: 'hidden',
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        px: 1.5,
        py: 0.7,
        borderRadius: '8px',
        border: '1px solid rgba(248, 113, 113, 0.35)',
        bgcolor: '#1D1113',
        color: '#FCA5A5',
        fontFamily: '"JetBrains Mono", monospace',
        fontSize: '0.73rem',
        fontWeight: 600,
        cursor: disabled ? 'not-allowed' : 'pointer',
        userSelect: 'none',
        boxShadow: 'inset 0 1px 0 rgba(255,255,255,0.08), 0 2px 0 #09090B',
        transition: 'transform 90ms ease',
        '&:active:not(:disabled)': { transform: 'translateY(1px)' },
      }}
    >
      <Box
        sx={{
          position: 'absolute',
          inset: 0,
          width: `${progress * 100}%`,
          bgcolor: 'rgba(239, 68, 68, 0.45)',
          transition: holding ? 'none' : 'width 150ms ease',
          pointerEvents: 'none',
        }}
      />
      <Box component="span" sx={{ position: 'relative', zIndex: 1 }}>
        {progress >= 0.99 ? confirmLabel : holding ? `Hold (${Math.round(progress * 100)}%)` : label}
      </Box>
    </Box>
  )
}

/**
 * DetentThresholdControl (inspired by dqnamo.com/lab Detent Knob & Advanced Model Selector)
 * Mechanical notched threshold selector with tactile active detent.
 */
export function DetentThresholdControl({ value, onChange, notches = [0.7, 0.75, 0.8, 0.85, 0.9, 0.95] }) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 0.5,
        p: 0.5,
        borderRadius: '8px',
        bgcolor: '#09090B',
        border: '1px solid rgba(255,255,255,0.08)',
      }}
    >
      <Typography
        variant="caption"
        sx={{
          px: 0.75,
          fontFamily: '"JetBrains Mono", monospace',
          fontSize: '0.68rem',
          color: '#71717A',
          textTransform: 'uppercase',
          letterSpacing: 0.5,
        }}
      >
        Thr
      </Typography>
      {notches.map((n) => {
        const active = Math.abs(value - n) < 0.005
        return (
          <Box
            key={n}
            component="button"
            type="button"
            onClick={() => onChange(n)}
            sx={{
              px: 0.85,
              py: 0.35,
              border: 'none',
              borderRadius: '6px',
              fontFamily: '"JetBrains Mono", monospace',
              fontSize: '0.72rem',
              fontWeight: active ? 700 : 500,
              cursor: 'pointer',
              bgcolor: active ? '#27272A' : 'transparent',
              color: active ? '#FAFAFA' : '#71717A',
              boxShadow: active ? 'inset 0 1px 0 rgba(255,255,255,0.14), 0 1px 2px rgba(0,0,0,0.6)' : 'none',
              transition: 'all 120ms ease',
              '&:hover': { color: '#E4E4E7' },
            }}
          >
            {Math.round(n * 100)}%
          </Box>
        )
      })}
    </Box>
  )
}

/**
 * ScrollFadeList (inspired by dqnamo.com/lab)
 * Scroll container with soft top/bottom mask fades signaling overflow.
 */
export function ScrollFadeList({ children, sx = {} }) {
  return (
    <Box
      sx={{
        flex: 1,
        minHeight: 0,
        minWidth: 0,
        width: '100%',
        overflowY: 'auto',
        overflowX: 'hidden',
        pr: 0.5,
        maskImage: 'linear-gradient(to bottom, transparent 0px, black 10px, black calc(100% - 14px), transparent 100%)',
        WebkitMaskImage:
          'linear-gradient(to bottom, transparent 0px, black 10px, black calc(100% - 14px), transparent 100%)',
        '&::-webkit-scrollbar': { width: 5 },
        '&::-webkit-scrollbar-thumb': { bgcolor: 'rgba(255,255,255,0.12)', borderRadius: 4 },
        ...sx,
      }}
    >
      {children}
    </Box>
  )
}

/**
 * TelemetryTicket (inspired by dqnamo.com/lab Ticket & Receipt Printer)
 * Perforated telemetry slip with header metadata, dashed tear line, and answer body.
 */
export function TelemetryTicket({ badge, metaRows = [], matchedPrompt, body, footer }) {
  return (
    <Box
      sx={{
        position: 'relative',
        width: '100%',
        minWidth: 0,
        maxWidth: '100%',
        bgcolor: '#121215',
        border: '1px solid rgba(255,255,255,0.1)',
        borderRadius: '10px',
        overflow: 'hidden',
        animation: 'ticketSlide 220ms cubic-bezier(0.16, 1, 0.3, 1)',
        '@keyframes ticketSlide': {
          from: { opacity: 0, transform: 'translateY(-6px)' },
          to: { opacity: 1, transform: 'translateY(0)' },
        },
      }}
    >
      <Box sx={{ px: 1.75, py: 1.25, bgcolor: '#17171B', display: 'flex', flexDirection: 'column', gap: 0.75, minWidth: 0 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 1, minWidth: 0 }}>
          {badge}
          <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap', minWidth: 0 }}>
            {metaRows.map((m) => (
              <Typography
                key={m.label}
                variant="caption"
                sx={{ fontFamily: '"JetBrains Mono", monospace', fontSize: '0.7rem', color: '#A1A1AA' }}
              >
                <span style={{ color: '#71717A' }}>{m.label}:</span> {m.value}
              </Typography>
            ))}
          </Box>
        </Box>
        {matchedPrompt && (
          <Typography
            variant="caption"
            sx={{
              fontFamily: '"JetBrains Mono", monospace',
              fontSize: '0.71rem',
              color: '#34D399',
              overflowWrap: 'anywhere',
              wordBreak: 'break-word',
            }}
          >
            MATCH &rarr; &ldquo;{matchedPrompt}&rdquo;
          </Typography>
        )}
      </Box>

      {/* Perforated divider */}
      <Box sx={{ position: 'relative', height: 1, borderTop: '1px dashed rgba(255,255,255,0.14)' }}>
        <Box
          sx={{
            position: 'absolute',
            left: -6,
            top: -6,
            width: 12,
            height: 12,
            borderRadius: '50%',
            bgcolor: '#09090B',
            border: '1px solid rgba(255,255,255,0.1)',
          }}
        />
        <Box
          sx={{
            position: 'absolute',
            right: -6,
            top: -6,
            width: 12,
            height: 12,
            borderRadius: '50%',
            bgcolor: '#09090B',
            border: '1px solid rgba(255,255,255,0.1)',
          }}
        />
      </Box>

      <Box sx={{ px: 1.75, py: 1.5, minWidth: 0, overflowWrap: 'anywhere', wordBreak: 'break-word' }}>
        {body}
        {footer}
      </Box>
    </Box>
  )
}

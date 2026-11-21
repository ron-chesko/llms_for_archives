import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Button } from '@patternfly/react-core'

// ── On/off setting, shared by AppNav (button) and Tutorial (pointer) ──

const STORAGE_KEY = 'tutorial-enabled'
const CHANGE_EVENT = 'tutorial-enabled-change'
let fallbackValue: boolean | null = null

function readEnabled(): boolean {
  try {
    const v = localStorage.getItem(STORAGE_KEY)
    if (v !== null) return v !== 'false'
  } catch {
    // localStorage blocked; use the in-memory value
  }
  return fallbackValue ?? true
}

export function setTutorialEnabled(value: boolean) {
  fallbackValue = value
  try {
    localStorage.setItem(STORAGE_KEY, String(value))
  } catch {
    // localStorage blocked; fallbackValue keeps the setting for this page load
  }
  window.dispatchEvent(new Event(CHANGE_EVENT))
}

export function useTutorialEnabled(): boolean {
  const [enabled, setEnabled] = useState(readEnabled)
  useEffect(() => {
    const onChange = () => setEnabled(readEnabled())
    window.addEventListener(CHANGE_EVENT, onChange)
    return () => window.removeEventListener(CHANGE_EVENT, onChange)
  }, [])
  return enabled
}

// ── Pointer tutorial ──────────────────────────────────────────────────

export interface TutorialStep {
  id: string
  /** CSS selector of the element to point at; omit for a message-only step */
  target?: string
  text: string
  /** true once the user has done what this step asks */
  done: boolean
  /** optional steps show a Next button so the user can skip them */
  optional?: boolean
  /** where the arrow sits: left of the target (default) or above it pointing down */
  arrow?: 'left' | 'above'
}

const ACCENT = '#f0ab00'

// Part of the element that is on screen: its box cut down by every scrolling parent and by the window.
// Returns null when the element is scrolled out of view, so the highlight and arrow disappear.
function visibleRect(el: Element): DOMRect | null {
  const r = el.getBoundingClientRect()
  let top = r.top
  let left = r.left
  let bottom = r.bottom
  let right = r.right
  for (let p = el.parentElement; p; p = p.parentElement) {
    const st = getComputedStyle(p)
    if (/(auto|scroll|hidden|clip)/.test(st.overflow + st.overflowX + st.overflowY)) {
      const pr = p.getBoundingClientRect()
      top = Math.max(top, pr.top)
      left = Math.max(left, pr.left)
      bottom = Math.min(bottom, pr.bottom)
      right = Math.min(right, pr.right)
    }
  }
  top = Math.max(top, 0)
  left = Math.max(left, 0)
  bottom = Math.min(bottom, window.innerHeight)
  right = Math.min(right, window.innerWidth)
  if (right - left <= 0 || bottom - top <= 0) return null
  return new DOMRect(left, top, right - left, bottom - top)
}

function sameRect(a: DOMRect | null, b: DOMRect | null) {
  if (!a || !b) return a === b
  return a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height
}

export function Tutorial({ steps }: { steps: TutorialStep[] }) {
  const enabled = useTutorialEnabled()
  const [skipped, setSkipped] = useState<Set<string>>(new Set())
  const [rect, setRect] = useState<DOMRect | null>(null)

  const index = steps.findIndex(s => !s.done && !skipped.has(s.id))
  const step = index === -1 ? null : steps[index]
  const target = enabled ? step?.target : undefined

  // Follow the target element every frame so the pointer stays on it while the page scrolls or resizes
  useEffect(() => {
    if (!target) {
      setRect(null)
      return
    }
    let frame = 0
    let scrolled = false
    const update = () => {
      const el = document.querySelector(target)
      if (el) {
        if (!scrolled) {
          el.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
          scrolled = true
        }
        const r = visibleRect(el)
        setRect(prev => (sameRect(prev, r) ? prev : r))
      } else {
        setRect(null)
      }
      frame = requestAnimationFrame(update)
    }
    update()
    return () => cancelAnimationFrame(frame)
  }, [target])

  if (!enabled || !step) return null

  const isLast = index === steps.length - 1
  const onNext = () => {
    if (isLast) {
      setTutorialEnabled(false)
      setSkipped(new Set())
    } else {
      setSkipped(prev => new Set(prev).add(step.id))
    }
  }

  // Arrow placement: the step's choice, falling back to below-pointing-up when there is no room
  let placement: 'left' | 'above' | 'below' = step.arrow ?? 'left'
  if (rect && placement === 'left' && rect.left <= 56) placement = 'below'
  if (rect && placement === 'above' && rect.top <= 50) placement = 'below'
  const arrowPosition =
    !rect ? {}
    : placement === 'left' ? { top: rect.top + rect.height / 2 - 18, left: rect.left - 48 }
    : placement === 'above' ? { top: rect.top - 46, left: rect.left + rect.width / 2 - 15 }
    : { top: rect.bottom + 10, left: rect.left + Math.min(rect.width / 2, 40) - 15 }
  const arrowSymbol = placement === 'left' ? '➜' : placement === 'above' ? '⬇' : '⬆'
  const arrowAnimation =
    placement === 'left' ? 'tutorial-nudge-x' : placement === 'above' ? 'tutorial-nudge-down' : 'tutorial-nudge-y'

  return createPortal(
    <>
      <style>{`
        @keyframes tutorial-pulse {
          0%, 100% { box-shadow: 0 0 0 0 rgba(240, 171, 0, 0.6); }
          50% { box-shadow: 0 0 0 8px rgba(240, 171, 0, 0); }
        }
        @keyframes tutorial-nudge-x {
          0%, 100% { transform: translateX(0); }
          50% { transform: translateX(8px); }
        }
        @keyframes tutorial-nudge-y {
          0%, 100% { transform: translateY(0); }
          50% { transform: translateY(-8px); }
        }
        @keyframes tutorial-nudge-down {
          0%, 100% { transform: translateY(0); }
          50% { transform: translateY(8px); }
        }
      `}</style>

      {rect && (
        <>
          <div
            style={{
              position: 'fixed',
              top: rect.top - 6,
              left: rect.left - 6,
              width: rect.width + 12,
              height: rect.height + 12,
              border: `3px solid ${ACCENT}`,
              borderRadius: 6,
              pointerEvents: 'none',
              zIndex: 10000,
              animation: 'tutorial-pulse 1.4s ease-in-out infinite',
            }}
          />
          <div
            style={{
              position: 'fixed',
              ...arrowPosition,
              width: 30,
              textAlign: 'center',
              fontSize: 30,
              lineHeight: '36px',
              color: ACCENT,
              pointerEvents: 'none',
              zIndex: 10000,
              animation: `${arrowAnimation} 1s ease-in-out infinite`,
            }}
          >
            {arrowSymbol}
          </div>
        </>
      )}

      <div
        role="status"
        aria-live="polite"
        style={{
          position: 'fixed',
          top: 84,
          right: 16,
          width: 320,
          maxWidth: 'calc(100vw - 32px)',
          padding: '12px 14px',
          borderLeft: `4px solid ${ACCENT}`,
          borderRadius: 6,
          background: 'var(--pf-t--global--background--color--floating--default, #ffffff)',
          color: 'var(--pf-t--global--text--color--regular, #151515)',
          boxShadow: '0 4px 16px rgba(0, 0, 0, 0.2)',
          zIndex: 10001,
          fontSize: '0.9rem',
        }}
      >
        <div style={{ fontSize: '0.75rem', fontWeight: 600, opacity: 0.7, marginBottom: 4 }}>
          Tutorial · Step {index + 1} of {steps.length}
        </div>
        <div>{step.text}</div>
        {(step.optional || isLast) && (
          <div style={{ marginTop: 10, textAlign: 'right' }}>
            <Button variant="secondary" size="sm" onClick={onNext}>
              {isLast ? 'Finish' : 'Next'}
            </Button>
          </div>
        )}
      </div>
    </>,
    document.body,
  )
}

import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'

export interface Segment {
  index: number
  start_time: string
  end_time: string
  start_seconds: number
  end_seconds: number
  text: string
}

export interface TranscriptPaneHandle {
  scrollTo(seconds: number): void
}

interface TranscriptPaneProps {
  segments: Segment[]
  currentTimeSeconds: number
  onSegmentClick?: (seconds: number) => void
}

export const TranscriptPane = forwardRef<TranscriptPaneHandle, TranscriptPaneProps>(
  function TranscriptPane({ segments, currentTimeSeconds, onSegmentClick }, ref) {
    const containerRef = useRef<HTMLDivElement>(null)
    const segmentRefs = useRef<Record<number, HTMLDivElement | null>>({})

    const activeIndex = segments.findIndex(
      s => currentTimeSeconds >= s.start_seconds && currentTimeSeconds < s.end_seconds,
    )

    useEffect(() => {
      if (activeIndex < 0) return
      const el = segmentRefs.current[activeIndex]
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }, [activeIndex])

    useImperativeHandle(ref, () => ({
      scrollTo(seconds) {
        const idx = segments.findIndex(s => seconds >= s.start_seconds && seconds < s.end_seconds)
        const target = idx >= 0 ? idx : segments.findIndex(s => s.start_seconds >= seconds)
        if (target >= 0) {
          segmentRefs.current[target]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
        }
      },
    }))

    if (!segments.length) {
      return (
        <div style={{ padding: 16, color: 'var(--pf-v6-global--Color--200)', fontSize: '0.875rem' }}>
          Upload an SRT file to view the transcript.
        </div>
      )
    }

    return (
      <div
        ref={containerRef}
        style={{ padding: '8px 12px', fontSize: '0.8125rem', lineHeight: 1.6 }}
      >
        {segments.map((seg, i) => {
          const isActive = i === activeIndex
          return (
            <div
              key={seg.index}
              ref={el => { segmentRefs.current[i] = el }}
              onClick={() => onSegmentClick?.(seg.start_seconds)}
              style={{
                padding: '2px 6px',
                marginBottom: 2,
                borderRadius: 3,
                cursor: onSegmentClick ? 'pointer' : 'default',
                backgroundColor: isActive
                  ? 'var(--pf-v6-global--active-color--400)'
                  : 'transparent',
                color: isActive
                  ? 'var(--pf-v6-global--Color--light-100)'
                  : 'inherit',
                transition: 'background-color 0.2s',
              }}
            >
              <span
                style={{
                  fontSize: '0.7rem',
                  color: isActive
                    ? 'var(--pf-v6-global--Color--light-200)'
                    : 'var(--pf-v6-global--Color--200)',
                  marginRight: 6,
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                {seg.start_time.replace(',', '.')}
              </span>
              {seg.text}
            </div>
          )
        })}
      </div>
    )
  },
)

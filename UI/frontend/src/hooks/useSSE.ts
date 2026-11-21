import { useCallback, useEffect, useRef, useState } from 'react'

export interface ProgressPayload {
  step: string
  detail: string
  current: number
  total: number
  percent: number | null
  running: boolean
}

export interface SSEState {
  progress: ProgressPayload | null
  staleSteps: string[]
  connected: boolean
}

export function useSSE(
  sessionId: string | null,
  onStepDone?: (step: string, status: string) => void,
  onStaleSteps?: (steps: string[]) => void,
) {
  const [state, setState] = useState<SSEState>({
    progress: null,
    staleSteps: [],
    connected: false,
  })
  const esRef = useRef<EventSource | null>(null)
  const retryRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const connect = useCallback(() => {
    if (!sessionId) return
    if (esRef.current) esRef.current.close()

    const es = new EventSource(`/api/stream/${sessionId}`)
    esRef.current = es

    es.onopen = () => setState(s => ({ ...s, connected: true }))

    es.addEventListener('progress', (e: MessageEvent) => {
      const data: ProgressPayload = JSON.parse(e.data)
      setState(s => ({ ...s, progress: data }))
    })

    es.addEventListener('step_done', (e: MessageEvent) => {
      const { step, status } = JSON.parse(e.data)
      setState(s => ({ ...s, progress: null }))
      onStepDone?.(step, status)
    })

    es.addEventListener('step_stale', (e: MessageEvent) => {
      const { steps } = JSON.parse(e.data)
      setState(s => ({ ...s, staleSteps: steps }))
      onStaleSteps?.(steps)
    })

    es.addEventListener('close', () => {
      es.close()
      setState(s => ({ ...s, connected: false }))
    })

    es.onerror = () => {
      es.close()
      setState(s => ({ ...s, connected: false }))
      // Reconnect after 3 seconds
      retryRef.current = setTimeout(connect, 3000)
    }
  }, [sessionId, onStepDone, onStaleSteps])

  useEffect(() => {
    connect()
    return () => {
      esRef.current?.close()
      if (retryRef.current) clearTimeout(retryRef.current)
    }
  }, [connect])

  return state
}

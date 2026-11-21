import { useCallback, useEffect, useRef } from 'react'

export interface BatchStepEvent {
  interview: string
  step: string
  status: 'pending' | 'running' | 'done' | 'error' | 'skipped'
  error: string | null
}

export interface BatchDoneEvent {
  job_id: string
  total: number
}

export function useBatchSSE(
  jobId: string | null,
  onStepUpdate: (event: BatchStepEvent) => void,
  onDone?: (event: BatchDoneEvent) => void,
) {
  const esRef = useRef<EventSource | null>(null)
  const retryRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const onStepRef = useRef(onStepUpdate)
  const onDoneRef = useRef(onDone)
  onStepRef.current = onStepUpdate
  onDoneRef.current = onDone

  const connect = useCallback(() => {
    if (!jobId) return
    if (esRef.current) esRef.current.close()

    const es = new EventSource(`/api/stream/batch/${jobId}`)
    esRef.current = es

    es.addEventListener('batch_step', (e: MessageEvent) => {
      const data: BatchStepEvent = JSON.parse(e.data)
      onStepRef.current(data)
    })

    es.addEventListener('batch_done', (e: MessageEvent) => {
      const data: BatchDoneEvent = JSON.parse(e.data)
      onDoneRef.current?.(data)
      es.close()
    })

    es.addEventListener('close', () => {
      es.close()
    })

    es.onerror = () => {
      es.close()
      retryRef.current = setTimeout(connect, 4000)
    }
  }, [jobId])

  useEffect(() => {
    connect()
    return () => {
      esRef.current?.close()
      if (retryRef.current) clearTimeout(retryRef.current)
    }
  }, [connect])
}

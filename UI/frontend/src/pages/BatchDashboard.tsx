import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Dropdown,
  DropdownItem,
  DropdownList,
  Label,
  MenuToggle,
  Page,
  PageSection,
  Popover,
  Spinner,
  Stack,
  StackItem,
  Title,
} from '@patternfly/react-core'
import {
  CheckCircleIcon,
  ExclamationCircleIcon,
  ExportIcon,
  InProgressIcon,
  MinusIcon,
} from '@patternfly/react-icons'
import { useParams, Link } from 'react-router-dom'
import { AppNav } from '../components/AppNav'
import { useBatchSSE } from '../hooks/useBatchSSE'
import type { BatchStepEvent } from '../hooks/useBatchSSE'

const BATCH_STEPS = [
  'labeling', 'toc', 'chapterization', 'summarization',
  'questions', 'tuning', 'engagement', 'clips',
]

const STEP_LABELS: Record<string, string> = {
  labeling: 'Labeling',
  toc: 'TOC',
  chapterization: 'Chapters',
  summarization: 'Summary',
  questions: 'Questions',
  tuning: 'Tuning',
  engagement: 'Engagement',
  clips: 'Clips',
}

type CellStatus = 'pending' | 'running' | 'done' | 'error' | 'skipped'
type Matrix = Record<string, Record<string, { status: CellStatus; error: string | null }>>

interface Job {
  id: string
  status: string
  total: number
  completed: number
  created_at: string
  finished_at: string | null
}

function CellIcon({ status }: { status: CellStatus }) {
  if (status === 'done') return <CheckCircleIcon style={{ color: 'var(--pf-v6-global--success-color--100)' }} />
  if (status === 'running') return <InProgressIcon style={{ color: 'var(--pf-v6-global--info-color--100)' }} />
  if (status === 'error') return <ExclamationCircleIcon style={{ color: 'var(--pf-v6-global--danger-color--100)' }} />
  if (status === 'skipped') return <MinusIcon style={{ color: 'var(--pf-v6-global--Color--300)' }} />
  return <MinusIcon style={{ color: 'var(--pf-v6-global--Color--300)', opacity: 0.4 }} />
}

const JOB_STATUS_COLOR: Record<string, 'green' | 'blue' | 'red' | 'grey'> = {
  done: 'green', running: 'blue', error: 'red', cancelled: 'grey',
}

async function batchDownload(url: string, filename: string) {
  const r = await fetch(url)
  if (!r.ok) {
    const data = await r.json().catch(() => ({}))
    throw new Error((data as { error?: string }).error || `Export failed (${r.status})`)
  }
  const blob = await r.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

export default function BatchDashboard() {
  const { jobId } = useParams<{ jobId: string }>()
  const [job, setJob] = useState<Job | null>(null)
  const [matrix, setMatrix] = useState<Matrix>({})
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [retrying, setRetrying] = useState<string | null>(null) // "name/step"
  const [exportOpen, setExportOpen] = useState(false)
  const [exporting, setExporting] = useState<string | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)

  const matrixRef = useRef(matrix)
  matrixRef.current = matrix

  const load = useCallback(async () => {
    if (!jobId) return
    try {
      const r = await fetch(`/api/batch/${jobId}/status`)
      if (!r.ok) throw new Error('Failed to load job')
      const data = await r.json()
      setJob(data.job)
      setMatrix(data.matrix ?? {})
    } catch (e: unknown) {
      setLoadError(e instanceof Error ? e.message : 'Unknown error')
    } finally {
      setLoading(false)
    }
  }, [jobId])

  useEffect(() => { load() }, [load])

  const onStepUpdate = useCallback((event: BatchStepEvent) => {
    setMatrix(prev => ({
      ...prev,
      [event.interview]: {
        ...(prev[event.interview] ?? {}),
        [event.step]: { status: event.status, error: event.error },
      },
    }))
    if (event.status === 'done' || event.status === 'error') {
      // Refresh job progress counts
      fetch(`/api/batch/${jobId}/status`)
        .then(r => r.json())
        .then(data => setJob(data.job))
        .catch(() => {})
    }
  }, [jobId])

  const onDone = useCallback(() => {
    load() // full refresh when batch finishes
  }, [load])

  useBatchSSE(jobId ?? null, onStepUpdate, onDone)

  async function doExport(formatName: string) {
    if (!jobId) return
    setExportOpen(false)
    setExporting(formatName)
    setExportError(null)
    const label = jobId.slice(0, 8)
    const ext = formatName.startsWith('ohms_') ? 'zip' : 'csv'
    const url = `/api/batch/${jobId}/export/${formatName}`
    try {
      await batchDownload(url, `batch_${label}_${formatName}.${ext}`)
    } catch (e) {
      setExportError(e instanceof Error ? e.message : 'Export failed')
    } finally {
      setExporting(null)
    }
  }

  async function retryCell(interviewName: string, step: string) {
    const key = `${interviewName}/${step}`
    setRetrying(key)
    try {
      const r = await fetch(
        `/api/batch/${jobId}/interviews/${encodeURIComponent(interviewName)}/steps/${step}/retry`,
        { method: 'POST' },
      )
      if (!r.ok) {
        const data = await r.json()
        alert(data.error ?? 'Retry failed')
      }
    } finally {
      setRetrying(null)
    }
  }

  if (loading) return (
    <Page masthead={<AppNav />}>
      <PageSection><Spinner /></PageSection>
    </Page>
  )

  if (loadError) return (
    <Page masthead={<AppNav />}>
      <PageSection>
        <Alert variant="danger" title="Could not load batch job" isInline>{loadError}</Alert>
      </PageSection>
    </Page>
  )

  const interviews = Object.keys(matrix).sort()

  return (
    <Page masthead={<AppNav />}>
      <PageSection isFilled>
        <Stack hasGutter>
          <StackItem>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <Title headingLevel="h1" size="xl">Batch Job</Title>
              {job && (
                <Label color={JOB_STATUS_COLOR[job.status] ?? 'grey'}>
                  {job.status}
                </Label>
              )}
              <div style={{ marginLeft: 'auto' }}>
                <Dropdown
                  isOpen={exportOpen}
                  onOpenChange={setExportOpen}
                  toggle={(ref) => (
                    <MenuToggle
                      ref={ref}
                      onClick={() => setExportOpen(o => !o)}
                      isDisabled={!job || job.completed === 0 || !!exporting}
                      icon={exporting ? <Spinner size="sm" /> : <ExportIcon />}
                    >
                      {exporting ? 'Exporting…' : 'Export all'}
                    </MenuToggle>
                  )}
                >
                  <DropdownList>
                    <DropdownItem key="ohms_chapters" onClick={() => doExport('ohms_chapters')}>
                      OHMS XML — Chapters (ZIP)
                    </DropdownItem>
                    <DropdownItem key="ohms_clips" onClick={() => doExport('ohms_clips')}>
                      OHMS XML — Clips (ZIP)
                    </DropdownItem>
                    <DropdownItem key="ohms_both" onClick={() => doExport('ohms_both')}>
                      OHMS XML — Both (ZIP)
                    </DropdownItem>
                    <DropdownItem key="csv_chapters" onClick={() => doExport('csv_chapters')}>
                      CSV — Chapters
                    </DropdownItem>
                    <DropdownItem key="csv_clips" onClick={() => doExport('csv_clips')}>
                      CSV — Clips
                    </DropdownItem>
                    <DropdownItem key="csv_engagement" onClick={() => doExport('csv_engagement')}>
                      CSV — Engagement
                    </DropdownItem>
                  </DropdownList>
                </Dropdown>
              </div>
            </div>
            {exportError && (
              <Alert variant="danger" title={exportError} isInline style={{ marginTop: 8 }} />
            )}
            {job && (
              <div style={{ color: 'var(--pf-v6-global--Color--200)', fontSize: '0.875rem', marginTop: 4 }}>
                {job.completed} / {job.total} interviews completed
                {job.created_at && ` · Started ${new Date(job.created_at).toLocaleString()}`}
                <div style={{ marginTop: 4 }}>
                  Click an interview's name to see its outputs, or a green check to open that step. Finished steps
                  can be viewed while the rest of the batch is still running.
                </div>
              </div>
            )}
          </StackItem>

          {interviews.length === 0 ? (
            <StackItem>
              <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>
                No interview data yet.
              </div>
            </StackItem>
          ) : (
            <StackItem>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ borderCollapse: 'collapse', minWidth: 600 }}>
                  <thead>
                    <tr>
                      <th style={{ textAlign: 'left', padding: '6px 12px', borderBottom: '2px solid var(--pf-v6-global--BorderColor--100)', fontSize: '0.8rem', fontWeight: 700 }}>
                        Interview
                      </th>
                      {BATCH_STEPS.map(step => (
                        <th key={step} style={{ textAlign: 'center', padding: '6px 8px', borderBottom: '2px solid var(--pf-v6-global--BorderColor--100)', fontSize: '0.8rem', fontWeight: 700 }}>
                          {STEP_LABELS[step]}
                        </th>
                      ))}
                      <th style={{ padding: '6px 8px', borderBottom: '2px solid var(--pf-v6-global--BorderColor--100)' }} />
                    </tr>
                  </thead>
                  <tbody>
                    {interviews.map((name, idx) => {
                      const rowCells = matrix[name] ?? {}
                      const rowErrors = BATCH_STEPS.filter(s => rowCells[s]?.status === 'error')
                      return (
                        <tr key={name} style={{ background: idx % 2 === 0 ? 'transparent' : 'var(--pf-v6-global--BackgroundColor--200)' }}>
                          <td style={{ padding: '6px 12px', fontSize: '0.8rem', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            <Link to={`/batch/${jobId}/interview/${encodeURIComponent(name)}`} title={`View ${name}'s outputs`}>
                              {name}
                            </Link>
                          </td>
                          {BATCH_STEPS.map(step => {
                            const cell = rowCells[step] ?? { status: 'pending', error: null }
                            const isErr = cell.status === 'error'
                            const isRun = cell.status === 'running'
                            const retryKey = `${name}/${step}`
                            return (
                              <td key={step} style={{ textAlign: 'center', padding: '4px 8px' }}>
                                {isErr ? (
                                  <Popover
                                    headerContent="Step failed"
                                    bodyContent={<code style={{ fontSize: '0.75rem', whiteSpace: 'pre-wrap' }}>{cell.error ?? 'Unknown error'}</code>}
                                    footerContent={
                                      <Button
                                        variant="secondary"
                                        size="sm"
                                        isLoading={retrying === retryKey}
                                        isDisabled={!!retrying}
                                        onClick={() => retryCell(name, step)}
                                      >
                                        Retry
                                      </Button>
                                    }
                                  >
                                    <button style={{ background: 'none', border: 'none', cursor: 'pointer' }}>
                                      <CellIcon status={cell.status} />
                                    </button>
                                  </Popover>
                                ) : isRun ? (
                                  <Spinner size="sm" />
                                ) : cell.status === 'done' ? (
                                  <Link
                                    to={`/batch/${jobId}/interview/${encodeURIComponent(name)}?step=${step}`}
                                    title={`View ${STEP_LABELS[step]} output`}
                                    aria-label={`View ${STEP_LABELS[step]} output for ${name}`}
                                  >
                                    <CellIcon status={cell.status} />
                                  </Link>
                                ) : (
                                  <CellIcon status={cell.status} />
                                )}
                              </td>
                            )
                          })}
                          <td style={{ padding: '4px 8px' }}>
                            {rowErrors.length > 0 && (
                              <Button
                                variant="link"
                                size="sm"
                                isInline
                                isLoading={rowErrors.some(s => retrying === `${name}/${s}`)}
                                isDisabled={!!retrying}
                                onClick={() => rowErrors.forEach(s => retryCell(name, s))}
                              >
                                Retry all errors
                              </Button>
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </StackItem>
          )}

          <StackItem>
            <Link to="/batches">← All batches</Link>
          </StackItem>
        </Stack>
      </PageSection>
    </Page>
  )
}

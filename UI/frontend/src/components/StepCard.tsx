import { useEffect, useRef, useState } from 'react'
import {
  Button,
  Card,
  CardBody,
  CardHeader,
  CardTitle,
  Label,
  Progress,
  Spinner,
  Tooltip,
} from '@patternfly/react-core'
import { CheckCircleIcon, CogIcon, CodeIcon, ExclamationCircleIcon, InfoCircleIcon, ListIcon, StarIcon, SyncAltIcon } from '@patternfly/react-icons'
import { StepOutputRenderer } from './StepOutputRenderer'
import type { MetadataSchema } from './MetadataForm'
import type { VideoSource } from './StepOutputRenderer'
import type { ProgressPayload } from '../hooks/useSSE'

export type StepStatus = 'not_run' | 'running' | 'done' | 'stale' | 'error' | 'disabled'

export interface StepCardProps {
  stepId: string
  label: string
  description: string
  status: StepStatus
  output: unknown | null
  canRun: boolean
  activeProgress: ProgressPayload | null
  onOpenSettings: () => void
  onTimestampClick?: (seconds: number) => void
  interviewName?: string | null
  metadataSchema?: MetadataSchema
  videoSource?: VideoSource
}

interface BenchmarkInfo {
  loaded: boolean
  id?: number
  created_at?: string
  agreement?: { overall: number | null; by_field?: unknown } | null
}

const STATUS_COLOR: Record<StepStatus, 'grey' | 'blue' | 'green' | 'orange' | 'red'> = {
  not_run: 'grey',
  running: 'blue',
  done: 'green',
  stale: 'orange',
  error: 'red',
  disabled: 'grey',
}

const STATUS_LABEL: Record<StepStatus, string> = {
  not_run: 'Not Run',
  running: 'Running',
  done: 'Done',
  stale: 'Stale',
  error: 'Error',
  disabled: 'Disabled',
}

interface ProvenanceData {
  model: string
  total_cost_usd: number
  prompt_tokens: number
  completion_tokens: number
  generated_at: string
}

export function StepCard({
  stepId,
  label,
  description,
  status,
  output,
  canRun: _canRun,
  activeProgress,
  onOpenSettings,
  onTimestampClick,
  interviewName,
  metadataSchema,
  videoSource,
}: StepCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [isAdvanced, setIsAdvanced] = useState(false)
  const [provenance, setProvenance] = useState<ProvenanceData | null>(null)
  const [provenanceLoading, setProvenanceLoading] = useState(false)
  const [benchmarkInfo, setBenchmarkInfo] = useState<BenchmarkInfo>({ loaded: false })
  const [savingBenchmark, setSavingBenchmark] = useState(false)
  const benchmarkLoadedRef = useRef(false)

  async function loadProvenance() {
    if (provenance || provenanceLoading) return
    setProvenanceLoading(true)
    try {
      const r = await fetch(`/api/steps/${stepId}/provenance`)
      const data = await r.json()
      setProvenance(data.provenance || null)
    } finally {
      setProvenanceLoading(false)
    }
  }

  // Reset benchmark state when step moves out of done (e.g. re-run starts)
  useEffect(() => {
    if (status !== 'done') {
      benchmarkLoadedRef.current = false
      setBenchmarkInfo({ loaded: false })
    }
  }, [status])

  // Load benchmark status + agreement once when step reaches done
  useEffect(() => {
    if (status === 'done' && interviewName && !benchmarkLoadedRef.current) {
      benchmarkLoadedRef.current = true
      void refreshBenchmark()
    }
  }, [status, interviewName]) // eslint-disable-line react-hooks/exhaustive-deps

  async function refreshBenchmark() {
    if (!interviewName) return
    try {
      const enc = encodeURIComponent(interviewName)
      const [bRes, aRes] = await Promise.all([
        fetch(`/api/steps/${stepId}/benchmark?interview_name=${enc}`).then(r => r.json()),
        fetch(`/api/steps/${stepId}/agreement?interview_name=${enc}`).then(r => r.json()),
      ])
      setBenchmarkInfo({
        loaded: true,
        id: bRes.benchmark?.id,
        created_at: bRes.benchmark?.created_at,
        agreement: aRes.agreement ?? null,
      })
    } catch {
      setBenchmarkInfo({ loaded: true })
    }
  }

  async function handleSetBenchmark() {
    if (!interviewName) return
    setSavingBenchmark(true)
    try {
      await fetch(`/api/steps/${stepId}/benchmark`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ interview_name: interviewName }),
      })
      benchmarkLoadedRef.current = false
      await refreshBenchmark()
    } finally {
      setSavingBenchmark(false)
    }
  }

  const provenanceLabel = provenanceLoading
    ? 'Loading…'
    : provenance
      ? `${provenance.model} · $${provenance.total_cost_usd.toFixed(5)} · ${new Date(provenance.generated_at).toLocaleString()}`
      : 'Hover to load provenance'

  const isRunning = status === 'running'
  const isThisStepRunning = isRunning && activeProgress?.step?.toLowerCase() === stepId

  const statusIcon =
    status === 'done' ? <CheckCircleIcon style={{ color: 'var(--pf-v6-global--success-color--100)' }} /> :
    status === 'error' ? <ExclamationCircleIcon style={{ color: 'var(--pf-v6-global--danger-color--100)' }} /> :
    status === 'running' ? <Spinner size="sm" /> :
    status === 'stale' ? <SyncAltIcon style={{ color: 'var(--pf-v6-global--warning-color--100)' }} /> :
    null

  const canExpand = status === 'done' || status === 'stale' || status === 'running'

  return (
    <Card isCompact style={{ marginBottom: '8px' }}>
      <CardHeader
        onExpand={canExpand ? () => setExpanded(e => !e) : undefined}
        toggleButtonProps={canExpand ? { 'aria-label': `Toggle ${label}`, 'aria-expanded': expanded } : undefined}
        actions={{
          actions: (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Button
                variant="plain"
                aria-label={isAdvanced ? 'Switch to default view' : 'Switch to advanced view'}
                title={isAdvanced ? 'Default view' : 'Advanced (raw JSON)'}
                onClick={e => { e.stopPropagation(); setIsAdvanced(a => !a) }}
              >
                {isAdvanced ? <ListIcon /> : <CodeIcon />}
              </Button>
              {status === 'done' && (
                <Tooltip content={provenanceLabel} trigger="mouseenter focus">
                  <Button
                    variant="plain"
                    aria-label="Provenance info"
                    onClick={e => e.stopPropagation()}
                    onMouseEnter={loadProvenance}
                    onFocus={loadProvenance}
                  >
                    <InfoCircleIcon />
                  </Button>
                </Tooltip>
              )}
              {status === 'done' && interviewName && (() => {
                const agreement = benchmarkInfo.agreement
                const pct = agreement?.overall != null ? Math.round(agreement.overall * 100) : null
                const hasBenchmark = !!benchmarkInfo.id
                const starColor = hasBenchmark
                  ? 'var(--pf-v6-global--warning-color--100)'
                  : 'var(--pf-v6-global--Color--200)'
                const labelColor = pct == null ? 'grey' : pct >= 90 ? 'green' : pct >= 70 ? 'orange' : 'red'
                return (
                  <>
                    {hasBenchmark && pct != null && (
                      <Tooltip content={`Agreement with benchmark: ${pct}%`}>
                        <Label color={labelColor} isCompact style={{ cursor: 'default' }}>
                          {pct}% vs benchmark
                        </Label>
                      </Tooltip>
                    )}
                    <Tooltip content={hasBenchmark ? 'Update benchmark' : 'Set as benchmark'}>
                      <Button
                        variant="plain"
                        aria-label={hasBenchmark ? 'Update benchmark' : 'Set as benchmark'}
                        onClick={e => { e.stopPropagation(); void handleSetBenchmark() }}
                        isDisabled={savingBenchmark}
                      >
                        <StarIcon style={{ color: starColor }} />
                      </Button>
                    </Tooltip>
                  </>
                )
              })()}
              <Button
                variant="plain"
                aria-label="Open settings"
                title="Settings"
                onClick={e => { e.stopPropagation(); onOpenSettings() }}
                isDisabled={status === 'disabled'}
              >
                <CogIcon />
              </Button>
              <Label color={STATUS_COLOR[status]} icon={statusIcon}>
                {STATUS_LABEL[status]}
              </Label>
            </div>
          ),
          hasNoOffset: true,
        }}
      >
        <CardTitle>{label}</CardTitle>
        <span style={{ marginLeft: 8, color: 'var(--pf-v6-global--Color--200)', fontSize: '0.875rem' }}>
          {description}
        </span>
      </CardHeader>

      {expanded && (
        <CardBody>
          {isThisStepRunning && activeProgress && (
            <div style={{ marginBottom: 12 }}>
              <Progress
                value={activeProgress.percent ?? 0}
                title={activeProgress.detail}
                size="sm"
                aria-label={`${label} progress`}
              />
              <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)', marginTop: 4 }}>
                {activeProgress.detail}
                {activeProgress.total > 0 && ` (${activeProgress.current}/${activeProgress.total})`}
              </div>
            </div>
          )}
          <StepOutputRenderer
            stepId={stepId}
            output={output}
            isAdvanced={isAdvanced}
            onTimestampClick={onTimestampClick}
            metadataSchema={metadataSchema}
            videoSource={videoSource}
          />
        </CardBody>
      )}
    </Card>
  )
}

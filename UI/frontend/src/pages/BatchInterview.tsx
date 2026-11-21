import { useCallback, useEffect, useState } from 'react'
import {
  Alert,
  Button,
  Flex,
  FlexItem,
  FormSelect,
  FormSelectOption,
  Label,
  Page,
  PageSection,
  Spinner,
  Stack,
  StackItem,
  Title,
} from '@patternfly/react-core'
import { AngleDownIcon, AngleRightIcon, CodeIcon, ListIcon } from '@patternfly/react-icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AppNav } from '../components/AppNav'
import { StepOutputRenderer } from '../components/StepOutputRenderer'
import { useBatchSSE, type BatchStepEvent } from '../hooks/useBatchSSE'

// One interview in a batch: each step's status, and its output once the step is done.
// Updates live while the batch runs, so finished steps can be read before the rest are done.

type StepStatus = 'pending' | 'running' | 'done' | 'error' | 'skipped'

interface StepView {
  id: string
  status: StepStatus
  error: string | null
  output: unknown
}

interface InterviewOutputs {
  interview: string
  job_status: string
  source: 'live' | 'saved' | 'none'
  transcript_import: { source: string; words_per_minute: number } | null
  steps: StepView[]
}

const STEP_INFO: Record<string, { label: string; description: string }> = {
  labeling: { label: 'Labeling', description: 'Topic labeling' },
  toc: { label: 'TOC', description: 'Table of contents' },
  chapterization: { label: 'Chapters', description: 'Topic transitions' },
  summarization: { label: 'Summary', description: 'Interview and chapter summaries' },
  questions: { label: 'Questions', description: 'Interviewer question detection' },
  tuning: { label: 'Tuning', description: 'Scoring and regeneration' },
  engagement: { label: 'Engagement', description: 'Audience scoring' },
  clips: { label: 'Clips', description: 'Clip extraction' },
}

const STATUS_LABEL: Record<StepStatus, { text: string; color: 'green' | 'blue' | 'grey' | 'red' }> = {
  done: { text: 'Done', color: 'green' },
  running: { text: 'Running', color: 'blue' },
  pending: { text: 'Waiting', color: 'grey' },
  error: { text: 'Failed', color: 'red' },
  skipped: { text: 'Skipped', color: 'grey' },
}

async function fetchOutputs(jobId: string, name: string): Promise<InterviewOutputs> {
  const r = await fetch(`/api/batch/${jobId}/interviews/${encodeURIComponent(name)}/outputs`)
  const data = await r.json()
  if (!r.ok) throw new Error((data as { error?: string }).error || 'Could not load this interview')
  return data as InterviewOutputs
}

async function fetchInterviewNames(jobId: string): Promise<string[]> {
  const r = await fetch(`/api/batch/${jobId}/status`)
  if (!r.ok) return []
  const data = await r.json()
  return Object.keys(data.matrix ?? {}).sort()
}

function StepPanel({ step, open, onToggle }: { step: StepView; open: boolean; onToggle: () => void }) {
  const [raw, setRaw] = useState(false)
  const info = STEP_INFO[step.id] ?? { label: step.id, description: '' }
  const status = STATUS_LABEL[step.status] ?? STATUS_LABEL.pending
  const canOpen = step.status === 'done' || step.status === 'error'
  return (
    <div style={{ border: '1px solid var(--pf-v6-global--BorderColor--100)', borderRadius: 8, background: 'var(--pf-t--global--background--color--primary--default)' }}>
      <div
        role={canOpen ? 'button' : undefined}
        tabIndex={canOpen ? 0 : undefined}
        onClick={canOpen ? onToggle : undefined}
        onKeyDown={e => canOpen && e.key === 'Enter' && onToggle()}
        style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '10px 14px', cursor: canOpen ? 'pointer' : 'default' }}
      >
        <span style={{ width: 16, display: 'inline-flex' }}>
          {canOpen ? (open ? <AngleDownIcon /> : <AngleRightIcon />) : null}
        </span>
        <div style={{ flex: 1 }}>
          <div style={{ fontWeight: 600 }}>{info.label}</div>
          <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>{info.description}</div>
        </div>
        {open && step.status === 'done' && (
          <Button
            variant="plain"
            aria-label={raw ? 'Show formatted output' : 'Show raw JSON'}
            title={raw ? 'Formatted view' : 'Raw JSON'}
            icon={raw ? <ListIcon /> : <CodeIcon />}
            onClick={e => { e.stopPropagation(); setRaw(r => !r) }}
          />
        )}
        <Label color={status.color} isCompact icon={step.status === 'running' ? <Spinner size="sm" /> : undefined}>
          {status.text}
        </Label>
      </div>
      {open && (
        <div style={{ padding: '0 14px 14px 40px' }}>
          {step.status === 'error' ? (
            <Alert variant="danger" isInline title="This step failed">
              <code style={{ whiteSpace: 'pre-wrap', fontSize: '0.8rem' }}>{step.error ?? 'Unknown error'}</code>
            </Alert>
          ) : step.output == null ? (
            <div style={{ color: 'var(--pf-v6-global--Color--200)', fontSize: '0.85rem' }}>
              The output for this step isn't available. It may have been lost when the server restarted before the
              interview finished; retry the interview from the batch page to produce it again.
            </div>
          ) : (
            <StepOutputRenderer stepId={step.id} output={step.output} isAdvanced={raw} />
          )}
        </div>
      )}
    </div>
  )
}

export default function BatchInterview() {
  const { jobId = '', name = '' } = useParams<{ jobId: string; name: string }>()
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [openSteps, setOpenSteps] = useState<Set<string>>(() => new Set(searchParams.get('step') ? [searchParams.get('step')!] : []))

  useEffect(() => {
    const s = searchParams.get('step')
    setOpenSteps(new Set(s ? [s] : []))
  }, [name, searchParams])

  const outputsQ = useQuery({
    queryKey: ['batch-interview', jobId, name],
    queryFn: () => fetchOutputs(jobId, name),
    enabled: !!jobId && !!name,
    // Live events refresh it; polling is a fallback while the batch is running.
    refetchInterval: q => (q.state.data?.job_status === 'running' ? 5000 : false),
  })
  const namesQ = useQuery({ queryKey: ['batch-names', jobId], queryFn: () => fetchInterviewNames(jobId), enabled: !!jobId })

  const onStepUpdate = useCallback((event: BatchStepEvent) => {
    if (event.interview === name) qc.invalidateQueries({ queryKey: ['batch-interview', jobId, name] })
  }, [qc, jobId, name])
  const onDone = useCallback(() => qc.invalidateQueries({ queryKey: ['batch-interview', jobId, name] }), [qc, jobId, name])
  useBatchSSE(outputsQ.data?.job_status === 'running' ? jobId : null, onStepUpdate, onDone)

  const data = outputsQ.data
  const steps = data?.steps ?? []
  const doneCount = steps.filter(s => s.status === 'done').length
  const activeCount = steps.filter(s => s.status !== 'skipped').length
  const running = steps.find(s => s.status === 'running')
  const names = namesQ.data ?? []

  function toggle(id: string) {
    setOpenSteps(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }

  return (
    <Page masthead={<AppNav />}>
      <PageSection isFilled>
        <Stack hasGutter>
          <StackItem>
            <Link to={`/batch/${jobId}`}>← Back to batch</Link>
          </StackItem>
          <StackItem>
            <Flex alignItems={{ default: 'alignItemsCenter' }} justifyContent={{ default: 'justifyContentSpaceBetween' }}>
              <FlexItem>
                <Title headingLevel="h1" size="xl">{name}</Title>
                {data && (
                  <div style={{ fontSize: '0.875rem', color: 'var(--pf-v6-global--Color--200)', marginTop: 4 }}>
                    {doneCount} of {activeCount} steps done
                    {running ? ` · now running: ${STEP_INFO[running.id]?.label ?? running.id}` : ''}
                    {data.job_status === 'running' ? ' · updates automatically' : ''}
                  </div>
                )}
              </FlexItem>
              {names.length > 1 && (
                <FlexItem>
                  <FormSelect
                    aria-label="Switch interview"
                    value={name}
                    onChange={(_e, v) => navigate(`/batch/${jobId}/interview/${encodeURIComponent(v)}`)}
                    style={{ minWidth: 280 }}
                  >
                    {names.map(n => <FormSelectOption key={n} value={n} label={n} />)}
                  </FormSelect>
                </FlexItem>
              )}
            </Flex>
          </StackItem>

          {data?.transcript_import && (
            <StackItem>
              <Alert variant="warning" isInline isPlain title="Timestamps are estimated: this transcript was converted from a PDF">
                Times were estimated at {data.transcript_import.words_per_minute} words per minute and won't line up with the recording.
              </Alert>
            </StackItem>
          )}

          {outputsQ.isLoading && <StackItem><Spinner /></StackItem>}
          {outputsQ.error && (
            <StackItem><Alert variant="danger" isInline title={(outputsQ.error as Error).message} /></StackItem>
          )}

          {steps.map(step => (
            <StackItem key={step.id}>
              <StepPanel step={step} open={openSteps.has(step.id)} onToggle={() => toggle(step.id)} />
            </StackItem>
          ))}
        </Stack>
      </PageSection>
    </Page>
  )
}

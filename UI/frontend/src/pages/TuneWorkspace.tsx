import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  EmptyState,
  EmptyStateBody,
  FileUpload,
  Flex,
  FlexItem,
  Form,
  FormGroup,
  FormSelect,
  FormSelectOption,
  Label,
  Page,
  PageSection,
  Spinner,
  Stack,
  StackItem,
  TextInput,
  Title,
} from '@patternfly/react-core'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { StepCard, type StepStatus } from '../components/StepCard'
import { PresetManager } from '../components/PresetManager'
import { ExportModal } from '../components/ExportModal'
import { RunComparison } from '../components/RunComparison'
import { TranscriptPane, type TranscriptPaneHandle, type Segment } from '../components/TranscriptPane'
import { VideoPlayer, type VideoPlayerHandle } from '../components/VideoPlayer'
import { StepSettingsDrawer } from '../components/StepSettingsDrawer'
import { AppNav } from '../components/AppNav'
import { Tutorial, type TutorialStep } from '../components/Tutorial'
import { useSSE } from '../hooks/useSSE'
import { useRunHistory } from '../hooks/useRunHistory'
import type { MetadataSchema } from '../components/MetadataForm'
import { AngleDownIcon, AngleRightIcon } from '@patternfly/react-icons'
import { Link } from 'react-router-dom'
import { fetchProfiles } from '../profiles'

// ── Types ──────────────────────────────────────────────────────────────

interface SessionStep {
  id: string
  label: string
  description: string
  status: StepStatus
  is_stale: boolean
  has_output: boolean
  updated_at: string | null
}

interface SessionState {
  session_id: string
  interview_name: string | null
  steps: SessionStep[]
  metrics: unknown | null
  steps_enabled: Record<string, boolean>
  dev_mode: boolean
  doc_type: string
  doc_type_steps: string[]
  profile?: { slug: string; name: string; status: string }
  transcript_import?: TranscriptImport | null
}

/** Report from converting a PDF transcript (timing is estimated). */
interface TranscriptImport {
  source: string
  timing: string
  words_per_minute: number
  metadata: Record<string, string>
  speakers: Record<string, string>
  unresolved_labels: string[]
  word_count: number
  estimated_duration: string
  warnings: string[]
}

const IMPORT_META_LABELS: [string, string][] = [
  ['interviewee', 'Interviewee'],
  ['interviewer', 'Interviewer'],
  ['interview_date', 'Date'],
  ['interview_location', 'Location'],
  ['collection', 'Collection'],
]

function TranscriptImportNotice({ info }: { info: TranscriptImport }) {
  const facts = IMPORT_META_LABELS.filter(([k]) => info.metadata?.[k]).map(([k, label]) => `${label}: ${info.metadata[k]}`)
  const speakers = Object.values(info.speakers ?? {})
  return (
    <Alert variant="warning" isInline isExpandable title="Timestamps are estimated: this transcript was converted from a PDF">
      <p>
        {info.source} has no timings, so times were estimated at {info.words_per_minute} words per minute
        (about {info.estimated_duration} in total). They are fine for reading, chapters, summaries and scores,
        but they won't line up with the recording. Check clip and chapter times against the audio before publishing.
      </p>
      {facts.length > 0 && <p style={{ marginTop: 8 }}>Read from the PDF's cover page and given to the model as archivist-provided facts: {facts.join(' · ')}</p>}
      {speakers.length > 0 && <p style={{ marginTop: 8 }}>Speakers: {speakers.join(', ')}</p>}
      {info.unresolved_labels?.length > 0 && (
        <p style={{ marginTop: 8 }}>Speaker labels not matched to a name: {info.unresolved_labels.join(', ')}</p>
      )}
      {info.warnings?.map(w => <p key={w} style={{ marginTop: 8 }}>{w}</p>)}
    </Alert>
  )
}

interface DocType {
  name: string
  label: string
  description: string
  steps: string[]
  metadata_schema: MetadataSchema
  default_exporters: string[]
}

interface ModelOption {
  id: string
  label: string
  provider: 'anthropic' | 'openai'
}

interface StepPrompts {
  [stepId: string]: { sys?: string; user?: string; [k: string]: unknown }
}

// ── API helpers ────────────────────────────────────────────────────────

async function fetchSession(): Promise<SessionState> {
  const r = await fetch('/api/session/state')
  if (!r.ok) throw new Error('Failed to fetch session')
  return r.json()
}

async function fetchDocTypes(): Promise<DocType[]> {
  const r = await fetch('/api/doc-types')
  if (!r.ok) return []
  return r.json()
}

async function fetchModels(): Promise<ModelOption[]> {
  const r = await fetch('/api/models')
  if (!r.ok) return []
  return r.json()
}

async function fetchPrompts(): Promise<StepPrompts> {
  const r = await fetch('/api/steps/prompts')
  if (!r.ok) throw new Error('Failed to fetch prompts')
  return r.json()
}

async function fetchTranscript(): Promise<Segment[]> {
  const r = await fetch('/api/transcript/full')
  if (!r.ok) return []
  const data = await r.json()
  return data.segments ?? []
}

async function fetchStepOutput(stepId: string): Promise<unknown> {
  const r = await fetch(`/api/steps/${stepId}/output`)
  if (!r.ok) return null
  const data = await r.json()
  return data.output ?? null
}

async function runStep(stepId: string, prompts: { sys: string; user: string }): Promise<unknown> {
  const r = await fetch(`/api/steps/${stepId}/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sys_prompt: prompts.sys, user_prompt: prompts.user }),
  })
  const data = await r.json()
  if (!r.ok) throw new Error((data as { error?: string }).error || 'Step failed')
  return (data as { output?: unknown }).output
}

// ── Component ──────────────────────────────────────────────────────────

export default function TuneWorkspace() {
  const qc = useQueryClient()
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [stepOutputs, setStepOutputs] = useState<Record<string, unknown>>({})
  const [runningStep, setRunningStep] = useState<string | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const fetchedOutputsRef = useRef(new Set<string>())

  // Upload form state
  const [srtFile, setSrtFile] = useState<File | null>(null)
  const [localVideoFile, setLocalVideoFile] = useState<File | null>(null)
  const [docType, setDocType] = useState('interview')
  const [apiKey, setApiKey] = useState('')
  const [llmModel, setLlmModel] = useState('claude-opus-5-5')
  const [profileChoice, setProfileChoice] = useState<string | null>(null)
  const [blockSize, setBlockSize] = useState('23')
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [streamingUrl, setStreamingUrl] = useState('')
  const [stepsEnabled, setStepsEnabled] = useState({ questions: true, engagement: true, clips: true })

  // Video + transcript sync
  const [videoTime, setVideoTime] = useState(0)
  const playerRef = useRef<VideoPlayerHandle>(null)
  const transcriptRef = useRef<TranscriptPaneHandle>(null)

  // Settings drawer
  const [activeDrawerStep, setActiveDrawerStep] = useState<string | null>(null)
  const [drawerSys, setDrawerSys] = useState('')
  const [drawerUser, setDrawerUser] = useState('')

  // Run comparison + export
  const [showComparison, setShowComparison] = useState(false)
  const [showExport, setShowExport] = useState(false)

  // Pane collapse states
  const [uploadCollapsed, setUploadCollapsed] = useState(false)
  const [transcriptCollapsed, setTranscriptCollapsed] = useState(false)

  // Session + prompts + transcript + doc types queries
  const sessionQ = useQuery({ queryKey: ['session'], queryFn: fetchSession, refetchInterval: false })
  const docTypesQ = useQuery({ queryKey: ['doc-types'], queryFn: fetchDocTypes, refetchInterval: false })
  const modelsQ = useQuery({ queryKey: ['models'], queryFn: fetchModels, refetchInterval: false })
  const profilesQ = useQuery({ queryKey: ['profiles'], queryFn: fetchProfiles, refetchInterval: false })
  // Strip .srt extension to match the naming used by batch jobs
  const interviewName = (sessionQ.data?.interview_name ?? null)?.replace(/\.srt$/i, '') ?? null
  const runHistoryQ = useRunHistory(interviewName)
  const runs = runHistoryQ.data ?? []
  const promptsQ = useQuery({ queryKey: ['prompts'], queryFn: fetchPrompts, refetchInterval: false })
  const transcriptQ = useQuery({
    queryKey: ['transcript'],
    queryFn: fetchTranscript,
    enabled: !!sessionQ.data?.interview_name,
    refetchInterval: false,
  })

  const session = sessionQ.data
  const prompts = promptsQ.data ?? {}

  // Collection: the user's pick, else the session's current one
  const profiles = profilesQ.data ?? []
  const profileSlug = profileChoice ?? session?.profile?.slug ?? 'civil_rights'
  const chosenProfile = profiles.find(p => p.slug === profileSlug)

  const docTypes = docTypesQ.data ?? []
  const activeDocType = docTypes.find(dt => dt.name === (session?.doc_type ?? docType))
  const metadataSchema: MetadataSchema | undefined = activeDocType?.metadata_schema

  // Derive YouTube video ID from the URL stored in session (via upload)
  const youtubeVideoId: string | null = (() => {
    const url = youtubeUrl || streamingUrl
    if (!url) return null
    const m = url.match(/(?:v=|youtu\.be\/)([A-Za-z0-9_-]{11})/)
    return m ? m[1] : null
  })()

  const effectiveStreamingUrl = !youtubeVideoId && streamingUrl ? streamingUrl : null

  function onTimestampClick(seconds: number) {
    playerRef.current?.seekTo(seconds)
    transcriptRef.current?.scrollTo(seconds)
  }

  // SSE — refetch session when steps finish or go stale
  const handleStepDone = useCallback((step: string) => {
    qc.invalidateQueries({ queryKey: ['session'] })
    qc.invalidateQueries({ queryKey: ['runs', interviewName] })
    fetchStepOutput(step).then(out => setStepOutputs(s => ({ ...s, [step]: out })))
    setRunningStep(null)
  }, [qc, interviewName])

  const handleStaleSteps = useCallback(() => {
    qc.invalidateQueries({ queryKey: ['session'] })
  }, [qc])

  const sse = useSSE(
    session?.session_id ?? sessionId,
    handleStepDone,
    handleStaleSteps,
  )

  // Auto-fetch outputs for steps already done when the session loads (e.g. after page reload)
  useEffect(() => {
    if (!session) return
    for (const step of session.steps) {
      if ((step.status === 'done' || step.status === 'stale') && !fetchedOutputsRef.current.has(step.id)) {
        fetchedOutputsRef.current.add(step.id)
        fetchStepOutput(step.id).then(out => {
          if (out !== null) setStepOutputs(prev => ({ ...prev, [step.id]: out }))
        })
      }
    }
  }, [session]) // eslint-disable-line react-hooks/exhaustive-deps

  // Upload mutation
  const uploadMut = useMutation({
    mutationFn: async () => {
      if (!srtFile) throw new Error('No file selected')
      const fd = new FormData()
      fd.append('srt_file', srtFile)
      fd.append('api_key', apiKey)
      fd.append('llm_model', llmModel)
      fd.append('block_size', blockSize)
      fd.append('youtube_url', youtubeUrl || streamingUrl)
      fd.append('doc_type', docType)
      fd.append('profile_slug', profileSlug)
      fd.append('steps_enabled', JSON.stringify(stepsEnabled))
      const r = await fetch('/api/upload', { method: 'POST', body: fd })
      const data = await r.json()
      if (!r.ok) throw new Error((data as { error?: string }).error || 'Upload failed')
      return data as { session_id: string }
    },
    onSuccess: (data) => {
      setSessionId(data.session_id)
      setUploadError(null)
      setStepOutputs({})
      fetchedOutputsRef.current = new Set()
      setUploadCollapsed(true)
      qc.invalidateQueries({ queryKey: ['session'] })
      qc.invalidateQueries({ queryKey: ['prompts'] })
      qc.invalidateQueries({ queryKey: ['transcript'] })
    },
    onError: (err: Error) => setUploadError(err.message),
  })

  // Run a step
  const runStepMut = useMutation({
    mutationFn: ({ stepId, prompts }: { stepId: string; prompts: { sys: string; user: string } }) =>
      runStep(stepId, prompts),
    onMutate: ({ stepId }) => setRunningStep(stepId),
    onSuccess: (output, { stepId }) => {
      setStepOutputs(s => ({ ...s, [stepId]: output }))
      qc.invalidateQueries({ queryKey: ['session'] })
    },
    onError: () => setRunningStep(null),
  })

  function canRunStep(stepId: string): boolean {
    if (!session) return false
    const steps = session.steps
    const idx = steps.findIndex(s => s.id === stepId)
    if (idx <= 0) return true
    // Walk backwards past disabled steps to find the nearest active predecessor
    for (let i = idx - 1; i >= 0; i--) {
      if (steps[i].status !== 'disabled') {
        return steps[i].status === 'done' || steps[i].status === 'stale'
      }
    }
    return true // all predecessors are disabled
  }

  function getPromptFor(stepId: string): { sys: string; user: string } {
    const p = prompts[stepId] ?? {}
    return { sys: (p.sys as string) ?? '', user: (p.user as string) ?? '' }
  }

  function openDrawer(stepId: string) {
    const p = getPromptFor(stepId)
    setDrawerSys(p.sys)
    setDrawerUser(p.user)
    setActiveDrawerStep(stepId)
  }

  function closeDrawer() {
    setActiveDrawerStep(null)
  }

  const drawerStep = session?.steps.find(s => s.id === activeDrawerStep)

  const hasVideo = !!youtubeVideoId || !!effectiveStreamingUrl || !!localVideoFile
  const hasTranscript = (transcriptQ.data?.length ?? 0) > 0

  // ── Render ──────────────────────────────────────────────────────────

  const uploadSection = (
    <div style={{ padding: 16 }}>
      <Form isHorizontal>
        <FormGroup label="Collection" fieldId="collection">
          <Flex alignItems={{ default: 'alignItemsCenter' }} spaceItems={{ default: 'spaceItemsSm' }}>
            <FlexItem>
              <FormSelect
                id="collection"
                value={profileSlug}
                onChange={(_e, v) => setProfileChoice(v)}
                style={{ maxWidth: 320 }}
              >
                {(profiles.length ? profiles : [{ slug: profileSlug, name: session?.profile?.name ?? profileSlug }]).map(p => (
                  <FormSelectOption key={p.slug} value={p.slug} label={p.name} />
                ))}
              </FormSelect>
            </FlexItem>
            {chosenProfile?.status === 'draft' && (
              <FlexItem><Label color="orange" isCompact>Draft</Label></FlexItem>
            )}
            <FlexItem>
              <Link to={`/collections/${profileSlug}`}>View profile</Link>
            </FlexItem>
          </Flex>
          {chosenProfile?.status === 'draft' && (
            <div style={{ fontSize: 13, marginTop: 4, color: 'var(--pf-t--global--text--color--subtle)' }}>
              Drafts are fine for testing single interviews. Approve it on the Collections page before running a batch.
            </div>
          )}
        </FormGroup>
        <FormGroup label="Document type" fieldId="doc-type">
          <FormSelect
            id="doc-type"
            value={docType}
            onChange={(_e, v) => setDocType(v)}
            style={{ maxWidth: 240 }}
          >
            {(docTypes.length ? docTypes : [{ name: 'interview', label: 'Interview' }]).map(dt => (
              <FormSelectOption key={dt.name} value={dt.name} label={dt.label} />
            ))}
          </FormSelect>
        </FormGroup>
        <FormGroup label="Transcript" isRequired fieldId="srt-file" data-tour="srt-file">
          <FileUpload
            id="srt-file"
            value={srtFile ?? undefined}
            filename={srtFile?.name ?? ''}
            filenamePlaceholder="Drag and drop or click to upload an .srt or .pdf transcript"
            onFileInputChange={(_e, file) => setSrtFile(file)}
            onClearClick={() => setSrtFile(null)}
            browseButtonText="Browse"
            accept=".srt,.pdf"
          />
          {srtFile?.name.toLowerCase().endsWith('.pdf') && (
            <div style={{ fontSize: 13, marginTop: 4, color: 'var(--pf-t--global--text--color--subtle)' }}>
              PDFs are converted to a transcript when you load them. A PDF has no timings, so times will be estimated.
            </div>
          )}
        </FormGroup>
        <FormGroup label="API key" fieldId="api-key" data-tour="api-key">
          <TextInput
            id="api-key"
            type="password"
            value={apiKey}
            onChange={(_e, v) => setApiKey(v)}
            placeholder="Claude (sk-ant-…) or OpenAI (sk-…) key"
          />
        </FormGroup>
        <FormGroup label="Model" fieldId="llm-model">
          <FormSelect
            id="llm-model"
            value={llmModel}
            onChange={(_e, v) => setLlmModel(v)}
            style={{ maxWidth: 320 }}
          >
            {(modelsQ.data?.length ? modelsQ.data : [{ id: 'claude-opus-5-5', label: 'Claude Opus 5.5', provider: 'anthropic' as const }]).map(m => (
              <FormSelectOption key={m.id} value={m.id} label={m.label} />
            ))}
          </FormSelect>
        </FormGroup>
        <FormGroup label="Block size" fieldId="block-size">
          <TextInput
            id="block-size"
            type="number"
            value={blockSize}
            onChange={(_e, v) => setBlockSize(v)}
            style={{ maxWidth: 80 }}
          />
        </FormGroup>
        <FormGroup label="YouTube URL" fieldId="youtube-url" data-tour="youtube-url">
          <TextInput
            id="youtube-url"
            value={youtubeUrl}
            onChange={(_e, v) => setYoutubeUrl(v)}
            placeholder="https://youtu.be/…  (optional)"
          />
        </FormGroup>
        <FormGroup label="Streaming URL" fieldId="streaming-url">
          <TextInput
            id="streaming-url"
            value={streamingUrl}
            onChange={(_e, v) => setStreamingUrl(v)}
            placeholder="https://…/video.mp4  (optional)"
          />
        </FormGroup>
        <FormGroup label="Local video" fieldId="local-video">
          <input
            id="local-video"
            type="file"
            accept="video/*"
            onChange={e => setLocalVideoFile(e.target.files?.[0] ?? null)}
          />
        </FormGroup>
        {docType === 'interview' && (
          <FormGroup label="Optional steps" fieldId="steps-enabled">
            <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
              <Checkbox
                id="steps-questions"
                label="Questions"
                isChecked={stepsEnabled.questions}
                onChange={(_e, v) => setStepsEnabled(p => ({ ...p, questions: v }))}
              />
              <Checkbox
                id="steps-engagement"
                label="Engagement scoring"
                isChecked={stepsEnabled.engagement}
                onChange={(_e, v) => setStepsEnabled(p => ({ ...p, engagement: v }))}
              />
              <Checkbox
                id="steps-clips"
                label="Clip extraction"
                isChecked={stepsEnabled.clips}
                onChange={(_e, v) => setStepsEnabled(p => ({ ...p, clips: v }))}
              />
            </div>
          </FormGroup>
        )}
        <FormGroup fieldId="upload-btn">
          <Button
            data-tour="upload-btn"
            variant="primary"
            isDisabled={!srtFile || uploadMut.isPending}
            isLoading={uploadMut.isPending}
            onClick={() => uploadMut.mutate()}
          >
            {session?.interview_name ? 'Re-upload' : 'Load interview'}
          </Button>
        </FormGroup>
      </Form>
      {uploadError && (
        <Alert variant="danger" title="Upload failed" isInline style={{ marginTop: 8 }}>
          {uploadError}
        </Alert>
      )}
    </div>
  )

  const docTypeStepIds = new Set(session?.doc_type_steps ?? [])
  const visibleSteps = session?.steps.filter(
    step => docTypeStepIds.size === 0 || docTypeStepIds.has(step.id)
  ) ?? []

  const videoSource = { youtubeVideoId, streamingUrl: effectiveStreamingUrl, localFile: localVideoFile }

  // Tutorial: the pointer moves to the first step whose done is false
  const interviewLoaded = !!session?.interview_name
  const firstStep = visibleSteps[0]
  const firstStepDone = !!firstStep && (firstStep.status === 'done' || firstStep.status === 'stale')
  const tutorialSteps: TutorialStep[] = [
    {
      id: 'srt-file',
      target: '[data-tour="srt-file"] button',
      text: 'Click Browse and choose the transcript of an interview, as an .srt or a .pdf file.',
      done: interviewLoaded || !!srtFile,
    },
    {
      id: 'api-key',
      target: '[data-tour="api-key"] input',
      text: 'Paste your API key here: a Claude key starting with sk-ant- or an OpenAI key starting with sk-. The key has to come from the same company as the model picked in Model below.',
      done: interviewLoaded || apiKey.trim().length > 0,
    },
    {
      id: 'youtube-url',
      target: '[data-tour="youtube-url"] input',
      text: 'Optional: paste the YouTube link of the interview so the video plays next to the transcript. Click Next to skip.',
      done: interviewLoaded || youtubeUrl.trim().length > 0,
      optional: true,
    },
    {
      id: 'upload-btn',
      target: '[data-tour="upload-btn"]',
      text: 'Click Load interview to load the transcript into the pipeline.',
      done: interviewLoaded,
    },
    {
      id: 'open-settings',
      target: '[aria-label="Open settings"]',
      text: `Click the gear on the ${firstStep?.label ?? 'first'} step to open its prompts.`,
      done: firstStepDone || activeDrawerStep !== null,
      arrow: 'above',
    },
    {
      id: 'run-step',
      target: '[data-tour="run-step"]',
      text: 'Click Run this step. When it finishes, the output appears in the step card on the left.',
      done: firstStepDone,
    },
    {
      id: 'next-steps',
      text: 'Each step unlocks once the step above it finishes. Open the gear on the next step and click Run this step to keep going, then click Export at the top to download the results.',
      done: false,
    },
  ]

  const stepCards = session?.interview_name ? (
    visibleSteps.map(step => {
      const effectiveStatus: StepStatus = runningStep === step.id ? 'running' : step.status
      return (
        <StackItem key={step.id}>
          <StepCard
            stepId={step.id}
            label={step.label}
            description={step.description}
            status={effectiveStatus}
            output={stepOutputs[step.id] ?? null}
            canRun={canRunStep(step.id)}
            activeProgress={sse.progress?.step === step.id ? sse.progress : null}
            onOpenSettings={() => openDrawer(step.id)}
            onTimestampClick={onTimestampClick}
            interviewName={interviewName}
            metadataSchema={metadataSchema}
            videoSource={videoSource}
          />
        </StackItem>
      )
    })
  ) : (
    <StackItem>
      <EmptyState variant="lg" titleText="No interview loaded" headingLevel="h2">
        <EmptyStateBody>Upload an SRT file above to get started.</EmptyStateBody>
      </EmptyState>
    </StackItem>
  )

  const settingsPanel = activeDrawerStep && drawerStep ? (
    <StepSettingsDrawer
      stepId={activeDrawerStep}
      stepLabel={drawerStep.label}
      sysPrompt={drawerSys}
      userPrompt={drawerUser}
      extraPrompts={
        activeDrawerStep === 'engagement'
          ? (prompts['engagement'] as Record<string, unknown>) ?? undefined
          : activeDrawerStep === 'clips'
          ? (prompts['clips'] as Record<string, unknown>) ?? undefined
          : undefined
      }
      canRun={canRunStep(activeDrawerStep)}
      isRunning={runningStep === activeDrawerStep}
      onSysChange={setDrawerSys}
      onUserChange={setDrawerUser}
      onRun={() => runStepMut.mutate({ stepId: activeDrawerStep, prompts: { sys: drawerSys, user: drawerUser } })}
      onClose={closeDrawer}
    />
  ) : null

  const compareRuns = runs.slice(0, 2)

  return (
    <Page masthead={<AppNav />}>
      <Tutorial steps={tutorialSteps} />
      <PageSection
        isFilled
        padding={{ default: 'noPadding' }}
        style={{ display: 'flex', flexDirection: 'column', minHeight: 0, overflow: 'hidden' }}
      >
        {/* Header strip — flexShrink:0 so it never gets squashed */}
        <div style={{ padding: '12px 20px', borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)', flexShrink: 0 }}>
          <Stack hasGutter>
            <StackItem>
              <Title headingLevel="h1" size="xl">Tune Workspace</Title>
              <div style={{ color: 'var(--pf-v6-global--Color--200)', marginTop: 2, fontSize: '0.875rem' }}>
                {session?.interview_name ?? 'Run the pipeline on one interview, edit prompts, save a preset.'}
              </div>
            </StackItem>
            {session?.transcript_import && (
              <StackItem>
                <TranscriptImportNotice info={session.transcript_import} />
              </StackItem>
            )}
            {session && (
              <StackItem>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <PresetManager onLoaded={() => {
                    qc.invalidateQueries({ queryKey: ['prompts'] })
                    qc.invalidateQueries({ queryKey: ['session'] })
                  }} />
                  {runs.length >= 2 && (
                    <Button variant="secondary" onClick={() => setShowComparison(true)}>
                      Compare runs
                    </Button>
                  )}
                  <Button variant="secondary" onClick={() => setShowExport(true)}>
                    Export
                  </Button>
                </div>
              </StackItem>
            )}
          </Stack>
        </div>

        {/* Stacked body — import → transcript → pipeline; fills whatever the header strip left */}
        <Flex
          direction={{ default: 'column' }}
          style={{ flex: 1, minHeight: 0, overflow: 'hidden' }}
          flexWrap={{ default: 'nowrap' }}
        >
          {/* Pane 1 — Import form (always present, collapsible) */}
          <FlexItem
            style={{
              flexShrink: 0,
              height: uploadCollapsed ? 36 : 240,
              overflow: 'hidden',
              borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)',
              display: 'flex',
              flexDirection: 'column',
              transition: 'height 0.2s ease',
            }}
          >
            <button
              onClick={() => setUploadCollapsed(c => !c)}
              style={{
                all: 'unset',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                padding: '6px 12px',
                cursor: 'pointer',
                background: 'var(--pf-v6-global--BackgroundColor--200)',
                borderBottom: uploadCollapsed ? 'none' : '1px solid var(--pf-v6-global--BorderColor--100)',
                flexShrink: 0,
                fontSize: '0.8rem',
                fontWeight: 500,
                color: 'var(--pf-v6-global--Color--100)',
                width: '100%',
                boxSizing: 'border-box',
              }}
            >
              {uploadCollapsed ? <AngleRightIcon /> : <AngleDownIcon />}
              <span style={{ marginLeft: 2 }}>Import</span>
            </button>
            <div style={{ flex: 1, overflowY: 'auto' }}>
              {uploadSection}
            </div>
          </FlexItem>

          {/* Pane 2 — Transcript + video (only when loaded, collapsible) */}
          {(hasVideo || hasTranscript) && (
            <FlexItem
              style={{
                flexShrink: 0,
                height: transcriptCollapsed ? 36 : 260,
                overflow: 'hidden',
                borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)',
                display: 'flex',
                flexDirection: 'column',
                transition: 'height 0.2s ease',
              }}
            >
              <button
                onClick={() => setTranscriptCollapsed(c => !c)}
                style={{
                  all: 'unset',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  padding: '6px 12px',
                  cursor: 'pointer',
                  background: 'var(--pf-v6-global--BackgroundColor--200)',
                  borderBottom: transcriptCollapsed ? 'none' : '1px solid var(--pf-v6-global--BorderColor--100)',
                  flexShrink: 0,
                  fontSize: '0.8rem',
                  fontWeight: 500,
                  color: 'var(--pf-v6-global--Color--100)',
                  width: '100%',
                  boxSizing: 'border-box',
                }}
              >
                {transcriptCollapsed ? <AngleRightIcon /> : <AngleDownIcon />}
                <span style={{ marginLeft: 2 }}>Transcript</span>
                {session?.transcript_import && (
                  <Label color="orange" isCompact style={{ marginLeft: 8 }}>Estimated times</Label>
                )}
              </button>
              {!transcriptCollapsed && (
                <div style={{ flex: 1, overflow: 'auto', display: 'flex', flexDirection: 'column' }}>
                  {hasVideo && (
                    <VideoPlayer
                      ref={playerRef}
                      youtubeVideoId={youtubeVideoId}
                      streamingUrl={effectiveStreamingUrl}
                      localFile={localVideoFile}
                      onTimeUpdate={setVideoTime}
                    />
                  )}
                  {transcriptQ.isLoading ? (
                    <div style={{ padding: 16 }}><Spinner size="sm" /></div>
                  ) : (
                    <TranscriptPane
                      ref={transcriptRef}
                      segments={transcriptQ.data ?? []}
                      currentTimeSeconds={videoTime}
                      onSegmentClick={seconds => playerRef.current?.seekTo(seconds)}
                    />
                  )}
                </div>
              )}
            </FlexItem>
          )}

          {/* Pane 3 — Pipeline steps + settings panel side-by-side; guaranteed at least 200px */}
          <FlexItem grow={{ default: 'grow' }} style={{ minHeight: 200, overflow: 'hidden' }}>
            <div style={{ display: 'flex', height: '100%' }}>
              {/* Step cards — shrinks horizontally when settings panel is open */}
              <div style={{ flex: 1, overflowY: 'auto', minWidth: 0 }}>
                <Stack style={{ padding: 16 }}>
                  {sessionQ.isLoading ? (
                    <StackItem><Spinner /></StackItem>
                  ) : sessionQ.isError ? (
                    <StackItem><Alert variant="danger" title="Could not load session" isInline /></StackItem>
                  ) : (
                    stepCards
                  )}
                </Stack>
              </div>

              {/* Settings panel — appears to the right, pushes step cards rather than overlaying */}
              {settingsPanel && (
                <div style={{
                  width: 380,
                  flexShrink: 0,
                  borderLeft: '1px solid var(--pf-v6-global--BorderColor--100)',
                  overflowY: 'auto',
                  background: 'var(--pf-v6-global--BackgroundColor--100)',
                }}>
                  {settingsPanel}
                </div>
              )}
            </div>
          </FlexItem>
        </Flex>
      </PageSection>

      {showExport && (
        <ExportModal onClose={() => setShowExport(false)} estimatedTiming={!!session?.transcript_import} />
      )}

      {showComparison && interviewName && compareRuns.length >= 2 && (
        <RunComparison
          runAId={compareRuns[1].id}
          runBId={compareRuns[0].id}
          interviewName={interviewName}
          onClose={() => setShowComparison(false)}
        />
      )}
    </Page>
  )
}

import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Card,
  CardBody,
  CardTitle,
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
  Switch,
  TextInput,
  Title,
} from '@patternfly/react-core'
import { Link, useNavigate } from 'react-router-dom'
import { AppNav } from '../components/AppNav'
import { PresetManager } from '../components/PresetManager'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { fetchProfiles } from '../profiles'

interface ModelOption {
  id: string
  label: string
  provider: 'anthropic' | 'openai'
}

async function fetchModels(): Promise<ModelOption[]> {
  const r = await fetch('/api/models')
  return r.ok ? r.json() : []
}

async function fetchSessionProfile(): Promise<{ slug: string }> {
  const r = await fetch('/api/session/profile')
  return r.ok ? r.json() : { slug: 'civil_rights' }
}

interface EstimateResult {
  estimated_cost_usd: number
  estimated_minutes: number
  interview_count: number
  note: string
  per_step: Array<{
    step: string
    enabled: boolean
    est_cost_usd: number
    est_minutes: number
  }>
}

const OPTIONAL_STEPS = ['questions', 'engagement', 'clips']
const ALL_STEPS = ['labeling', 'toc', 'chapterization', 'summarization', 'questions', 'tuning', 'engagement', 'clips']

const STEP_LABELS: Record<string, string> = {
  labeling: 'Labeling',
  toc: 'Table of Contents',
  chapterization: 'Chapterization',
  summarization: 'Summarization',
  questions: 'Questions',
  tuning: 'Tuning',
  engagement: 'Engagement Scoring',
  clips: 'Clip Extraction',
}

export default function RunDashboard() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [files, setFiles] = useState<File[]>([])
  const [stepsEnabled, setStepsEnabled] = useState<Record<string, boolean>>(
    Object.fromEntries(ALL_STEPS.map(s => [s, true]))
  )
  const [estimate, setEstimate] = useState<EstimateResult | null>(null)
  const [estimating, setEstimating] = useState(false)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Collection, key and model for this batch
  const profilesQ = useQuery({ queryKey: ['profiles'], queryFn: fetchProfiles })
  const sessionProfileQ = useQuery({ queryKey: ['session-profile'], queryFn: fetchSessionProfile })
  const modelsQ = useQuery({ queryKey: ['models'], queryFn: fetchModels })
  const [profileChoice, setProfileChoice] = useState<string | null>(null)
  const [apiKey, setApiKey] = useState('')
  const [llmModel, setLlmModel] = useState('claude-opus-5-5')
  const profiles = profilesQ.data ?? []
  const profileSlug = profileChoice ?? sessionProfileQ.data?.slug ?? 'civil_rights'
  const chosenProfile = profiles.find(p => p.slug === profileSlug)
  const isDraft = chosenProfile?.status === 'draft'

  const fetchEstimate = useCallback(async (fileCount: number, enabled: Record<string, boolean>) => {
    if (fileCount === 0) { setEstimate(null); return }
    setEstimating(true)
    try {
      const r = await fetch('/api/batch/estimate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ interview_count: fileCount, steps_enabled: enabled }),
      })
      if (r.ok) setEstimate(await r.json())
    } catch {
      // ignore estimate errors
    } finally {
      setEstimating(false)
    }
  }, [])

  useEffect(() => {
    fetchEstimate(files.length, stepsEnabled)
  }, [files.length, stepsEnabled, fetchEstimate])

  function handleFilesChange(e: React.ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(e.target.files ?? [])
    setFiles(prev => {
      const names = new Set(prev.map(f => f.name))
      return [...prev, ...selected.filter(f => !names.has(f.name))]
    })
    e.target.value = ''
  }

  function removeFile(name: string) {
    setFiles(prev => prev.filter(f => f.name !== name))
  }

  function toggleStep(step: string, val: boolean) {
    setStepsEnabled(prev => ({ ...prev, [step]: val }))
  }

  async function handleStart() {
    if (files.length === 0) return
    setStarting(true)
    setError(null)
    try {
      const fd = new FormData()
      for (const f of files) fd.append('srt_files', f)
      fd.append('profile_slug', profileSlug)
      fd.append('llm_model', llmModel)
      fd.append('steps_enabled', JSON.stringify(stepsEnabled))
      if (apiKey.trim()) fd.append('api_key', apiKey.trim())
      const r = await fetch('/api/batch/start', { method: 'POST', body: fd })
      const data = await r.json()
      if (!r.ok) throw new Error(data.error ?? 'Failed to start batch')
      navigate(`/batch/${data.job_id}`)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Unknown error')
    } finally {
      setStarting(false)
    }
  }

  return (
    <Page masthead={<AppNav />}>
      <PageSection isFilled>
        <Stack hasGutter>
          <StackItem>
            <Title headingLevel="h1" size="xl">Run Batch</Title>
            <div style={{ color: 'var(--pf-v6-global--Color--200)', marginTop: 2, fontSize: '0.875rem' }}>
              Select a preset, add transcripts (.srt or .pdf), and start a batch run.
            </div>
          </StackItem>

          {/* Section 1 — Preset */}
          <StackItem>
            <Card>
              <CardTitle>1 — Settings</CardTitle>
              <CardBody>
                <Stack hasGutter>
                  <StackItem>
                    <Form isHorizontal style={{ maxWidth: 760 }}>
                      <FormGroup label="Collection" fieldId="run-collection">
                        <Flex alignItems={{ default: 'alignItemsCenter' }} spaceItems={{ default: 'spaceItemsSm' }}>
                          <FlexItem>
                            <FormSelect id="run-collection" value={profileSlug} style={{ minWidth: 300 }}
                              onChange={(_e, v) => setProfileChoice(v)}>
                              {(profiles.length ? profiles : [{ slug: profileSlug, name: profileSlug }]).map(p => (
                                <FormSelectOption key={p.slug} value={p.slug} label={p.name} />
                              ))}
                            </FormSelect>
                          </FlexItem>
                          {chosenProfile && (
                            <FlexItem>
                              {isDraft
                                ? <Label color="orange" isCompact>Draft</Label>
                                : <Label color="green" isCompact>Approved</Label>}
                            </FlexItem>
                          )}
                          <FlexItem><Link to={`/collections/${profileSlug}`}>View profile</Link></FlexItem>
                        </Flex>
                        {isDraft && (
                          <div style={{ fontSize: '0.8rem', marginTop: 4, color: 'var(--pf-t--global--text--color--status--warning--default)' }}>
                            This collection is a draft. Approve it on the Collections page before running a batch.
                          </div>
                        )}
                      </FormGroup>
                      <FormGroup label="API key" fieldId="run-api-key">
                        <TextInput id="run-api-key" type="password" value={apiKey} onChange={(_e, v) => setApiKey(v)}
                          placeholder="Claude (sk-ant-…) or OpenAI (sk-…) key" />
                        <div style={{ fontSize: '0.8rem', marginTop: 4, color: 'var(--pf-v6-global--Color--200)' }}>
                          Leave blank to use the key you entered on the Tune page. Keys are never saved.
                        </div>
                      </FormGroup>
                      <FormGroup label="Model" fieldId="run-model">
                        <FormSelect id="run-model" value={llmModel} onChange={(_e, v) => setLlmModel(v)} style={{ maxWidth: 320 }}>
                          {(modelsQ.data?.length ? modelsQ.data : [{ id: 'claude-opus-5-5', label: 'Claude Opus 5.5', provider: 'anthropic' as const }]).map(m => (
                            <FormSelectOption key={m.id} value={m.id} label={m.label} />
                          ))}
                        </FormSelect>
                      </FormGroup>
                    </Form>
                  </StackItem>
                  <StackItem>
                    <div style={{ fontWeight: 600, marginBottom: 8, fontSize: '0.875rem' }}>Prompts and settings</div>
                    <PresetManager onLoaded={() => {
                      qc.invalidateQueries({ queryKey: ['prompts'] })
                      qc.invalidateQueries({ queryKey: ['session'] })
                      // A preset can carry its own collection; show it.
                      setProfileChoice(null)
                      qc.invalidateQueries({ queryKey: ['session-profile'] })
                    }} />
                    <div style={{ marginTop: 4, fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                      Load a preset to use its prompts. Without one, the batch uses the prompts currently set on the Tune page.
                    </div>
                  </StackItem>
                  <StackItem>
                    <div style={{ fontWeight: 600, marginBottom: 8, fontSize: '0.875rem' }}>Steps to run</div>
                    <Flex gap={{ default: 'gapMd' }} flexWrap={{ default: 'wrap' }}>
                      {ALL_STEPS.map(step => (
                        <FlexItem key={step}>
                          <Switch
                            id={`step-${step}`}
                            label={STEP_LABELS[step]}
                            isChecked={stepsEnabled[step]}
                            onChange={(_e, val) => toggleStep(step, val)}
                            isDisabled={!OPTIONAL_STEPS.includes(step)}
                          />
                        </FlexItem>
                      ))}
                    </Flex>
                    <div style={{ marginTop: 4, fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                      Core steps (labeling → tuning) are always enabled.
                    </div>
                  </StackItem>
                </Stack>
              </CardBody>
            </Card>
          </StackItem>

          {/* Section 2 — Files */}
          <StackItem>
            <Card>
              <CardTitle>2 — Files</CardTitle>
              <CardBody>
                <Stack hasGutter>
                  <StackItem>
                    <input
                      ref={fileInputRef}
                      type="file"
                      multiple
                      accept=".srt,.pdf"
                      style={{ display: 'none' }}
                      onChange={handleFilesChange}
                    />
                    <Button variant="secondary" onClick={() => fileInputRef.current?.click()}>
                      Add transcripts (.srt or .pdf)…
                    </Button>
                    {files.some(f => f.name.toLowerCase().endsWith('.pdf')) && (
                      <div style={{ fontSize: 13, marginTop: 8, color: 'var(--pf-t--global--text--color--subtle)' }}>
                        PDF transcripts are converted when the batch starts. PDFs have no timings, so their times will be estimated.
                      </div>
                    )}
                  </StackItem>
                  {files.length > 0 && (
                    <StackItem>
                      <Stack>
                        {files.map(f => (
                          <StackItem key={f.name}>
                            <Flex alignItems={{ default: 'alignItemsCenter' }} gap={{ default: 'gapSm' }}>
                              <FlexItem grow={{ default: 'grow' }}>
                                <span style={{ fontSize: '0.875rem' }}>{f.name}</span>
                              </FlexItem>
                              <FlexItem>
                                <Button variant="plain" onClick={() => removeFile(f.name)}
                                  aria-label={`Remove ${f.name}`}
                                  style={{ fontSize: '0.75rem', padding: '2px 6px' }}
                                >
                                  ✕
                                </Button>
                              </FlexItem>
                            </Flex>
                          </StackItem>
                        ))}
                      </Stack>
                    </StackItem>
                  )}
                  {files.length === 0 && (
                    <StackItem>
                      <div style={{ color: 'var(--pf-v6-global--Color--200)', fontSize: '0.875rem' }}>
                        No files selected.
                      </div>
                    </StackItem>
                  )}
                </Stack>
              </CardBody>
            </Card>
          </StackItem>

          {/* Section 3 — Estimate + Launch */}
          <StackItem>
            <Card>
              <CardTitle>3 — Estimate &amp; Launch</CardTitle>
              <CardBody>
                <Stack hasGutter>
                  {estimating && <StackItem><Spinner size="sm" /> Calculating estimate…</StackItem>}
                  {estimate && !estimating && (
                    <StackItem>
                      <Flex gap={{ default: 'gapLg' }} flexWrap={{ default: 'wrap' }}>
                        <FlexItem>
                          <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                            Estimated cost
                          </div>
                          <div style={{ fontSize: '1.25rem', fontWeight: 700 }}>
                            ~${estimate.estimated_cost_usd.toFixed(4)}
                          </div>
                        </FlexItem>
                        <FlexItem>
                          <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                            Estimated time
                          </div>
                          <div style={{ fontSize: '1.25rem', fontWeight: 700 }}>
                            ~{estimate.estimated_minutes.toFixed(0)} min
                          </div>
                        </FlexItem>
                        <FlexItem>
                          <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                            Interviews
                          </div>
                          <div style={{ fontSize: '1.25rem', fontWeight: 700 }}>
                            {estimate.interview_count}
                          </div>
                        </FlexItem>
                      </Flex>
                      <div style={{ marginTop: 8, fontSize: '0.75rem', color: 'var(--pf-v6-global--Color--200)' }}>
                        {estimate.note}
                      </div>
                      <details style={{ marginTop: 8 }}>
                        <summary style={{ fontSize: '0.8rem', cursor: 'pointer' }}>Per-step breakdown</summary>
                        <table style={{ marginTop: 4, fontSize: '0.8rem', borderCollapse: 'collapse' }}>
                          <thead>
                            <tr>
                              <th style={{ textAlign: 'left', paddingRight: 16 }}>Step</th>
                              <th style={{ textAlign: 'right', paddingRight: 16 }}>Enabled</th>
                              <th style={{ textAlign: 'right', paddingRight: 16 }}>Est. cost</th>
                              <th style={{ textAlign: 'right' }}>Est. min</th>
                            </tr>
                          </thead>
                          <tbody>
                            {estimate.per_step.map(s => (
                              <tr key={s.step}>
                                <td style={{ paddingRight: 16 }}>{STEP_LABELS[s.step] ?? s.step}</td>
                                <td style={{ textAlign: 'right', paddingRight: 16 }}>{s.enabled ? '✓' : '—'}</td>
                                <td style={{ textAlign: 'right', paddingRight: 16 }}>
                                  {s.enabled ? `$${s.est_cost_usd.toFixed(5)}` : '—'}
                                </td>
                                <td style={{ textAlign: 'right' }}>
                                  {s.enabled ? `${s.est_minutes} min` : '—'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </details>
                    </StackItem>
                  )}
                  {error && (
                    <StackItem>
                      <Alert variant="danger" title="Failed to start batch" isInline>
                        {error}
                      </Alert>
                    </StackItem>
                  )}
                  <StackItem>
                    <Button
                      variant="primary"
                      isDisabled={files.length === 0 || starting || isDraft}
                      isLoading={starting}
                      onClick={handleStart}
                    >
                      {starting ? 'Starting…' : `Start batch (${files.length} file${files.length !== 1 ? 's' : ''})`}
                    </Button>
                  </StackItem>
                </Stack>
              </CardBody>
            </Card>
          </StackItem>
        </Stack>
      </PageSection>
    </Page>
  )
}

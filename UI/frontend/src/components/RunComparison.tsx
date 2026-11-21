import { useEffect, useState } from 'react'
import {
  DescriptionList,
  DescriptionListDescription,
  DescriptionListGroup,
  DescriptionListTerm,
  Modal,
  ModalBody,
  ModalHeader,
  Spinner,
  Tab,
  Tabs,
  TabTitleText,
} from '@patternfly/react-core'

interface DeltaField {
  a: number | string | null
  b: number | string | null
  delta?: number
  direction?: 'up' | 'down' | 'same'
  changed?: boolean
}

interface DiffPayload {
  run_a: { id: number; preset_version: number | null; created_at: string }
  run_b: { id: number; preset_version: number | null; created_at: string }
  diff: {
    engagement?: {
      overall_score?: DeltaField
      dimensions?: Record<string, DeltaField>
    }
    tuning?: {
      main_quality?: DeltaField
      main_accuracy?: DeltaField
      chapter_count?: DeltaField
    }
    clips?: {
      clip_count?: DeltaField
      avg_score?: DeltaField
    }
    summarization?: {
      summary_changed?: boolean
      key_themes_a?: string[]
      key_themes_b?: string[]
    }
  }
}

interface RunComparisonProps {
  runAId: number
  runBId: number
  interviewName: string
  onClose: () => void
}

function DeltaDisplay({ field }: { field: DeltaField | undefined }) {
  if (!field) return <span style={{ color: 'var(--pf-v6-global--Color--200)' }}>—</span>
  if (field.delta !== undefined) {
    const color =
      field.direction === 'up' ? 'var(--pf-v6-global--success-color--100)' :
      field.direction === 'down' ? 'var(--pf-v6-global--danger-color--100)' :
      'inherit'
    const sign = field.direction === 'up' ? '+' : ''
    return (
      <span>
        {field.a} → {field.b}{' '}
        <span style={{ color, fontWeight: 600 }}>
          ({sign}{field.delta})
        </span>
      </span>
    )
  }
  if (field.changed !== undefined) {
    return <span>{field.changed ? 'Changed' : 'Unchanged'}</span>
  }
  return <span>{String(field.b)}</span>
}

export function RunComparison({ runAId, runBId, interviewName, onClose }: RunComparisonProps) {
  const [diff, setDiff] = useState<DiffPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [activeTab, setActiveTab] = useState(0)

  useEffect(() => {
    setLoading(true)
    fetch(`/api/runs/${runAId}/diff/${runBId}`)
      .then(r => r.json())
      .then(setDiff)
      .catch(() => setDiff(null))
      .finally(() => setLoading(false))
  }, [runAId, runBId])

  const runALabel = diff
    ? `Run #${diff.run_a.id}${diff.run_a.preset_version ? ` (preset v${diff.run_a.preset_version})` : ''}`
    : `Run #${runAId}`
  const runBLabel = diff
    ? `Run #${diff.run_b.id}${diff.run_b.preset_version ? ` (preset v${diff.run_b.preset_version})` : ''}`
    : `Run #${runBId}`

  return (
    <Modal
      isOpen
      onClose={onClose}
      variant="large"
      aria-label="Run comparison"
    >
      <ModalHeader
        title={`Compare runs · ${interviewName}`}
        description={`${runALabel} vs ${runBLabel}`}
      />
      <ModalBody>
        {loading && <Spinner />}
        {!loading && !diff && (
          <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>Could not load diff.</div>
        )}
        {!loading && diff && (
          <Tabs activeKey={activeTab} onSelect={(_e, k) => setActiveTab(Number(k))}>
            <Tab eventKey={0} title={<TabTitleText>Engagement</TabTitleText>}>
              <div style={{ paddingTop: 16 }}>
                {!diff.diff.engagement ? (
                  <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>No engagement data in either run.</div>
                ) : (
                  <DescriptionList isHorizontal>
                    {diff.diff.engagement.overall_score && (
                      <DescriptionListGroup>
                        <DescriptionListTerm>Overall score</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={diff.diff.engagement.overall_score} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    )}
                    {Object.entries(diff.diff.engagement.dimensions ?? {}).map(([dim, val]) => (
                      <DescriptionListGroup key={dim}>
                        <DescriptionListTerm>{dim}</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={val} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    ))}
                  </DescriptionList>
                )}
              </div>
            </Tab>

            <Tab eventKey={1} title={<TabTitleText>Tuning</TabTitleText>}>
              <div style={{ paddingTop: 16 }}>
                {!diff.diff.tuning ? (
                  <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>No tuning data in either run.</div>
                ) : (
                  <DescriptionList isHorizontal>
                    {diff.diff.tuning.main_quality && (
                      <DescriptionListGroup>
                        <DescriptionListTerm>Main quality score</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={diff.diff.tuning.main_quality} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    )}
                    {diff.diff.tuning.main_accuracy && (
                      <DescriptionListGroup>
                        <DescriptionListTerm>Main accuracy score</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={diff.diff.tuning.main_accuracy} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    )}
                    {diff.diff.tuning.chapter_count && (
                      <DescriptionListGroup>
                        <DescriptionListTerm>Chapter count</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={diff.diff.tuning.chapter_count} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    )}
                  </DescriptionList>
                )}
              </div>
            </Tab>

            <Tab eventKey={2} title={<TabTitleText>Clips</TabTitleText>}>
              <div style={{ paddingTop: 16 }}>
                {!diff.diff.clips ? (
                  <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>No clips data in either run.</div>
                ) : (
                  <DescriptionList isHorizontal>
                    {diff.diff.clips.clip_count && (
                      <DescriptionListGroup>
                        <DescriptionListTerm>Clip count</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={diff.diff.clips.clip_count} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    )}
                    {diff.diff.clips.avg_score && (
                      <DescriptionListGroup>
                        <DescriptionListTerm>Average score</DescriptionListTerm>
                        <DescriptionListDescription>
                          <DeltaDisplay field={diff.diff.clips.avg_score} />
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    )}
                  </DescriptionList>
                )}
              </div>
            </Tab>

            <Tab eventKey={3} title={<TabTitleText>Summary</TabTitleText>}>
              <div style={{ paddingTop: 16 }}>
                {!diff.diff.summarization ? (
                  <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>No summarization data in either run.</div>
                ) : (
                  <DescriptionList isHorizontal>
                    <DescriptionListGroup>
                      <DescriptionListTerm>Summary text</DescriptionListTerm>
                      <DescriptionListDescription>
                        {diff.diff.summarization.summary_changed ? 'Changed' : 'Unchanged'}
                      </DescriptionListDescription>
                    </DescriptionListGroup>
                    <DescriptionListGroup>
                      <DescriptionListTerm>Key themes ({runALabel})</DescriptionListTerm>
                      <DescriptionListDescription>
                        {(diff.diff.summarization.key_themes_a ?? []).join(', ') || '—'}
                      </DescriptionListDescription>
                    </DescriptionListGroup>
                    <DescriptionListGroup>
                      <DescriptionListTerm>Key themes ({runBLabel})</DescriptionListTerm>
                      <DescriptionListDescription>
                        {(diff.diff.summarization.key_themes_b ?? []).join(', ') || '—'}
                      </DescriptionListDescription>
                    </DescriptionListGroup>
                  </DescriptionList>
                )}
              </div>
            </Tab>
          </Tabs>
        )}
      </ModalBody>
    </Modal>
  )
}

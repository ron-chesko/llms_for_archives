import { useEffect, useState } from 'react'
import {
  Alert,
  Button,
  Stack,
  StackItem,
  Tab,
  Tabs,
  TabTitleText,
  TextArea,
} from '@patternfly/react-core'

const CLIPS_SECTIONS = [
  { id: 'intro', label: 'Intro & System' },
  { id: 'taxonomy', label: 'Taxonomy' },
  { id: 'scoring', label: 'Scoring System' },
  { id: 'criteria', label: 'Identification Criteria' },
  { id: 'process', label: 'Extraction Process' },
  { id: 'output_format', label: 'Output Format' },
  { id: 'outro', label: 'Example & Outro' },
]

interface EngagementPrompts {
  sys: string
  rubric: string
  schema: string
}

interface ClipsPrompts {
  sections: Record<string, string>
}

interface RubricEditorProps {
  stepId: 'engagement' | 'clips'
  engagementPrompts?: EngagementPrompts
  clipsPrompts?: ClipsPrompts
  canRun: boolean
  isRunning: boolean
  onRun: () => void
}

export function RubricEditor({
  stepId,
  engagementPrompts,
  clipsPrompts,
  canRun,
  isRunning,
  onRun,
}: RubricEditorProps) {
  const [activeTab, setActiveTab] = useState<string | number>(
    stepId === 'engagement' ? 'sys' : 'intro'
  )
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)

  // Local edits for engagement
  const [engSys, setEngSys] = useState(engagementPrompts?.sys ?? '')
  const [engRubric, setEngRubric] = useState(engagementPrompts?.rubric ?? '')
  const [engSchema, setEngSchema] = useState(engagementPrompts?.schema ?? '')

  // Local edits for clips sections
  const [clipsSections, setClipsSections] = useState<Record<string, string>>(
    clipsPrompts?.sections ?? {}
  )

  // Sync state when props arrive (prompts query may resolve after the drawer opens)
  useEffect(() => {
    if (engagementPrompts?.sys) setEngSys(engagementPrompts.sys)
    if (engagementPrompts?.rubric) setEngRubric(engagementPrompts.rubric)
    if (engagementPrompts?.schema) setEngSchema(engagementPrompts.schema)
  }, [engagementPrompts?.sys, engagementPrompts?.rubric, engagementPrompts?.schema]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (clipsPrompts?.sections && Object.keys(clipsPrompts.sections).length > 0) {
      setClipsSections(clipsPrompts.sections)
    }
  }, [clipsPrompts?.sections]) // eslint-disable-line react-hooks/exhaustive-deps

  async function handleSave() {
    setSaving(true)
    setSaveMsg(null)
    setSaveError(null)
    try {
      if (stepId === 'engagement') {
        const r = await fetch('/api/steps/engagement/update', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ sys: engSys, rubric: engRubric, schema: engSchema }),
        })
        if (!r.ok) throw new Error('Save failed')
      } else {
        const r = await fetch('/api/steps/clips/sections', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ sections: clipsSections }),
        })
        if (!r.ok) throw new Error('Save failed')
      }
      setSaveMsg('Saved')
      setTimeout(() => setSaveMsg(null), 2500)
    } catch (e: unknown) {
      setSaveError(e instanceof Error ? e.message : 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const textAreaStyle: React.CSSProperties = {
    fontFamily: 'monospace',
    fontSize: '0.75rem',
    minHeight: 280,
  }

  if (stepId === 'engagement') {
    return (
      <Stack hasGutter>
        <StackItem>
          <Tabs activeKey={activeTab} onSelect={(_e, k) => setActiveTab(k)}>
            <Tab eventKey="sys" title={<TabTitleText>System</TabTitleText>}>
              <div style={{ paddingTop: 8 }}>
                <TextArea
                  aria-label="Engagement system prompt"
                  value={engSys}
                  onChange={(_e, v) => setEngSys(v)}
                  resizeOrientation="vertical"
                  style={textAreaStyle}
                />
              </div>
            </Tab>
            <Tab eventKey="rubric" title={<TabTitleText>Rubric</TabTitleText>}>
              <div style={{ paddingTop: 8 }}>
                <TextArea
                  aria-label="Engagement rubric"
                  value={engRubric}
                  onChange={(_e, v) => setEngRubric(v)}
                  resizeOrientation="vertical"
                  style={textAreaStyle}
                />
              </div>
            </Tab>
            <Tab eventKey="schema" title={<TabTitleText>Schema</TabTitleText>}>
              <div style={{ paddingTop: 8 }}>
                <TextArea
                  aria-label="Engagement schema"
                  value={engSchema}
                  onChange={(_e, v) => setEngSchema(v)}
                  resizeOrientation="vertical"
                  style={textAreaStyle}
                />
              </div>
            </Tab>
          </Tabs>
        </StackItem>
        <StackItem>
          <Actions
            saving={saving}
            saveMsg={saveMsg}
            saveError={saveError}
            canRun={canRun}
            isRunning={isRunning}
            onSave={handleSave}
            onRun={onRun}
          />
        </StackItem>
      </Stack>
    )
  }

  // clips
  return (
    <Stack hasGutter>
      <StackItem>
        <Tabs activeKey={activeTab} onSelect={(_e, k) => setActiveTab(k)}>
          {CLIPS_SECTIONS.map(({ id, label }) => (
            <Tab key={id} eventKey={id} title={<TabTitleText>{label}</TabTitleText>}>
              <div style={{ paddingTop: 8 }}>
                <TextArea
                  aria-label={`Clips ${label} section`}
                  value={clipsSections[id] ?? ''}
                  onChange={(_e, v) => setClipsSections(prev => ({ ...prev, [id]: v }))}
                  resizeOrientation="vertical"
                  style={textAreaStyle}
                />
              </div>
            </Tab>
          ))}
        </Tabs>
      </StackItem>
      <StackItem>
        <Actions
          saving={saving}
          saveMsg={saveMsg}
          saveError={saveError}
          canRun={canRun}
          isRunning={isRunning}
          onSave={handleSave}
          onRun={onRun}
        />
      </StackItem>
    </Stack>
  )
}

function Actions({
  saving,
  saveMsg,
  saveError,
  canRun,
  isRunning,
  onSave,
  onRun,
}: {
  saving: boolean
  saveMsg: string | null
  saveError: string | null
  canRun: boolean
  isRunning: boolean
  onSave: () => void
  onRun: () => void
}) {
  return (
    <Stack hasGutter>
      {saveError && (
        <StackItem>
          <Alert variant="danger" title={saveError} isInline isPlain />
        </StackItem>
      )}
      <StackItem>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Button variant="secondary" isDisabled={saving} isLoading={saving} onClick={onSave}>
            Save
          </Button>
          <Button
            variant="primary"
            isDisabled={!canRun || isRunning}
            isLoading={isRunning}
            onClick={onRun}
          >
            {isRunning ? 'Running…' : 'Run this step'}
          </Button>
          {saveMsg && (
            <span style={{ color: 'var(--pf-v6-global--success-color--100)', fontSize: '0.85rem' }}>
              {saveMsg}
            </span>
          )}
        </div>
      </StackItem>
    </Stack>
  )
}

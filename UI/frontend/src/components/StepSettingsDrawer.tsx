import {
  Button,
  Stack,
  StackItem,
  TextArea,
  Title,
} from '@patternfly/react-core'
import { TimesIcon } from '@patternfly/react-icons'
import { RubricEditor } from './RubricEditor'

interface StepSettingsDrawerProps {
  stepId: string
  stepLabel: string
  sysPrompt: string
  userPrompt: string
  extraPrompts?: Record<string, unknown>
  canRun: boolean
  isRunning: boolean
  onSysChange: (v: string) => void
  onUserChange: (v: string) => void
  onRun: () => void
  onClose: () => void
}

export function StepSettingsDrawer({
  stepId,
  stepLabel,
  sysPrompt,
  userPrompt,
  extraPrompts,
  canRun,
  isRunning,
  onSysChange,
  onUserChange,
  onRun,
  onClose,
}: StepSettingsDrawerProps) {
  const isEngagement = stepId === 'engagement'
  const isClips = stepId === 'clips'
  const useRubricEditor = isEngagement || isClips
  const hasNoPrompts = !useRubricEditor && !sysPrompt && !userPrompt

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Panel header */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '8px 12px',
        borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)',
        flexShrink: 0,
        position: 'sticky',
        top: 0,
        background: 'var(--pf-v6-global--BackgroundColor--100)',
        zIndex: 1,
      }}>
        <Title headingLevel="h3" size="md">{stepLabel} — Settings</Title>
        <Button variant="plain" aria-label="Close settings" onClick={onClose}>
          <TimesIcon />
        </Button>
      </div>

      {/* Panel body */}
      <div style={{ padding: 16, overflowY: 'auto', flex: 1 }}>
        {hasNoPrompts ? (
          <Stack hasGutter>
            <StackItem>
              <div style={{ color: 'var(--pf-v6-global--Color--200)', fontSize: '0.875rem' }}>
                This step has no configurable prompts — it runs automatically from the previous step&apos;s output.
              </div>
            </StackItem>
            <StackItem>
              <Button
                data-tour="run-step"
                variant="primary"
                isDisabled={!canRun || isRunning}
                isLoading={isRunning}
                onClick={onRun}
              >
                {isRunning ? 'Running…' : 'Run this step'}
              </Button>
            </StackItem>
          </Stack>
        ) : useRubricEditor ? (
          <RubricEditor
            stepId={stepId as 'engagement' | 'clips'}
            engagementPrompts={
              isEngagement
                ? {
                    sys: (extraPrompts?.sys as string) ?? sysPrompt,
                    rubric: (extraPrompts?.rubric as string) ?? '',
                    schema: (extraPrompts?.schema as string) ?? '',
                  }
                : undefined
            }
            clipsPrompts={
              isClips
                ? {
                    sections: (extraPrompts?.sections as Record<string, string>) ?? {},
                  }
                : undefined
            }
            canRun={canRun}
            isRunning={isRunning}
            onRun={onRun}
          />
        ) : (
          <Stack hasGutter>
            <StackItem>
              <div style={{ fontSize: '0.8rem', fontWeight: 600, marginBottom: 4 }}>System prompt</div>
              <TextArea
                aria-label="System prompt"
                value={sysPrompt}
                onChange={(_e, v) => onSysChange(v)}
                resizeOrientation="vertical"
                rows={10}
                style={{ fontFamily: 'monospace', fontSize: '0.75rem' }}
              />
            </StackItem>
            <StackItem>
              <div style={{ fontSize: '0.8rem', fontWeight: 600, marginBottom: 4 }}>User prompt</div>
              <TextArea
                aria-label="User prompt"
                value={userPrompt}
                onChange={(_e, v) => onUserChange(v)}
                resizeOrientation="vertical"
                rows={6}
                style={{ fontFamily: 'monospace', fontSize: '0.75rem' }}
              />
            </StackItem>
            <StackItem>
              <Button
                data-tour="run-step"
                variant="primary"
                isDisabled={!canRun || isRunning}
                isLoading={isRunning}
                onClick={onRun}
              >
                {isRunning ? 'Running…' : 'Run this step'}
              </Button>
            </StackItem>
          </Stack>
        )}
      </div>
    </div>
  )
}

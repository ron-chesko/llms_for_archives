import { useState } from 'react'
import {
  Alert,
  Button,
  Label,
  LabelGroup,
  Form,
  FormGroup,
  TextArea,
  TextInput,
} from '@patternfly/react-core'

// ── Schema types (exported for use in StepOutputRenderer / TuneWorkspace) ──

export interface FieldDef {
  label: string
  type: 'text' | 'textarea' | 'tags'
  placeholder?: string
  required?: boolean
}

export interface MetadataSchema {
  fields: Record<string, FieldDef>
  field_order: string[]
}

// ── API helper ─────────────────────────────────────────────────────────

async function saveMetadata(fields: Record<string, unknown>): Promise<void> {
  const r = await fetch('/api/steps/metadata/update', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(fields),
  })
  if (!r.ok) {
    const d = await r.json().catch(() => ({}))
    throw new Error((d as { error?: string }).error || 'Save failed')
  }
}

// ── Interview schema fallback (when no schema prop provided) ───────────

const INTERVIEW_SCHEMA: MetadataSchema = {
  fields: {
    interviewee_name: { label: 'Interviewee', type: 'text', placeholder: '' },
    interviewer_name: { label: 'Interviewer', type: 'text', placeholder: '' },
    interview_date:   { label: 'Interview date', type: 'text', placeholder: 'YYYY-MM-DD' },
    location:         { label: 'Location', type: 'text', placeholder: 'City, State' },
    organization:     { label: 'Organization', type: 'text', placeholder: '' },
    description:      { label: 'Description', type: 'textarea', placeholder: 'Brief description' },
    subjects:         { label: 'Subjects', type: 'tags', placeholder: 'Add subject and press Enter' },
    language:         { label: 'Language', type: 'text', placeholder: 'en' },
  },
  field_order: [
    'interviewee_name', 'interviewer_name', 'interview_date',
    'location', 'organization', 'description', 'subjects', 'language',
  ],
}

// ── Component ──────────────────────────────────────────────────────────

export interface MetadataFormProps {
  output: unknown
  schema?: MetadataSchema
}

export function MetadataForm({ output, schema }: MetadataFormProps) {
  const effectiveSchema = schema ?? INTERVIEW_SCHEMA
  const raw = (output as Record<string, unknown>) ?? {}

  // Build initial form state from current output + schema defaults
  const initState = (): Record<string, string | string[]> => {
    const s: Record<string, string | string[]> = {}
    for (const id of effectiveSchema.field_order) {
      const def = effectiveSchema.fields[id]
      if (!def) continue
      if (def.type === 'tags') {
        const v = raw[id]
        s[id] = Array.isArray(v) ? (v as string[]) : []
      } else {
        s[id] = (raw[id] as string) ?? ''
      }
    }
    return s
  }

  const [form, setForm] = useState<Record<string, string | string[]>>(initState)
  const [tagInputs, setTagInputs] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  function setField(id: string, v: string | string[]) {
    setForm(f => ({ ...f, [id]: v }))
    setSaved(false)
  }

  function addTag(id: string) {
    const t = (tagInputs[id] ?? '').trim()
    if (!t) return
    setField(id, [...((form[id] as string[]) ?? []), t])
    setTagInputs(ti => ({ ...ti, [id]: '' }))
  }

  function removeTag(id: string, idx: number) {
    setField(id, ((form[id] as string[]) ?? []).filter((_, i) => i !== idx))
  }

  async function handleSave() {
    setSaving(true)
    setSaveError(null)
    try {
      await saveMetadata(form)
      setSaved(true)
    } catch (e) {
      setSaveError(String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Form isHorizontal style={{ maxWidth: 640 }}>
      {effectiveSchema.field_order.map(id => {
        const def = effectiveSchema.fields[id]
        if (!def) return null
        const fieldId = `meta-${id}`

        if (def.type === 'textarea') {
          return (
            <FormGroup key={id} label={def.label} fieldId={fieldId}>
              <TextArea
                id={fieldId}
                value={(form[id] as string) ?? ''}
                onChange={(_e, v) => setField(id, v)}
                placeholder={def.placeholder}
                rows={3}
              />
            </FormGroup>
          )
        }

        if (def.type === 'tags') {
          const tags = (form[id] as string[]) ?? []
          return (
            <FormGroup key={id} label={def.label} fieldId={fieldId}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {tags.length > 0 && (
                  <LabelGroup>
                    {tags.map((t, i) => (
                      <Label key={i} onClose={() => removeTag(id, i)}>{t}</Label>
                    ))}
                  </LabelGroup>
                )}
                <div style={{ display: 'flex', gap: 8 }}>
                  <TextInput
                    id={fieldId}
                    value={tagInputs[id] ?? ''}
                    onChange={(_e, v) => setTagInputs(ti => ({ ...ti, [id]: v }))}
                    onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addTag(id) } }}
                    placeholder={def.placeholder}
                  />
                  <Button
                    variant="secondary"
                    onClick={() => addTag(id)}
                    isDisabled={!(tagInputs[id] ?? '').trim()}
                  >
                    Add
                  </Button>
                </div>
              </div>
            </FormGroup>
          )
        }

        // default: text
        return (
          <FormGroup key={id} label={def.label} fieldId={fieldId}>
            <TextInput
              id={fieldId}
              value={(form[id] as string) ?? ''}
              onChange={(_e, v) => setField(id, v)}
              placeholder={def.placeholder}
              style={id === 'language' ? { maxWidth: 80 } : undefined}
            />
          </FormGroup>
        )
      })}

      <FormGroup fieldId="meta-save">
        <Button
          variant="primary"
          isDisabled={saving}
          isLoading={saving}
          onClick={handleSave}
        >
          {saving ? 'Saving…' : 'Save'}
        </Button>
        {saved && !saveError && (
          <span style={{ marginLeft: 12, color: 'var(--pf-v6-global--success-color--100)', fontSize: '0.875rem' }}>
            Saved
          </span>
        )}
      </FormGroup>

      {saveError && (
        <Alert variant="danger" title="Save failed" isInline>
          {saveError}
        </Alert>
      )}
    </Form>
  )
}

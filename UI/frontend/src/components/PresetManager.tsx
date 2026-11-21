import { useState } from 'react'
import {
  Alert,
  Button,
  ExpandableSection,
  Form,
  FormGroup,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Spinner,
  Stack,
  StackItem,
  TextArea,
  TextInput,
} from '@patternfly/react-core'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'

interface PresetName {
  name: string
  latest_version: number
  latest_id: number
  latest_at: string
}

interface PresetVersion {
  id: number
  version: number
  notes: string
  created_at: string
}

async function fetchPresetNames(): Promise<PresetName[]> {
  const r = await fetch('/api/presets/names')
  if (!r.ok) throw new Error('Failed to fetch presets')
  return r.json()
}

async function fetchVersions(name: string): Promise<PresetVersion[]> {
  const r = await fetch(`/api/presets/${encodeURIComponent(name)}/versions`)
  if (!r.ok) throw new Error('Failed to fetch versions')
  return r.json()
}

async function loadPreset(id: number): Promise<void> {
  const r = await fetch(`/api/presets/${id}/load`, { method: 'POST' })
  if (!r.ok) throw new Error('Failed to load preset')
}

async function restorePreset(id: number): Promise<{ new_version: number; name: string }> {
  const r = await fetch(`/api/presets/${id}/restore`, { method: 'POST' })
  if (!r.ok) throw new Error('Failed to restore preset')
  return r.json()
}

async function savePreset(body: { name: string; notes: string }): Promise<{ name: string; version: number }> {
  const r = await fetch('/api/presets', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error((data as { error?: string }).error || `The server could not save the preset (${r.status}).`)
  return data as { name: string; version: number }
}

export function PresetManager({ onLoaded }: { onLoaded?: () => void }) {
  const qc = useQueryClient()
  const [manageOpen, setManageOpen] = useState(false)
  const [saveOpen, setSaveOpen] = useState(false)
  const [saveName, setSaveName] = useState('')
  const [saveNotes, setSaveNotes] = useState('')
  const [expandedName, setExpandedName] = useState<string | null>(null)
  const [versions, setVersions] = useState<Record<string, PresetVersion[]>>({})
  const [versionsLoading, setVersionsLoading] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [loadingId, setLoadingId] = useState<number | null>(null)

  const { data: names = [], isLoading } = useQuery({
    queryKey: ['preset-names'],
    queryFn: fetchPresetNames,
    enabled: manageOpen,
  })

  const [savedMsg, setSavedMsg] = useState<string | null>(null)
  const saveMut = useMutation({
    mutationFn: savePreset,
    onSuccess: saved => {
      qc.invalidateQueries({ queryKey: ['preset-names'] })
      setSaveOpen(false)
      setSaveName('')
      setSaveNotes('')
      setSavedMsg(`Saved “${saved.name}” as version ${saved.version}.`)
      setTimeout(() => setSavedMsg(null), 6000)
    },
  })

  async function handleExpand(name: string) {
    const next = expandedName === name ? null : name
    setExpandedName(next)
    if (next && !versions[name]) {
      setVersionsLoading(name)
      try {
        const data = await fetchVersions(name)
        setVersions(v => ({ ...v, [name]: data }))
      } catch {
        setActionError(`Could not load versions for "${name}"`)
      } finally {
        setVersionsLoading(null)
      }
    }
  }

  async function handleLoad(id: number) {
    setLoadingId(id)
    setActionError(null)
    try {
      await loadPreset(id)
      onLoaded?.()
      qc.invalidateQueries({ queryKey: ['session'] })
      setManageOpen(false)
    } catch (e) {
      setActionError(String(e))
    } finally {
      setLoadingId(null)
    }
  }

  async function handleRestore(id: number, name: string) {
    setLoadingId(id)
    setActionError(null)
    try {
      await restorePreset(id)
      onLoaded?.()
      qc.invalidateQueries({ queryKey: ['preset-names'] })
      qc.invalidateQueries({ queryKey: ['session'] })
      // Refresh versions for this name
      const fresh = await fetchVersions(name)
      setVersions(v => ({ ...v, [name]: fresh }))
    } catch (e) {
      setActionError(String(e))
    } finally {
      setLoadingId(null)
    }
  }

  const latestVersion = (name: string) => {
    const group = names.find(n => n.name === name)
    return group?.latest_version
  }

  return (
    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
      <Button variant="secondary" onClick={() => setManageOpen(true)}>
        Presets
      </Button>
      <Button variant="secondary" onClick={() => { saveMut.reset(); setSaveOpen(true) }}>
        Save as…
      </Button>
      {savedMsg && (
        <span role="status" style={{ fontSize: '0.85rem', color: 'var(--pf-t--global--text--color--status--success--default)' }}>
          {savedMsg}
        </span>
      )}

      {/* Manage modal */}
      <Modal
        isOpen={manageOpen}
        onClose={() => setManageOpen(false)}
        variant="medium"
        aria-label="Manage presets"
      >
        <ModalHeader title="Presets" />
        <ModalBody>
          {isLoading && <Spinner size="sm" />}
          {actionError && (
            <Alert variant="danger" title={actionError} isInline style={{ marginBottom: 12 }} />
          )}
          {!isLoading && names.length === 0 && (
            <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>
              No saved presets yet. Use “Save as…” to save the current prompts and settings (your API key is never saved).
            </div>
          )}
          <Stack hasGutter>
            {names.map(preset => (
              <StackItem key={preset.name}>
                <ExpandableSection
                  toggleText={
                    `${preset.name}` +
                    (preset.latest_version > 1 ? ` · v${preset.latest_version}` : '') +
                    ` · ${new Date(preset.latest_at).toLocaleDateString()}`
                  }
                  isExpanded={expandedName === preset.name}
                  onToggle={() => handleExpand(preset.name)}
                >
                  {versionsLoading === preset.name && <Spinner size="sm" />}
                  {(versions[preset.name] || []).map(v => (
                    <div
                      key={v.id}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 8,
                        padding: '6px 0',
                        borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)',
                      }}
                    >
                      <Label color="grey" isCompact>v{v.version}</Label>
                      <div style={{ flex: 1, fontSize: '0.875rem' }}>
                        {v.notes || <span style={{ color: 'var(--pf-v6-global--Color--200)' }}>No notes</span>}
                        <span style={{ marginLeft: 8, color: 'var(--pf-v6-global--Color--200)', fontSize: '0.8rem' }}>
                          {new Date(v.created_at).toLocaleString()}
                        </span>
                      </div>
                      <Button
                        variant="secondary"
                        size="sm"
                        isDisabled={loadingId === v.id}
                        isLoading={loadingId === v.id}
                        onClick={() => handleLoad(v.id)}
                      >
                        Load
                      </Button>
                      {v.version < (latestVersion(preset.name) ?? v.version) && (
                        <Button
                          variant="link"
                          size="sm"
                          isDisabled={loadingId === v.id}
                          onClick={() => handleRestore(v.id, preset.name)}
                        >
                          Restore
                        </Button>
                      )}
                    </div>
                  ))}
                </ExpandableSection>
              </StackItem>
            ))}
          </Stack>
        </ModalBody>
        <ModalFooter>
          <Button variant="link" onClick={() => setManageOpen(false)}>Close</Button>
        </ModalFooter>
      </Modal>

      {/* Save as modal */}
      <Modal isOpen={saveOpen} onClose={() => setSaveOpen(false)} variant="small" aria-label="Save preset">
        <ModalHeader title="Save current settings as preset" />
        <ModalBody>
          <Form>
            <FormGroup label="Name" isRequired fieldId="preset-name">
              <TextInput
                id="preset-name"
                value={saveName}
                onChange={(_e, v) => setSaveName(v)}
                placeholder="e.g. Civil Rights Archive"
                isRequired
              />
            </FormGroup>
            <FormGroup label="Change notes" fieldId="preset-notes">
              <TextArea
                id="preset-notes"
                value={saveNotes}
                onChange={(_e, v) => setSaveNotes(v)}
                placeholder="What changed in this version?"
                rows={3}
              />
            </FormGroup>
          </Form>
          {saveMut.isError && (
            <Alert variant="danger" title="Save failed" isInline style={{ marginTop: 12 }}>
              {(saveMut.error as Error).message}
            </Alert>
          )}
        </ModalBody>
        <ModalFooter>
          <Button
            variant="primary"
            isDisabled={!saveName.trim() || saveMut.isPending}
            isLoading={saveMut.isPending}
            onClick={() => saveMut.mutate({ name: saveName.trim(), notes: saveNotes.trim() })}
          >
            Save
          </Button>
          <Button variant="link" onClick={() => setSaveOpen(false)}>Cancel</Button>
        </ModalFooter>
      </Modal>
    </div>
  )
}

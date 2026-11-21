import {
  Alert,
  Button,
  DescriptionList,
  DescriptionListDescription,
  DescriptionListGroup,
  DescriptionListTerm,
  Divider,
  ExpandableSection,
  Form,
  FormGroup,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Spinner,
  TextInput,
  Title,
} from '@patternfly/react-core'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

// ── Types ──────────────────────────────────────────────────────────────

interface ExportFormat {
  name: string
  label: string
  description: string
  group: string
  mimetype: string
  extension: string
  requires: string[]
  available: boolean
}

interface ExportSettings {
  accession_prefix: string
  repository: string
  repository_url: string
  collection_link: string
  rights: string
  usage_statement: string
}

const EMPTY_SETTINGS: ExportSettings = {
  accession_prefix: '',
  repository: '',
  repository_url: '',
  collection_link: '',
  rights: '',
  usage_statement: '',
}

// ── API helpers ────────────────────────────────────────────────────────

async function fetchFormats(): Promise<ExportFormat[]> {
  const r = await fetch('/api/export/formats')
  if (!r.ok) throw new Error('Failed to load export formats')
  return r.json()
}

async function fetchSettings(): Promise<ExportSettings> {
  const r = await fetch('/api/export/settings')
  if (!r.ok) throw new Error('Failed to load export settings')
  return r.json()
}

async function triggerDownload(url: string, filename: string) {
  const r = await fetch(url)
  if (!r.ok) {
    const data = await r.json().catch(() => ({}))
    throw new Error((data as { error?: string }).error || `Download failed (${r.status})`)
  }
  const blob = await r.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

// ── Component ──────────────────────────────────────────────────────────

export function ExportModal({ onClose, estimatedTiming = false }: { onClose: () => void; estimatedTiming?: boolean }) {
  const [downloading, setDownloading] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [settings, setSettings] = useState<ExportSettings>(EMPTY_SETTINGS)
  const [settingsSaving, setSettingsSaving] = useState(false)
  const [settingsSaved, setSettingsSaved] = useState(false)

  const { data: formats, isLoading } = useQuery({
    queryKey: ['export-formats'],
    queryFn: fetchFormats,
    refetchOnWindowFocus: false,
  })

  useEffect(() => {
    fetchSettings().then(s => setSettings(s)).catch(() => {})
  }, [])

  async function saveSettings() {
    setSettingsSaving(true)
    setSettingsSaved(false)
    try {
      await fetch('/api/export/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settings),
      })
      setSettingsSaved(true)
      setTimeout(() => setSettingsSaved(false), 2500)
    } finally {
      setSettingsSaving(false)
    }
  }

  function setField(key: keyof ExportSettings) {
    return (val: string) => setSettings(prev => ({ ...prev, [key]: val }))
  }

  async function download(fmt: ExportFormat) {
    setDownloading(fmt.name)
    setError(null)
    const url = `/api/export/download/${fmt.name}`
    const filename = `export_${fmt.name}.${fmt.extension}`
    try {
      await triggerDownload(url, filename)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Download failed')
    } finally {
      setDownloading(null)
    }
  }

  // Group formats by their `group` field, preserving registration order
  const groups = formats
    ? [...new Map(formats.map(f => [f.group, true])).keys()]
    : []

  const hasAnySettings = !!(settings.repository || settings.rights || settings.repository_url)

  return (
    <Modal isOpen onClose={onClose} variant="medium" aria-label="Export">
      <ModalHeader title="Export" />
      <ModalBody>
        {isLoading && <Spinner size="sm" />}
        {estimatedTiming && (
          <Alert variant="warning" isInline style={{ marginBottom: 16 }}
            title="Times in these files are estimated">
            This transcript came from a PDF, so chapter and clip times are estimates. In OHMS, sync points
            will not match the recording until you re-time them against the audio.
          </Alert>
        )}
        {error && (
          <Alert variant="danger" title={error} isInline style={{ marginBottom: 16 }} />
        )}

        {formats && formats.length > 0 && (
          <>
            {groups.map((group, gi) => {
              const groupFormats = formats.filter(f => f.group === group)
              return (
                <div key={group}>
                  {gi > 0 && <Divider style={{ margin: '16px 0' }} />}

                  <Title headingLevel="h3" size="md" style={{ marginBottom: 8 }}>
                    {group}
                  </Title>

                  <DescriptionList isHorizontal isCompact>
                    {groupFormats.map(fmt => (
                      <DescriptionListGroup key={fmt.name}>
                        <DescriptionListTerm>{fmt.label}</DescriptionListTerm>
                        <DescriptionListDescription>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                            <span style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                              {fmt.description}
                            </span>
                            <Button
                              variant="secondary"
                              size="sm"
                              isDisabled={!fmt.available || !!downloading}
                              isLoading={downloading === fmt.name}
                              onClick={() => download(fmt)}
                            >
                              {`Download ${fmt.extension.toUpperCase()}`}
                            </Button>
                          </div>
                          {!fmt.available && (
                            <div style={{ fontSize: '0.75rem', color: 'var(--pf-v6-global--Color--200)', marginTop: 2 }}>
                              {`Requires: ${fmt.requires.join(', ')} step${fmt.requires.length > 1 ? 's' : ''}`}
                            </div>
                          )}
                        </DescriptionListDescription>
                      </DescriptionListGroup>
                    ))}
                  </DescriptionList>
                </div>
              )
            })}

            <Divider style={{ margin: '16px 0' }} />

            {/* ── Repository & Rights defaults ────────────────────── */}
            <ExpandableSection
              toggleText={
                hasAnySettings
                  ? 'Repository & Rights (configured)'
                  : 'Repository & Rights (set defaults for OHMS XML)'
              }
            >
              <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)', marginBottom: 12 }}>
                These values are injected into every OHMS XML export automatically.
                Set them once — they persist for your session.
              </div>
              <Form isHorizontal>
                <FormGroup label="Accession prefix" fieldId="exp-accession">
                  <TextInput
                    id="exp-accession"
                    value={settings.accession_prefix}
                    onChange={(_e, v) => setField('accession_prefix')(v)}
                    placeholder="e.g. IH-2024-"
                  />
                </FormGroup>
                <FormGroup label="Repository name" fieldId="exp-repo">
                  <TextInput
                    id="exp-repo"
                    value={settings.repository}
                    onChange={(_e, v) => setField('repository')(v)}
                    placeholder="e.g. Center for Pacific Northwest Studies"
                  />
                </FormGroup>
                <FormGroup label="Repository URL" fieldId="exp-repo-url">
                  <TextInput
                    id="exp-repo-url"
                    value={settings.repository_url}
                    onChange={(_e, v) => setField('repository_url')(v)}
                    placeholder="https://..."
                  />
                </FormGroup>
                <FormGroup label="Collection link" fieldId="exp-coll">
                  <TextInput
                    id="exp-coll"
                    value={settings.collection_link}
                    onChange={(_e, v) => setField('collection_link')(v)}
                    placeholder="https://..."
                  />
                </FormGroup>
                <FormGroup label="Rights statement" fieldId="exp-rights">
                  <TextInput
                    id="exp-rights"
                    value={settings.rights}
                    onChange={(_e, v) => setField('rights')(v)}
                    placeholder="© 2024 — for research use only"
                  />
                </FormGroup>
                <FormGroup label="Usage statement" fieldId="exp-usage">
                  <TextInput
                    id="exp-usage"
                    value={settings.usage_statement}
                    onChange={(_e, v) => setField('usage_statement')(v)}
                    placeholder="Contact the repository for reproduction rights"
                  />
                </FormGroup>
                <FormGroup fieldId="exp-save">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={saveSettings}
                      isLoading={settingsSaving}
                      isDisabled={settingsSaving}
                    >
                      Save defaults
                    </Button>
                    {settingsSaved && (
                      <span style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--success-color--100)' }}>
                        Saved
                      </span>
                    )}
                  </div>
                </FormGroup>
              </Form>
            </ExpandableSection>
          </>
        )}
      </ModalBody>
      <ModalFooter>
        <Button variant="link" onClick={onClose}>Close</Button>
      </ModalFooter>
    </Modal>
  )
}

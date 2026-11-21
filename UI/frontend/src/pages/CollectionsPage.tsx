import { useEffect, useMemo, useState, type ReactNode } from 'react'
import {
  Alert,
  Badge,
  Button,
  Checkbox,
  Flex,
  FlexItem,
  Form,
  FormGroup,
  FormHelperText,
  FormSelect,
  FormSelectOption,
  HelperText,
  HelperTextItem,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Page,
  PageSection,
  SearchInput,
  Spinner,
  Stack,
  StackItem,
  Tab,
  TabTitleText,
  Tabs,
  TextArea,
  TextInput,
  Title,
} from '@patternfly/react-core'
import { MinusCircleIcon, PlusCircleIcon } from '@patternfly/react-icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { AppNav } from '../components/AppNav'
import {
  approveProfile,
  createProfile,
  deleteProfile,
  fetchProfile,
  fetchProfiles,
  saveProfile,
  type Problem,
  type Profile,
  type ProfilePayload,
  type ProfileSummary,
  type VocabTerm,
} from '../profiles'

// ── Field descriptions (plain language for archivists) ─────────────────

interface TextFieldInfo {
  key: keyof Profile
  label: string
  help: string
  /** How the value reads inside a prompt; {} is replaced with the value. */
  preview?: string
  multiline?: boolean
}

const OVERVIEW_FIELDS: TextFieldInfo[] = [
  { key: 'name', label: 'Collection name', help: 'Shown in menus. Not sent to the model.' },
  { key: 'description', label: 'Description', help: 'A sentence about the collection, for people choosing it. Not sent to the model.', multiline: true },
  { key: 'subject', label: 'Subject (in a sentence)', help: 'What the interviews are about, as it reads mid-sentence.', preview: 'You are analyzing a {} oral history interview.' },
  { key: 'subject_title', label: 'Subject (as a heading)', help: 'The same subject with capital letters.', preview: 'Expert curator of {} oral history content' },
]

const WORDING_FIELDS: TextFieldInfo[] = [
  { key: 'community_term', label: 'Word for the community', help: 'What narrators belong to or take part in.', preview: 'Behind-the-scenes {} activities' },
  { key: 'participant_term', label: 'Word for a participant', help: 'One person taking part.', preview: 'General community member more than {}' },
  { key: 'participation_term', label: 'Word for taking part', help: 'The activity itself.', preview: 'Peak {} period' },
  { key: 'evaluator_specialty', label: "Evaluator's specialty", help: 'The expertise the model should take on when scoring engagement.', preview: 'An expert evaluator of oral history interviews, specializing in {}.' },
  { key: 'history_scope', label: 'Historical scope', help: 'The field and years the evaluator knows deeply.', preview: 'Deep knowledge of: {}' },
  { key: 'activity_examples', label: 'Examples of activities', help: 'Short list of the hands-on details a good clip shows.', preview: 'Details of tactics and methods ({})' },
  { key: 'self_context_example', label: 'Self-explaining reference example', help: 'A narrator explaining a name as they mention it.', preview: 'Self-contextualizes references ("{}")' },
  { key: 'topic_flow_example', label: 'Typical topic flow', help: 'How an interview usually moves from topic to topic.', preview: 'Consider topic shifts like: {}' },
  { key: 'summary_style_example', label: 'Example summary sentence', help: 'One concrete, specific sentence in the style a good summary should use. Best taken from a real interview in this collection.', multiline: true },
]

const SCORING_FIELDS: TextFieldInfo[] = [
  { key: 'known_figures_examples', label: 'Well-known people', help: 'A few real people the scorer can recognize, separated by commas.', preview: 'Use your knowledge of real historical figures ({}, etc.)' },
  { key: 'name_example_correct', label: 'Name: correct spelling', help: 'A real name speech-to-text often gets wrong.' },
  { key: 'name_example_garbled', label: 'Name: garbled by transcription', help: 'How that name might appear in a machine transcript.' },
  { key: 'name_example_wrong', label: 'Name: a different real person', help: 'Another real person someone could confuse it with.' },
  { key: 'feedback_add_example', label: 'Example of a detail to add', help: 'A specific detail a scorer might tell a summary to include.', preview: 'GOOD: "ADD: {}"', multiline: true },
]

const TAB_FIELDS: Record<string, string[]> = {
  overview: ['name', 'description', 'subject', 'subject_title', 'subject_article'],
  taxonomy: ['topics', 'events'],
  wording: WORDING_FIELDS.map(f => f.key),
  scoring: SCORING_FIELDS.map(f => f.key),
  clip: ['clip_example_events', 'clip_example_keywords', 'clip_example_json'],
  vocab: ['vocabulary', 'broad_terms', 'broad_substrings', 'broad_terms_examples'],
}

function tabForProblem(p: Problem): string {
  if (p.field.startsWith('topic_')) return 'taxonomy'
  if (p.field.startsWith('example_event_')) return 'clip'
  for (const [tab, fields] of Object.entries(TAB_FIELDS)) if (fields.includes(p.field)) return tab
  return 'wording'
}

// ── Small building blocks ──────────────────────────────────────────────

function fill(template: string, value: string) {
  return template.replace('{}', value.trim() ? value : '…')
}

function TextField({ info, value, onChange, problems }: {
  info: TextFieldInfo
  value: string
  onChange: (v: string) => void
  problems: Problem[]
}) {
  const id = `field-${String(info.key)}`
  const mine = problems.filter(p => p.field === info.key)
  return (
    <FormGroup label={info.label} fieldId={id}>
      {info.multiline ? (
        <TextArea id={id} value={value} onChange={(_e, v) => onChange(v)} autoResize resizeOrientation="vertical"
          validated={mine.length ? 'error' : 'default'} />
      ) : (
        <TextInput id={id} value={value} onChange={(_e, v) => onChange(v)} validated={mine.length ? 'error' : 'default'} />
      )}
      <FormHelperText>
        <HelperText>
          {mine.map(p => <HelperTextItem key={p.message} variant="error">{p.message}</HelperTextItem>)}
          <HelperTextItem>{info.help}</HelperTextItem>
          {info.preview && (
            <HelperTextItem>
              <span style={{ fontStyle: 'italic' }}>In the prompt: “{fill(info.preview, value)}”</span>
            </HelperTextItem>
          )}
        </HelperText>
      </FormHelperText>
    </FormGroup>
  )
}

function ListEditor({ items, onChange, placeholder, addLabel }: {
  items: string[]
  onChange: (items: string[]) => void
  placeholder: string
  addLabel: string
}) {
  return (
    <Stack hasGutter>
      {items.map((item, i) => (
        <StackItem key={i}>
          <Flex alignItems={{ default: 'alignItemsCenter' }} flexWrap={{ default: 'nowrap' }}>
            <FlexItem style={{ minWidth: 24, color: 'var(--pf-t--global--text--color--subtle)' }}>{i + 1}.</FlexItem>
            <FlexItem grow={{ default: 'grow' }}>
              <TextInput aria-label={`${placeholder} ${i + 1}`} value={item} placeholder={placeholder}
                onChange={(_e, v) => onChange(items.map((x, j) => (j === i ? v : x)))} />
            </FlexItem>
            <FlexItem>
              <Button variant="plain" aria-label="Remove" icon={<MinusCircleIcon />}
                onClick={() => onChange(items.filter((_, j) => j !== i))} />
            </FlexItem>
          </Flex>
        </StackItem>
      ))}
      <StackItem>
        <Button variant="link" icon={<PlusCircleIcon />} onClick={() => onChange([...items, ''])}>{addLabel}</Button>
      </StackItem>
    </Stack>
  )
}

function CommaField({ id, label, help, values, onChange }: {
  id: string
  label: string
  help: string
  values: string[]
  onChange: (v: string[]) => void
}) {
  // Keep the raw text while typing so commas and spaces aren't swallowed.
  const [text, setText] = useState(values.join(', '))
  useEffect(() => {
    if (text.split(',').map(s => s.trim()).filter(Boolean).join('|') !== values.join('|')) setText(values.join(', '))
  }, [values]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <FormGroup label={label} fieldId={id}>
      <TextInput id={id} value={text} onChange={(_e, v) => {
        setText(v)
        onChange(v.split(',').map(s => s.trim()).filter(Boolean))
      }} />
      <FormHelperText><HelperText><HelperTextItem>{help}</HelperTextItem></HelperText></FormHelperText>
    </FormGroup>
  )
}

function SectionIntro({ children }: { children: ReactNode }) {
  return <p style={{ margin: '16px 0', maxWidth: 820, color: 'var(--pf-t--global--text--color--subtle)' }}>{children}</p>
}

const cellInput = { width: '100%' }

// ── Editor ─────────────────────────────────────────────────────────────

function ProfileEditor({ payload, onSaved, onDeleted }: {
  payload: ProfilePayload
  onSaved: (p: ProfilePayload) => void
  onDeleted: () => void
}) {
  const [profile, setProfile] = useState<Profile>(payload.profile)
  const [terms, setTerms] = useState<VocabTerm[]>(payload.vocabulary_terms)
  const [tab, setTab] = useState<string | number>('overview')
  const [vocabFilter, setVocabFilter] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [approveOpen, setApproveOpen] = useState(false)
  const [approver, setApprover] = useState('')
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [newBroadTerm, setNewBroadTerm] = useState('')

  useEffect(() => {
    setProfile(payload.profile)
    setTerms(payload.vocabulary_terms)
    setError(null)
  }, [payload])

  const dirty = useMemo(
    () => JSON.stringify(profile) !== JSON.stringify(payload.profile)
      || JSON.stringify(terms) !== JSON.stringify(payload.vocabulary_terms),
    [profile, terms, payload],
  )

  const set = <K extends keyof Profile>(key: K, value: Profile[K]) => setProfile(p => ({ ...p, [key]: value }))

  const saveMut = useMutation({
    mutationFn: () => saveProfile(profile.slug, profile, terms),
    onSuccess: p => { setError(null); onSaved(p) },
    onError: (e: Error) => setError(e.message),
  })
  const approveMut = useMutation({
    mutationFn: () => approveProfile(profile.slug, approver),
    onSuccess: p => { setApproveOpen(false); setError(null); onSaved(p) },
    onError: (e: Error) => { setApproveOpen(false); setError(e.message) },
  })
  const deleteMut = useMutation({
    mutationFn: () => deleteProfile(profile.slug),
    onSuccess: () => { setDeleteOpen(false); onDeleted() },
    onError: (e: Error) => { setDeleteOpen(false); setError(e.message) },
  })

  // Problems come from the server's last check; they refresh on save.
  const problems = payload.problems
  const problemCount = (t: string) => problems.filter(p => tabForProblem(p) === t).length
  const tabTitle = (label: string, t: string) => (
    <TabTitleText>
      {label}{problemCount(t) > 0 && <> <Badge style={{ background: 'var(--pf-t--global--color--status--danger--default)' }}>{problemCount(t)}</Badge></>}
    </TabTitleText>
  )

  const eventNames = profile.events.map(e => e.name).filter(Boolean)
  const shownTerms = terms
    .map((t, i) => ({ t, i }))
    .filter(({ t }) => !vocabFilter || (t.term + ' ' + t.definition).toLowerCase().includes(vocabFilter.toLowerCase()))
  const inUse = terms.filter(t => t.status === 'approved').length
  const updateTerm = (i: number, patch: Partial<VocabTerm>) => setTerms(ts => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)))

  let clipJsonOk = true
  try { const v = JSON.parse(profile.clip_example_json || '{}'); clipJsonOk = typeof v === 'object' && v !== null && !Array.isArray(v) } catch { clipJsonOk = false }

  const record = payload.record
  return (
    <Stack hasGutter>
      {/* Header */}
      <StackItem>
        <Flex alignItems={{ default: 'alignItemsCenter' }} justifyContent={{ default: 'justifyContentSpaceBetween' }}>
          <FlexItem>
            <Flex alignItems={{ default: 'alignItemsCenter' }} spaceItems={{ default: 'spaceItemsSm' }}>
              <FlexItem><Title headingLevel="h2" size="xl">{payload.record.name}</Title></FlexItem>
              <FlexItem>
                {record.status === 'approved'
                  ? <Label color="green">Approved</Label>
                  : <Label color="orange">Draft</Label>}
              </FlexItem>
              {payload.is_builtin && <FlexItem><Label color="grey" isCompact>Built-in</Label></FlexItem>}
              {dirty && <FlexItem><Label color="blue" isCompact>Unsaved changes</Label></FlexItem>}
            </Flex>
            {record.status === 'approved' && record.approved_by && (
              <div style={{ fontSize: 13, color: 'var(--pf-t--global--text--color--subtle)', marginTop: 4 }}>
                Approved by {record.approved_by}{record.approved_at ? ` on ${record.approved_at.slice(0, 10)}` : ''}
              </div>
            )}
          </FlexItem>
          <FlexItem>
            <Flex spaceItems={{ default: 'spaceItemsSm' }}>
              <FlexItem>
                <Button variant="primary" isDisabled={!dirty || saveMut.isPending} isLoading={saveMut.isPending}
                  onClick={() => saveMut.mutate()}>Save changes</Button>
              </FlexItem>
              <FlexItem>
                <Button variant="secondary" isDisabled={!dirty}
                  onClick={() => { setProfile(payload.profile); setTerms(payload.vocabulary_terms) }}>Discard</Button>
              </FlexItem>
              <FlexItem>
                <Button variant="secondary" isDisabled={dirty || problems.length > 0 || record.status === 'approved'}
                  onClick={() => setApproveOpen(true)}>Approve</Button>
              </FlexItem>
              {!payload.is_builtin && (
                <FlexItem><Button variant="link" isDanger onClick={() => setDeleteOpen(true)}>Delete</Button></FlexItem>
              )}
            </Flex>
          </FlexItem>
        </Flex>
      </StackItem>

      {/* Status */}
      <StackItem>
        {error && <Alert variant="danger" isInline title={error} style={{ marginBottom: 8 }} />}
        {problems.length > 0 ? (
          <Alert variant="warning" isInline title={`${problems.length} thing${problems.length === 1 ? '' : 's'} to fix before this collection can be approved`}>
            <ul style={{ margin: 0, paddingLeft: 20 }}>
              {problems.map(p => (
                <li key={p.field + p.message}>
                  <Button variant="link" isInline onClick={() => setTab(tabForProblem(p))}>{p.message}</Button>
                </li>
              ))}
            </ul>
            {dirty && <div style={{ marginTop: 8 }}>Save your changes to re-check.</div>}
          </Alert>
        ) : record.status === 'approved' ? (
          <Alert variant="success" isInline title="Approved: ready for batch runs">
            Saving any change sends the collection back to draft until it is approved again.
          </Alert>
        ) : (
          <Alert variant="info" isInline title="Draft: ready for review">
            You can test a draft on single interviews in the Tune workspace. Once the outputs look right,
            approve it here so it can be used for batch runs.
          </Alert>
        )}
      </StackItem>

      {/* Sections */}
      <StackItem>
        <Tabs activeKey={tab} onSelect={(_e, k) => setTab(k)} mountOnEnter>
          <Tab eventKey="overview" title={tabTitle('Overview', 'overview')}>
            <SectionIntro>
              The basics. The subject is filled into nearly every prompt, so the model knows what kind of
              interview it is reading.
            </SectionIntro>
            <Form style={{ maxWidth: 820 }}>
              {OVERVIEW_FIELDS.map(info => (
                <TextField key={info.key} info={info} value={String(profile[info.key] ?? '')}
                  onChange={v => set(info.key, v as never)} problems={problems} />
              ))}
              <FormGroup label="Article before the subject" fieldId="field-article">
                <FormSelect id="field-article" value={profile.subject_article} style={{ maxWidth: 240 }}
                  onChange={(_e, v) => set('subject_article', v)}>
                  <FormSelectOption value="" label="Automatic (a / an)" />
                  <FormSelectOption value="a" label="a" />
                  <FormSelectOption value="an" label="an" />
                </FormSelect>
              </FormGroup>
              <FormGroup label="Reference facts" fieldId="field-facts">
                <div>
                  {profile.facts_file
                    ? <>On, from <code>{profile.facts_file}</code>. Used to check names and dates in summaries.</>
                    : <>Off. Summaries are checked against the transcript only.</>}
                </div>
              </FormGroup>
            </Form>
          </Tab>

          <Tab eventKey="taxonomy" title={tabTitle('Topics & events', 'taxonomy')}>
            <SectionIntro>
              Every part of an interview is labeled with one main topic, and every clip is tagged with one to three.
              Key events are the specific happenings clips can be tagged with when a narrator discusses them directly.
              Keep names short and distinct; they are used exactly as written so results can be compared across interviews.
            </SectionIntro>
            <Title headingLevel="h3" size="md" style={{ marginBottom: 8 }}>Main topics</Title>
            {problems.filter(p => p.field === 'topics' || p.field.startsWith('topic_')).map(p => (
              <Alert key={p.message} variant="danger" isInline isPlain title={p.message} />
            ))}
            <div style={{ maxWidth: 640 }}>
              <ListEditor items={profile.topics} onChange={v => set('topics', v)} placeholder="Topic" addLabel="Add topic" />
            </div>
            <Title headingLevel="h3" size="md" style={{ margin: '24px 0 8px' }}>Key events</Title>
            <SectionIntro>
              The period groups events under a heading in the clip prompt (for example “1960s-1970s”). The date is shown
              in parentheses. Both are optional.
            </SectionIntro>
            <table className="pf-v6-c-table pf-m-compact" style={{ maxWidth: 980 }}>
              <thead><tr><th style={{ width: '50%' }}>Event</th><th>Date</th><th>Period</th><th /></tr></thead>
              <tbody>
                {profile.events.map((ev, i) => (
                  <tr key={i}>
                    {(['name', 'date', 'period'] as const).map(k => (
                      <td key={k}>
                        <TextInput aria-label={`Event ${i + 1} ${k}`} value={ev[k]} style={cellInput}
                          onChange={(_e, v) => set('events', profile.events.map((x, j) => (j === i ? { ...x, [k]: v } : x)))} />
                      </td>
                    ))}
                    <td>
                      <Button variant="plain" aria-label="Remove event" icon={<MinusCircleIcon />}
                        onClick={() => set('events', profile.events.filter((_, j) => j !== i))} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Button variant="link" icon={<PlusCircleIcon />}
              onClick={() => set('events', [...profile.events, { name: '', date: '', period: profile.events.at(-1)?.period ?? '' }])}>
              Add event
            </Button>
          </Tab>

          <Tab eventKey="wording" title={tabTitle('Prompt wording', 'wording')}>
            <SectionIntro>
              These words replace the original civil-rights wording inside the prompts. Each one shows how it reads in
              context, so you can check that the sentence still makes sense for this collection.
            </SectionIntro>
            <Form style={{ maxWidth: 820 }}>
              {WORDING_FIELDS.map(info => (
                <TextField key={info.key} info={info} value={String(profile[info.key] ?? '')}
                  onChange={v => set(info.key, v as never)} problems={problems} />
              ))}
            </Form>
          </Tab>

          <Tab eventKey="scoring" title={tabTitle('Scoring examples', 'scoring')}>
            <SectionIntro>
              The quality scorers check summaries for accuracy. These examples teach them not to penalize a summary
              that fixes a name the transcript garbled, while still catching a genuinely wrong name.
            </SectionIntro>
            <Form style={{ maxWidth: 820 }}>
              {SCORING_FIELDS.map(info => (
                <TextField key={info.key} info={info} value={String(profile[info.key] ?? '')}
                  onChange={v => set(info.key, v as never)} problems={problems} />
              ))}
              <FormGroup label="How the name examples read in the prompt" fieldId="name-preview">
                <div style={{ fontStyle: 'italic', fontSize: 14 }}>
                  Summary says “{profile.name_example_correct || '…'}”, transcript says “{profile.name_example_garbled || '…'}” → summary is CORRECT<br />
                  Summary says “{profile.name_example_wrong || '…'}”, transcript says “{profile.name_example_correct || '…'}” → summary is WRONG
                </div>
              </FormGroup>
            </Form>
          </Tab>

          <Tab eventKey="clip" title={tabTitle('Clip example', 'clip')}>
            <SectionIntro>
              The clip prompt shows the model a worked example. Use a strong moment from a real interview in this
              collection, so the model sees what a good clip looks like here.
            </SectionIntro>
            <Form style={{ maxWidth: 980 }}>
              <FormGroup label="Two key events for the format example" fieldId="clip-events">
                <Flex>
                  {[0, 1].map(i => (
                    <FlexItem key={i}>
                      <FormSelect id={`clip-event-${i}`} aria-label={`Example event ${i + 1}`} style={{ minWidth: 320 }}
                        value={profile.clip_example_events[i] ?? ''}
                        onChange={(_e, v) => {
                          const next = [...profile.clip_example_events]
                          next[i] = v
                          set('clip_example_events', next.filter(Boolean))
                        }}>
                        <FormSelectOption value="" label="Choose an event…" />
                        {eventNames.map(n => <FormSelectOption key={n} value={n} label={n} />)}
                      </FormSelect>
                    </FlexItem>
                  ))}
                </Flex>
                <FormHelperText><HelperText>
                  {problems.filter(p => p.field === 'clip_example_events' || p.field.startsWith('example_event_')).map(p => (
                    <HelperTextItem key={p.message} variant="error">{p.message}</HelperTextItem>
                  ))}
                  <HelperTextItem>Shown in the output-format example; they must be events from the Topics & events tab.</HelperTextItem>
                </HelperText></FormHelperText>
              </FormGroup>
              <CommaField id="clip-keywords" label="Example keywords" values={profile.clip_example_keywords}
                onChange={v => set('clip_example_keywords', v)}
                help="Separated by commas. Shown as the extra keywords in the output-format example." />
              <FormGroup label="Example clip (JSON)" fieldId="clip-json">
                <TextArea id="clip-json" value={profile.clip_example_json} rows={22}
                  validated={clipJsonOk ? 'default' : 'error'}
                  style={{ fontFamily: 'var(--pf-t--global--font--family--mono)', fontSize: 12 }}
                  onChange={(_e, v) => set('clip_example_json', v)} />
                <FormHelperText><HelperText>
                  {!clipJsonOk && <HelperTextItem variant="error">This is not valid JSON yet.</HelperTextItem>}
                  <HelperTextItem>One complete clip record, written exactly as the model should write one.</HelperTextItem>
                </HelperText></FormHelperText>
              </FormGroup>
            </Form>
          </Tab>

          <Tab eventKey="vocab" title={tabTitle('Vocabulary & keywords', 'vocab')}>
            <SectionIntro>
              Keywords the model suggests are matched to this vocabulary, so the same idea gets the same keyword in
              every interview. Untick a term to keep it on the list without using it (for example, a suggestion you
              haven't reviewed yet).
            </SectionIntro>
            <Flex alignItems={{ default: 'alignItemsCenter' }} style={{ marginBottom: 8 }}>
              <FlexItem><SearchInput placeholder="Filter terms" value={vocabFilter} onChange={(_e, v) => setVocabFilter(v)}
                onClear={() => setVocabFilter('')} style={{ width: 280 }} /></FlexItem>
              <FlexItem>{inUse} of {terms.length} terms in use</FlexItem>
            </Flex>
            <table className="pf-v6-c-table pf-m-compact" style={{ maxWidth: 1100 }}>
              <thead><tr><th style={{ width: 60 }}>Use</th><th style={{ width: '28%' }}>Term</th><th>Definition</th><th style={{ width: 90 }}>From</th><th /></tr></thead>
              <tbody>
                {shownTerms.map(({ t, i }) => (
                  <tr key={i}>
                    <td><Checkbox id={`term-use-${i}`} aria-label={`Use ${t.term}`} isChecked={t.status === 'approved'}
                      onChange={(_e, c) => updateTerm(i, { status: c ? 'approved' : 'proposed' })} /></td>
                    <td><TextInput aria-label="Term" value={t.term} style={cellInput} onChange={(_e, v) => updateTerm(i, { term: v })} /></td>
                    <td><TextInput aria-label="Definition" value={t.definition} style={cellInput} onChange={(_e, v) => updateTerm(i, { definition: v })} /></td>
                    <td><Label isCompact color={t.source === 'user' ? 'blue' : 'grey'}>{t.source === 'built-in' ? 'built-in' : t.source}</Label></td>
                    <td><Button variant="plain" aria-label="Remove term" icon={<MinusCircleIcon />}
                      onClick={() => setTerms(ts => ts.filter((_, j) => j !== i))} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Button variant="link" icon={<PlusCircleIcon />}
              onClick={() => { setVocabFilter(''); setTerms(ts => [...ts, { term: '', definition: '', source: 'user', status: 'approved' }]) }}>
              Add term
            </Button>

            <Title headingLevel="h3" size="md" style={{ margin: '24px 0 8px' }}>Too-broad keywords</Title>
            <SectionIntro>
              Keywords so general they don't help anyone find a clip. Each gets a penalty from 0 (none) to 1 (strong)
              that pushes it down the keyword list.
            </SectionIntro>
            <table className="pf-v6-c-table pf-m-compact" style={{ maxWidth: 520 }}>
              <thead><tr><th>Keyword</th><th style={{ width: 120 }}>Penalty</th><th /></tr></thead>
              <tbody>
                {Object.entries(profile.broad_terms).map(([term, penalty]) => (
                  <tr key={term}>
                    <td>{term}</td>
                    <td><TextInput aria-label={`Penalty for ${term}`} type="number" value={penalty} min={0} max={1} step={0.1}
                      onChange={(_e, v) => set('broad_terms', { ...profile.broad_terms, [term]: Number(v) })} /></td>
                    <td><Button variant="plain" aria-label={`Remove ${term}`} icon={<MinusCircleIcon />}
                      onClick={() => { const next = { ...profile.broad_terms }; delete next[term]; set('broad_terms', next) }} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Flex style={{ marginTop: 8, maxWidth: 520 }}>
              <FlexItem grow={{ default: 'grow' }}>
                <TextInput aria-label="New broad keyword" placeholder="Add a broad keyword" value={newBroadTerm}
                  onChange={(_e, v) => setNewBroadTerm(v)} />
              </FlexItem>
              <FlexItem>
                <Button variant="secondary" isDisabled={!newBroadTerm.trim()} onClick={() => {
                  set('broad_terms', { ...profile.broad_terms, [newBroadTerm.trim().toLowerCase()]: 0.3 })
                  setNewBroadTerm('')
                }}>Add</Button>
              </FlexItem>
            </Flex>
            <Form style={{ maxWidth: 820, marginTop: 16 }}>
              <CommaField id="broad-substrings" label="Broad word parts" values={profile.broad_substrings}
                onChange={v => set('broad_substrings', v)}
                help="A one-word keyword containing any of these gets a small penalty. Separated by commas." />
              <CommaField id="broad-examples" label="Terms the summary should avoid as keywords" values={profile.broad_terms_examples}
                onChange={v => set('broad_terms_examples', v)}
                help="Named in the summary prompt as examples of keywords that are too broad. Separated by commas." />
            </Form>
          </Tab>
        </Tabs>
      </StackItem>

      <Modal isOpen={approveOpen} onClose={() => setApproveOpen(false)} variant="small" aria-label="Approve collection">
        <ModalHeader title={`Approve “${record.name}”?`} />
        <ModalBody>
          <p style={{ marginBottom: 16 }}>
            Approving says this profile has been reviewed and is ready for batch runs. Your name is saved with the approval.
          </p>
          <Form>
            <FormGroup label="Your name" fieldId="approver" isRequired>
              <TextInput id="approver" value={approver} onChange={(_e, v) => setApprover(v)} autoFocus />
            </FormGroup>
          </Form>
        </ModalBody>
        <ModalFooter>
          <Button variant="primary" isDisabled={!approver.trim() || approveMut.isPending} isLoading={approveMut.isPending}
            onClick={() => approveMut.mutate()}>Approve</Button>
          <Button variant="link" onClick={() => setApproveOpen(false)}>Cancel</Button>
        </ModalFooter>
      </Modal>

      <Modal isOpen={deleteOpen} onClose={() => setDeleteOpen(false)} variant="small" aria-label="Delete collection">
        <ModalHeader title={`Delete “${record.name}”?`} titleIconVariant="warning" />
        <ModalBody>This removes the profile and its vocabulary. Past runs keep their results. This can't be undone.</ModalBody>
        <ModalFooter>
          <Button variant="danger" isLoading={deleteMut.isPending} onClick={() => deleteMut.mutate()}>Delete</Button>
          <Button variant="link" onClick={() => setDeleteOpen(false)}>Cancel</Button>
        </ModalFooter>
      </Modal>
    </Stack>
  )
}

// ── New collection modal ───────────────────────────────────────────────

function NewCollectionModal({ profiles, onClose, onCreated }: {
  profiles: ProfileSummary[]
  onClose: () => void
  onCreated: (slug: string) => void
}) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [copyFrom, setCopyFrom] = useState(profiles.find(p => p.slug === 'fly_fishing')?.slug ?? profiles[0]?.slug ?? '')
  const mut = useMutation({
    mutationFn: () => createProfile(name.trim(), copyFrom, description.trim()),
    onSuccess: p => onCreated(p.profile.slug),
  })
  return (
    <Modal isOpen onClose={onClose} variant="small" aria-label="New collection">
      <ModalHeader title="New collection" />
      <ModalBody>
        {mut.error && <Alert variant="danger" isInline title={(mut.error as Error).message} style={{ marginBottom: 16 }} />}
        <Form>
          <FormGroup label="Name" fieldId="new-name" isRequired>
            <TextInput id="new-name" value={name} onChange={(_e, v) => setName(v)} autoFocus
              placeholder="e.g. American Music Oral History" />
          </FormGroup>
          <FormGroup label="Description" fieldId="new-description">
            <TextArea id="new-description" value={description} onChange={(_e, v) => setDescription(v)} autoResize />
          </FormGroup>
          <FormGroup label="Start from a copy of" fieldId="new-copy">
            <FormSelect id="new-copy" value={copyFrom} onChange={(_e, v) => setCopyFrom(v)}>
              {profiles.map(p => <FormSelectOption key={p.slug} value={p.slug} label={p.name} />)}
            </FormSelect>
            <FormHelperText><HelperText><HelperTextItem>
              The copy starts as a draft. Replace its topics, events, wording and vocabulary with ones that fit your collection.
            </HelperTextItem></HelperText></FormHelperText>
          </FormGroup>
        </Form>
      </ModalBody>
      <ModalFooter>
        <Button variant="primary" isDisabled={!name.trim() || !copyFrom || mut.isPending} isLoading={mut.isPending}
          onClick={() => mut.mutate()}>Create draft</Button>
        <Button variant="link" onClick={onClose}>Cancel</Button>
      </ModalFooter>
    </Modal>
  )
}

// ── Page ───────────────────────────────────────────────────────────────

export default function CollectionsPage() {
  const { slug } = useParams<{ slug?: string }>()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [newOpen, setNewOpen] = useState(false)

  const listQ = useQuery({ queryKey: ['profiles'], queryFn: fetchProfiles })
  const profiles = listQ.data ?? []
  const selected = slug ?? profiles[0]?.slug
  const profileQ = useQuery({
    queryKey: ['profile', selected],
    queryFn: () => fetchProfile(selected!),
    enabled: !!selected,
  })

  function refreshAfterChange(p?: ProfilePayload) {
    if (p) qc.setQueryData(['profile', p.profile.slug], p)
    qc.invalidateQueries({ queryKey: ['profiles'] })
    qc.invalidateQueries({ queryKey: ['session'] })
  }

  return (
    <Page masthead={<AppNav />}>
      <PageSection>
        <Title headingLevel="h1" size="2xl">Collections</Title>
        <p style={{ marginTop: 8, maxWidth: 860 }}>
          A collection profile tells the pipeline what your archive is about: its main topics, key events,
          vocabulary, and the wording used inside the prompts. Pick the collection when you upload an interview.
        </p>
      </PageSection>
      <PageSection isFilled>
        {listQ.isLoading && <Spinner />}
        {listQ.error && <Alert variant="danger" isInline title="Couldn't load collections" />}
        <Flex alignItems={{ default: 'alignItemsFlexStart' }} flexWrap={{ default: 'nowrap' }} spaceItems={{ default: 'spaceItemsXl' }}>
          <FlexItem style={{ width: 260, flexShrink: 0 }}>
            <Stack hasGutter>
              {profiles.map(p => (
                <StackItem key={p.slug}>
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => navigate(`/collections/${p.slug}`)}
                    onKeyDown={e => e.key === 'Enter' && navigate(`/collections/${p.slug}`)}
                    style={{
                      padding: '10px 12px',
                      borderRadius: 6,
                      cursor: 'pointer',
                      border: '1px solid var(--pf-t--global--border--color--default)',
                      background: p.slug === selected ? 'var(--pf-t--global--background--color--secondary--default)' : undefined,
                      borderLeft: p.slug === selected ? '4px solid var(--pf-t--global--border--color--clicked)' : undefined,
                    }}
                  >
                    <div style={{ fontWeight: 600 }}>{p.name}</div>
                    <div style={{ marginTop: 4 }}>
                      {p.status === 'approved'
                        ? <Label isCompact color="green">Approved</Label>
                        : <Label isCompact color="orange">Draft</Label>}
                    </div>
                  </div>
                </StackItem>
              ))}
              <StackItem>
                <Button variant="secondary" icon={<PlusCircleIcon />} onClick={() => setNewOpen(true)} isBlock>
                  New collection
                </Button>
              </StackItem>
            </Stack>
          </FlexItem>
          <FlexItem grow={{ default: 'grow' }} style={{ minWidth: 0 }}>
            {profileQ.isLoading && <Spinner />}
            {profileQ.error && <Alert variant="danger" isInline title={(profileQ.error as Error).message} />}
            {profileQ.data && (
              <ProfileEditor
                key={profileQ.data.profile.slug}
                payload={profileQ.data}
                onSaved={refreshAfterChange}
                onDeleted={() => { refreshAfterChange(); navigate('/collections') }}
              />
            )}
          </FlexItem>
        </Flex>
      </PageSection>
      {newOpen && (
        <NewCollectionModal
          profiles={profiles}
          onClose={() => setNewOpen(false)}
          onCreated={s => { setNewOpen(false); refreshAfterChange(); navigate(`/collections/${s}`) }}
        />
      )}
    </Page>
  )
}

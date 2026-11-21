// Collection profiles: types and API calls shared by the Collections page and the Tune workspace.

export interface ProfileSummary {
  slug: string
  name: string
  status: 'draft' | 'approved'
  source: 'built-in' | 'app'
  updated_at: string
  approved_at: string | null
  approved_by: string | null
}

export interface ProfileEvent {
  name: string
  date: string
  period: string
}

export interface Profile {
  slug: string
  name: string
  description: string
  status: string
  subject: string
  subject_title: string
  subject_article: string
  community_term: string
  participant_term: string
  participation_term: string
  evaluator_specialty: string
  history_scope: string
  activity_examples: string
  self_context_example: string
  topic_flow_example: string
  summary_style_example: string
  known_figures_examples: string
  name_example_correct: string
  name_example_garbled: string
  name_example_wrong: string
  feedback_add_example: string
  topics: string[]
  events: ProfileEvent[]
  clip_example_events: string[]
  clip_example_keywords: string[]
  clip_example_json: string
  broad_terms: Record<string, number>
  broad_substrings: string[]
  broad_terms_examples: string[]
  keyword_source: string
  facts_file: string | null
  facts: Record<string, unknown>
}

export interface VocabTerm {
  id?: number
  term: string
  definition: string
  source: string
  status: 'approved' | 'proposed'
}

export interface Problem {
  field: string
  message: string
}

export interface ProfilePayload {
  profile: Profile
  record: ProfileSummary & { created_at: string }
  vocabulary_terms: VocabTerm[]
  problems: Problem[]
  is_builtin: boolean
  is_default: boolean
}

async function asJson<T>(r: Response): Promise<T> {
  const data = await r.json().catch(() => ({}))
  if (!r.ok) {
    const err = new Error((data as { error?: string }).error || `Request failed (${r.status})`) as Error & {
      problems?: Problem[]
    }
    err.problems = (data as { problems?: Problem[] }).problems
    throw err
  }
  return data as T
}

export async function fetchProfiles(): Promise<ProfileSummary[]> {
  const r = await fetch('/api/profiles')
  return (await asJson<{ profiles: ProfileSummary[] }>(r)).profiles
}

export async function fetchProfile(slug: string): Promise<ProfilePayload> {
  return asJson(await fetch(`/api/profiles/${encodeURIComponent(slug)}`))
}

export async function saveProfile(slug: string, profile: Profile, vocabulary_terms: VocabTerm[]): Promise<ProfilePayload> {
  return asJson(
    await fetch(`/api/profiles/${encodeURIComponent(slug)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profile, vocabulary_terms }),
    }),
  )
}

export async function approveProfile(slug: string, approved_by: string): Promise<ProfilePayload> {
  return asJson(
    await fetch(`/api/profiles/${encodeURIComponent(slug)}/approve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approved_by }),
    }),
  )
}

export async function createProfile(name: string, copy_from: string, description: string): Promise<ProfilePayload> {
  return asJson(
    await fetch('/api/profiles', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, copy_from, description }),
    }),
  )
}

export async function deleteProfile(slug: string): Promise<void> {
  await asJson(await fetch(`/api/profiles/${encodeURIComponent(slug)}`, { method: 'DELETE' }))
}

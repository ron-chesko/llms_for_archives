import type React from 'react'
import { forwardRef, useRef, useState } from 'react'
import {
  CodeBlock,
  CodeBlockCode,
  EmptyState,
  EmptyStateBody,
  ExpandableSection,
  Label,
  LabelGroup,
  Spinner,
} from '@patternfly/react-core'

const tblStyle: React.CSSProperties = { width: '100%', borderCollapse: 'collapse', fontSize: '0.8rem' }
const thStyle: React.CSSProperties = { textAlign: 'left', padding: '4px 8px', borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)', color: 'var(--pf-v6-global--Color--200)', fontWeight: 600 }
const tdStyle: React.CSSProperties = { padding: '4px 8px', borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)', verticalAlign: 'top' }
import { MetadataForm, type MetadataSchema } from './MetadataForm'
import { VideoPlayer, type VideoPlayerHandle } from './VideoPlayer'

export interface VideoSource {
  youtubeVideoId: string | null
  streamingUrl: string | null
  localFile: File | null
}

// Shared embedded video sidebar used by TOC, chapterization, summarization, questions
const EmbeddedVideoPanel = forwardRef<VideoPlayerHandle, { videoSource: VideoSource; cueLabel: string | null }>(
  function EmbeddedVideoPanel({ videoSource, cueLabel }, ref) {
    return (
      <div style={{ flexShrink: 0, width: 280 }}>
        <VideoPlayer
          ref={ref}
          youtubeVideoId={videoSource.youtubeVideoId}
          streamingUrl={videoSource.streamingUrl}
          localFile={videoSource.localFile}
          onTimeUpdate={() => {}}
        />
        <div style={{ fontSize: '0.75rem', marginTop: 4, color: 'var(--pf-v6-global--Color--200)', minHeight: 18 }}>
          {cueLabel ? <>Cued to: <strong style={{ color: 'var(--pf-v6-global--Color--100)' }}>{cueLabel}</strong></> : 'Click a timestamp to seek'}
        </div>
      </div>
    )
  }
)

// ── Utility ───────────────────────────────────────────────────────────────

export function timeStringToSeconds(t: string): number {
  // "HH:MM:SS,mmm" or "HH:MM:SS.mmm" or "MM:SS"
  const clean = t.replace(',', '.')
  const parts = clean.split(':')
  if (parts.length === 3) {
    return parseInt(parts[0]) * 3600 + parseInt(parts[1]) * 60 + parseFloat(parts[2])
  }
  if (parts.length === 2) {
    return parseInt(parts[0]) * 60 + parseFloat(parts[1])
  }
  return parseFloat(clean)
}

function TimeTag({ t, onClick }: { t: string; onClick?: () => void }) {
  return (
    <span
      onClick={onClick}
      style={{
        fontSize: '0.7rem',
        fontVariantNumeric: 'tabular-nums',
        color: onClick ? 'var(--pf-v6-global--link--Color)' : 'var(--pf-v6-global--Color--200)',
        cursor: onClick ? 'pointer' : 'default',
        marginLeft: 6,
      }}
    >
      {t}
    </span>
  )
}

// ── Step-specific renderers ───────────────────────────────────────────────

function LabelingOutput({ output }: { output: unknown }) {
  // Unwrap all possible cache formats:
  //   plain array (current)  →  [...]
  //   old _run_step wrap     →  {"result": [...]}
  //   old dev-mode wrap      →  {"block_topics": [...]}
  const o = output as Record<string, unknown>
  const raw: unknown[] = Array.isArray(output) ? output
    : Array.isArray(o?.result) ? (o.result as unknown[])
    : Array.isArray(o?.block_topics) ? (o.block_topics as unknown[])
    : []

  type Block = { block_number?: number; main_topic_category?: string; primary_topic?: string; subtopics?: string[] }
  const blocks = raw as Block[]
  if (!blocks.length) return <NoOutput />

  const preview = blocks.slice(0, 15)
  return (
    <div>
      <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)', marginBottom: 8 }}>
        Showing first {preview.length} of {blocks.length} blocks
      </div>
      {preview.map((b, i) => (
        <div key={b.block_number ?? i} style={{ marginBottom: 8 }}>
          <Label color="green" isCompact style={{ marginRight: 4 }}>
            {b.main_topic_category || b.primary_topic || '(unlabeled)'}
          </Label>
          {(b.subtopics ?? []).slice(0, 3).map((s, j) => (
            <Label key={j} color="grey" isCompact style={{ marginRight: 4 }}>
              {s}
            </Label>
          ))}
        </div>
      ))}
    </div>
  )
}

function TocOutput({ output, onTimestampClick, videoSource }: { output: unknown; onTimestampClick?: (s: number) => void; videoSource?: VideoSource }) {
  const bundle = output as { toc?: Array<{ topic: string; start_time: string; end_time: string; subtopics?: Array<{ label: string; start_time: string }> }> }
  const toc = bundle?.toc
  const playerRef = useRef<VideoPlayerHandle>(null)
  const [cueLabel, setCueLabel] = useState<string | null>(null)
  const hasVideo = !!(videoSource && (videoSource.youtubeVideoId || videoSource.streamingUrl || videoSource.localFile))

  if (!Array.isArray(toc) || !toc.length) return <NoOutput />

  function seek(t: string) {
    const s = timeStringToSeconds(t)
    playerRef.current?.seekTo(s)
    setCueLabel(t)
    onTimestampClick?.(s)
  }

  return (
    <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
      {hasVideo && <EmbeddedVideoPanel ref={playerRef} videoSource={videoSource!} cueLabel={cueLabel} />}
      <div style={{ flex: 1 }}>
        {toc.map((entry, i) => (
          <div key={i} style={{ marginBottom: 12 }}>
            <div
              style={{ fontWeight: 500, cursor: 'pointer' }}
              onClick={() => seek(entry.start_time)}
            >
              {entry.topic}
              <TimeTag t={entry.start_time} onClick={() => seek(entry.start_time)} />
            </div>
            {(entry.subtopics ?? []).map((sub, j) => (
              <div
                key={j}
                style={{ paddingLeft: 20, fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)', cursor: 'pointer' }}
                onClick={() => seek(sub.start_time)}
              >
                › {sub.label}
                <TimeTag t={sub.start_time} />
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

function ChapterizationOutput({ output, onTimestampClick, videoSource }: { output: unknown; onTimestampClick?: (s: number) => void; videoSource?: VideoSource }) {
  // Output can be the raw breaks array OR {chapter_breaks, chapter_breaks_preview}
  type Preview = { chapter: number; start_time: string; end_time: string; words: number; snippet: string }
  const o = output as Record<string, unknown>
  const preview: Preview[] = Array.isArray(o?.chapter_breaks_preview)
    ? (o.chapter_breaks_preview as Preview[])
    : []
  const rawBreaks: Array<[number, number]> = Array.isArray(output)
    ? (output as Array<[number, number]>)
    : Array.isArray(o?.chapter_breaks)
    ? (o.chapter_breaks as Array<[number, number]>)
    : []

  const playerRef = useRef<VideoPlayerHandle>(null)
  const [cueLabel, setCueLabel] = useState<string | null>(null)
  const hasVideo = !!(videoSource && (videoSource.youtubeVideoId || videoSource.streamingUrl || videoSource.localFile))

  if (!preview.length && !rawBreaks.length) return <NoOutput />

  function seek(t: string) {
    const s = timeStringToSeconds(t)
    playerRef.current?.seekTo(s)
    setCueLabel(t)
    onTimestampClick?.(s)
  }

  if (preview.length) {
    return (
      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
        {hasVideo && <EmbeddedVideoPanel ref={playerRef} videoSource={videoSource!} cueLabel={cueLabel} />}
        <div style={{ flex: 1, fontSize: '0.875rem' }}>
          <div style={{ marginBottom: 8, color: 'var(--pf-v6-global--Color--200)' }}>
            {preview.length} chapter {preview.length === 1 ? 'break' : 'breaks'} detected
          </div>
          {preview.map((ch) => (
            <div key={ch.chapter} style={{ padding: '6px 0', borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)' }}>
              <div
                style={{ fontWeight: 500, cursor: 'pointer' }}
                onClick={() => seek(ch.start_time)}
              >
                Chapter {ch.chapter}:
                <TimeTag t={ch.start_time} onClick={() => seek(ch.start_time)} />
                {' – '}
                <TimeTag t={ch.end_time} />
              </div>
              <div style={{ color: 'var(--pf-v6-global--Color--200)', marginTop: 2 }}>
                {ch.words} words · <em>{ch.snippet?.slice(0, 120)}{ch.snippet?.length > 120 ? '…' : ''}</em>
              </div>
            </div>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div style={{ fontSize: '0.875rem' }}>
      <div style={{ marginBottom: 8, color: 'var(--pf-v6-global--Color--200)' }}>
        {rawBreaks.length} chapter {rawBreaks.length === 1 ? 'break' : 'breaks'} detected
      </div>
      {rawBreaks.map(([start, end], i) => (
        <div key={i} style={{ padding: '4px 0', borderBottom: '1px solid var(--pf-v6-global--BorderColor--100)' }}>
          Chapter {i + 1}: segments {start}–{end}
        </div>
      ))}
    </div>
  )
}

interface MainSummaryData {
  summary?: string
  key_themes?: string[]
  historical_significance?: string
}

function SummarizationOutput({ output, onTimestampClick, videoSource }: { output: unknown; onTimestampClick?: (s: number) => void; videoSource?: VideoSource }) {
  // The step returns {main_summary: {...}, chapters: [...]}; older outputs had the summary fields at the top level.
  const raw = output as MainSummaryData & {
    main_summary?: MainSummaryData | null
    main?: MainSummaryData | null
    chapters?: Array<{ chapter_number: number; title: string; start_time: string; summary: string }>
  }
  const main = raw?.main_summary ?? raw?.main ?? raw
  const data = {
    summary: main?.summary,
    key_themes: main?.key_themes,
    historical_significance: main?.historical_significance,
    chapters: raw?.chapters,
  }
  const playerRef = useRef<VideoPlayerHandle>(null)
  const [cueLabel, setCueLabel] = useState<string | null>(null)
  const hasVideo = !!(videoSource && (videoSource.youtubeVideoId || videoSource.streamingUrl || videoSource.localFile))
  const hasChapters = (data?.chapters?.length ?? 0) > 0

  if (!data?.summary && !hasChapters) return <NoOutput />

  function seek(t: string) {
    const s = timeStringToSeconds(t)
    playerRef.current?.seekTo(s)
    setCueLabel(t)
    onTimestampClick?.(s)
  }

  const textContent = (
    <div style={{ flex: 1 }}>
      {data.summary && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ fontWeight: 500, marginBottom: 4 }}>Summary</div>
          <p style={{ fontSize: '0.875rem', margin: 0 }}>{data.summary}</p>
        </div>
      )}
      {(data.key_themes ?? []).length > 0 && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ fontWeight: 500, marginBottom: 6 }}>Key themes</div>
          <LabelGroup>
            {(data.key_themes ?? []).map((t, i) => <Label key={i} color="blue" isCompact>{t}</Label>)}
          </LabelGroup>
        </div>
      )}
      {data.historical_significance && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ fontWeight: 500, marginBottom: 4 }}>Historical significance</div>
          <p style={{ fontSize: '0.875rem', margin: 0 }}>{data.historical_significance}</p>
        </div>
      )}
      {hasChapters && (
        <div>
          <div style={{ fontWeight: 500, marginBottom: 8 }}>Chapters</div>
          {(data.chapters ?? []).map((ch, i) => (
            <div key={i} style={{ marginBottom: 12, paddingLeft: 12, borderLeft: '3px solid var(--pf-v6-global--BorderColor--100)' }}>
              <div
                style={{ fontWeight: 500, cursor: ch.start_time ? 'pointer' : 'default' }}
                onClick={() => ch.start_time && seek(ch.start_time)}
              >
                {ch.title}
              </div>
              {ch.start_time && (
                <div style={{ fontSize: '0.7rem', marginBottom: 4 }}>
                  <TimeTag t={ch.start_time} onClick={() => seek(ch.start_time)} />
                </div>
              )}
              <div style={{ fontSize: '0.8rem' }}>{ch.summary}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )

  if (hasVideo && hasChapters) {
    return (
      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
        <EmbeddedVideoPanel ref={playerRef} videoSource={videoSource!} cueLabel={cueLabel} />
        {textContent}
      </div>
    )
  }
  return textContent
}

function QuestionsOutput({ output, onTimestampClick, videoSource }: { output: unknown; onTimestampClick?: (s: number) => void; videoSource?: VideoSource }) {
  const data = output as { questions?: Array<{ question_id: string; question_text: string; start_time: string; end_time: string; status: string }> }
  const rows = data?.questions ?? (Array.isArray(output) ? output as typeof data.questions : [])
  const playerRef = useRef<VideoPlayerHandle>(null)
  const [cueLabel, setCueLabel] = useState<string | null>(null)
  const hasVideo = !!(videoSource && (videoSource.youtubeVideoId || videoSource.streamingUrl || videoSource.localFile))

  if (!rows?.length) return <NoOutput />

  function seek(t: string) {
    const s = timeStringToSeconds(t)
    playerRef.current?.seekTo(s)
    setCueLabel(t)
    onTimestampClick?.(s)
  }

  const statusColor = (s: string): 'green' | 'grey' | 'orange' => s === 'verified' ? 'green' : s === 'needs_review' ? 'orange' : 'grey'
  return (
    <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
      {hasVideo && <EmbeddedVideoPanel ref={playerRef} videoSource={videoSource!} cueLabel={cueLabel} />}
      <div style={{ flex: 1, overflowX: 'auto' }}>
        <table style={tblStyle} aria-label="Detected questions">
          <thead>
            <tr>
              <th style={thStyle}>Question</th>
              <th style={thStyle}>Start</th>
              <th style={thStyle}>End</th>
              <th style={thStyle}>Status</th>
            </tr>
          </thead>
          <tbody>
            {(rows ?? []).map((row, i) => (
              <tr key={row?.question_id ?? i}>
                <td style={tdStyle}>{row?.question_text}</td>
                <td style={{ ...tdStyle, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
                  <TimeTag t={row?.start_time} onClick={row?.start_time ? () => seek(row.start_time) : undefined} />
                </td>
                <td style={{ ...tdStyle, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
                  <TimeTag t={row?.end_time} onClick={row?.end_time ? () => seek(row.end_time) : undefined} />
                </td>
                <td style={tdStyle}><Label color={statusColor(row?.status ?? '')} isCompact>{row?.status ?? 'unreviewed'}</Label></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ── Tuning ─────────────────────────────────────────────────────────────

interface TuningScores {
  accuracy_score?: number
  quality_score?: number
  errors?: string[]
  improvements?: string[]
}

interface TuningAttempt {
  attempt: number
  accuracy_score: number
  quality_score: number
  errors: string[]
  improvements: string[]
  rewritten_after: boolean
}

interface MainTuning {
  summary?: MainSummaryData
  scores?: TuningScores
  regenerated?: boolean
  retries?: number
  attempts?: number
  stop_reason?: 'passed' | 'near_threshold' | 'plateau' | 'max_attempts'
  early_exit_reason?: string
  thresholds?: { accuracy: number; quality: number; max_attempts: number }
  history?: TuningAttempt[]
}

interface ChapterTuning {
  chapter?: { chapter_number?: number; title?: string; start_time?: string; summary?: string }
  scores?: TuningScores
}

const STOP_REASONS: Record<string, { label: string; color: 'green' | 'blue' | 'orange'; text: string }> = {
  passed: { label: 'Passed', color: 'green', text: 'Both scores reached the pass mark.' },
  near_threshold: {
    label: 'Accepted (close to pass mark)', color: 'blue',
    text: 'After a rewrite, both scores were within 3 points of the pass mark, so it was accepted.',
  },
  plateau: {
    label: 'Stopped: rewrites stopped helping', color: 'orange',
    text: 'A rewrite did not raise the total score by at least 3 points, so tuning stopped and kept the best-scoring version.',
  },
  max_attempts: {
    label: 'Did not pass', color: 'orange',
    text: 'It used every attempt without reaching the pass mark. The best-scoring version was kept.',
  },
}

const mutedText: React.CSSProperties = { color: 'var(--pf-v6-global--Color--200)' }
const warnText: React.CSSProperties = { color: 'var(--pf-t--global--text--color--status--warning--default)' }

/** "Accuracy 91 · Quality 88" with below-pass-mark numbers highlighted. */
function ScoreChips({ scores, passAcc, passQual }: { scores?: TuningScores; passAcc: number; passQual: number }) {
  if (scores?.accuracy_score === undefined && scores?.quality_score === undefined) {
    return <Label isCompact color="grey">not scored</Label>
  }
  const acc = scores?.accuracy_score ?? 0
  const qual = scores?.quality_score ?? 0
  const below = acc < passAcc || qual < passQual
  return (
    <span style={{ fontSize: '0.75rem', display: 'inline-flex', gap: 6, alignItems: 'center' }}>
      <span style={acc < passAcc ? warnText : mutedText}>Accuracy <strong>{acc}</strong></span>
      <span style={mutedText}>·</span>
      <span style={qual < passQual ? warnText : mutedText}>Quality <strong>{qual}</strong></span>
      {below && <Label isCompact color="orange">below pass mark</Label>}
    </span>
  )
}

function IssueList({ title, items, warn }: { title: string; items?: string[]; warn?: boolean }) {
  if (!items?.length) return null
  return (
    <div style={{ marginTop: 4, fontSize: '0.75rem' }}>
      <span style={warn ? warnText : mutedText}>{title}:</span>
      <ul style={{ margin: '2px 0 0', paddingLeft: 18, listStyle: 'disc' }}>
        {items.map((it, i) => <li key={i}>{it}</li>)}
      </ul>
    </div>
  )
}

function TuningHistory({ main, passAcc, passQual }: { main: MainTuning; passAcc: number; passQual: number }) {
  const history = main.history ?? []
  const [open, setOpen] = useState(false)
  if (!history.length) {
    return (
      <div style={{ ...mutedText, fontSize: '0.8rem' }}>
        {main.regenerated ? `Rewritten ${main.retries ?? 0} time(s).` : 'Passed on the first grading.'}{' '}
        Attempt-by-attempt details weren't recorded for this run. Run tuning again to see them.
      </div>
    )
  }
  const attempts = main.attempts ?? history.length
  const rewrites = history.filter(h => h.rewritten_after).length
  const summaryLine = `Graded ${attempts} time${attempts === 1 ? '' : 's'}, ` +
    (rewrites ? `rewritten ${rewrites === 1 ? 'once' : `${rewrites} times`} using the grader's feedback` : 'no rewrite needed')
  return (
    <ExpandableSection
      toggleText={open ? `${summaryLine} (hide attempts)` : `${summaryLine} (show attempts)`}
      isExpanded={open}
      onToggle={(_e, v) => setOpen(v)}
    >
      <table style={tblStyle}>
        <thead>
          <tr>
            <th style={thStyle}>Attempt</th>
            <th style={thStyle}>Accuracy</th>
            <th style={thStyle}>Quality</th>
            <th style={thStyle}>What the grader flagged</th>
          </tr>
        </thead>
        <tbody>
          {history.map(h => (
            <tr key={h.attempt}>
              <td style={tdStyle}>{h.attempt}</td>
              <td style={{ ...tdStyle, ...(h.accuracy_score < passAcc ? warnText : {}) }}>{h.accuracy_score}</td>
              <td style={{ ...tdStyle, ...(h.quality_score < passQual ? warnText : {}) }}>{h.quality_score}</td>
              <td style={tdStyle}>
                {h.errors.length === 0
                  ? <span style={mutedText}>No errors</span>
                  : <ul style={{ margin: 0, paddingLeft: 16, listStyle: 'disc' }}>{h.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}
                {h.rewritten_after && (
                  <div style={{ marginTop: 4, fontStyle: 'italic' }}>
                    {h.errors.length
                      ? `→ Rewritten to fix ${h.errors.length === 1 ? 'this' : 'these'}`
                      : '→ Below the pass mark without specific errors, so it was rewritten to improve the scores'}
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </ExpandableSection>
  )
}

function TuningOutput({ output, onTimestampClick, videoSource }: { output: unknown; onTimestampClick?: (s: number) => void; videoSource?: VideoSource }) {
  const data = output as { main_summary?: MainTuning | null; chapters?: ChapterTuning[] }
  const main = data?.main_summary ?? null
  const chapters = data?.chapters ?? []
  const playerRef = useRef<VideoPlayerHandle>(null)
  const [cueLabel, setCueLabel] = useState<string | null>(null)
  const hasVideo = !!(videoSource && (videoSource.youtubeVideoId || videoSource.streamingUrl || videoSource.localFile))
  if (!main?.scores && chapters.length === 0) return <NoOutput />

  function seek(t: string) {
    const s = timeStringToSeconds(t)
    playerRef.current?.seekTo(s)
    setCueLabel(t)
    onTimestampClick?.(s)
  }

  const passAcc = main?.thresholds?.accuracy ?? 80
  const passQual = main?.thresholds?.quality ?? 80
  const stop = STOP_REASONS[main?.stop_reason ?? main?.early_exit_reason ?? (main?.regenerated === false ? 'passed' : '')]
  const summary = main?.summary

  const textContent = (
    <div style={{ flex: 1, fontSize: '0.875rem' }}>
      {main?.scores && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 4 }}>
            <span style={{ fontWeight: 500 }}>Summary (after tuning)</span>
            {stop && <Label color={stop.color} isCompact>{stop.label}</Label>}
            <ScoreChips scores={main.scores} passAcc={passAcc} passQual={passQual} />
          </div>
          {summary?.summary && <p style={{ margin: '0 0 8px' }}>{summary.summary}</p>}
          {stop && <div style={{ ...mutedText, fontSize: '0.8rem', marginBottom: 4 }}>{stop.text} Pass mark: {passAcc} accuracy, {passQual} quality.</div>}
          <TuningHistory main={main} passAcc={passAcc} passQual={passQual} />
          <IssueList title="Still flagged in the kept version" items={main.scores.errors} warn />
          <IssueList title="Optional suggestions (not errors)" items={main.scores.improvements} />
        </div>
      )}
      {(summary?.key_themes ?? []).length > 0 && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ fontWeight: 500, marginBottom: 6 }}>Key themes</div>
          <LabelGroup>
            {(summary?.key_themes ?? []).map((t, i) => <Label key={i} color="blue" isCompact>{t}</Label>)}
          </LabelGroup>
        </div>
      )}
      {summary?.historical_significance && (
        <div style={{ marginBottom: 16 }}>
          <div style={{ fontWeight: 500, marginBottom: 4 }}>Historical significance</div>
          <p style={{ margin: 0 }}>{summary.historical_significance}</p>
        </div>
      )}
      {chapters.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div style={{ fontWeight: 500, marginBottom: 2 }}>Chapters</div>
          <div style={{ ...mutedText, fontSize: '0.8rem', marginBottom: 8 }}>
            Each chapter summary is graded once; chapters are not rewritten.
          </div>
          {chapters.map((c, i) => {
            const ch = c.chapter ?? {}
            return (
              <div key={i} style={{ marginBottom: 12, paddingLeft: 12, borderLeft: '3px solid var(--pf-v6-global--BorderColor--100)' }}>
                <div style={{ fontWeight: 500, cursor: ch.start_time ? 'pointer' : 'default' }}
                  onClick={() => ch.start_time && seek(ch.start_time)}>
                  {ch.title ?? `Chapter ${ch.chapter_number ?? i + 1}`}
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', margin: '2px 0 4px' }}>
                  {ch.start_time && <span style={{ fontSize: '0.7rem' }}><TimeTag t={ch.start_time} onClick={() => seek(ch.start_time!)} /></span>}
                  <ScoreChips scores={c.scores} passAcc={passAcc} passQual={passQual} />
                </div>
                {ch.summary && <div style={{ fontSize: '0.8rem' }}>{ch.summary}</div>}
                <IssueList title="Grader flagged" items={c.scores?.errors} warn />
                <IssueList title="Suggestions" items={c.scores?.improvements} />
              </div>
            )
          })}
        </div>
      )}
      <div style={{ ...mutedText, fontSize: '0.75rem', borderTop: '1px solid var(--pf-v6-global--BorderColor--100)', paddingTop: 8 }}>
        Scores come from an AI grader, so use them as a first check, not proof. The grader reads only the first
        12,000 characters of the transcript for the main summary (roughly the first 14 minutes) and the first
        4,000 characters of each chapter, so details from later in the interview are not checked.
      </div>
    </div>
  )

  if (hasVideo && chapters.length > 0) {
    return (
      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
        <EmbeddedVideoPanel ref={playerRef} videoSource={videoSource!} cueLabel={cueLabel} />
        {textContent}
      </div>
    )
  }
  return textContent
}

function EngagementOutput({ output }: { output: unknown }) {
  const data = output as {
    overall_score?: { total?: number; max_possible?: number; category?: string }
    overall_assessment?: string
    dimension_scores?: Record<string, {
      total?: number; max_possible?: number; overall_assessment?: string
      // legacy field names kept for safety
      score?: number; notes?: string
    }>
  }
  if (!data?.overall_score) return <NoOutput />
  return (
    <div>
      <div style={{ marginBottom: 8, display: 'flex', alignItems: 'center', gap: 12 }}>
        <span style={{ fontSize: '2rem', fontWeight: 700 }}>{data.overall_score.total}</span>
        <span style={{ fontSize: '1rem', color: 'var(--pf-v6-global--Color--200)' }}>
          / {data.overall_score.max_possible ?? 100}
        </span>
        {data.overall_score.category && (
          <Label color="blue">{data.overall_score.category}</Label>
        )}
      </div>
      {data.overall_assessment && (
        <p style={{ fontSize: '0.875rem', marginBottom: 16, color: 'var(--pf-v6-global--Color--100)' }}>
          {data.overall_assessment}
        </p>
      )}
      {data.dimension_scores && (
        <table style={tblStyle} aria-label="Engagement dimensions">
          <thead>
            <tr>
              <th style={thStyle}>Dimension</th>
              <th style={thStyle}>Score</th>
              <th style={thStyle}>Assessment</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data.dimension_scores).map(([name, dim]) => {
              const score = dim.total ?? dim.score ?? '—'
              const maxPossible = dim.max_possible ?? '—'
              const assessment = dim.overall_assessment ?? dim.notes ?? ''
              return (
                <tr key={name}>
                  <td style={tdStyle} title={name}>
                    {name.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())}
                  </td>
                  <td style={{ ...tdStyle, whiteSpace: 'nowrap', fontWeight: 600 }}>
                    {score}/{maxPossible}
                  </td>
                  <td style={{ ...tdStyle, color: 'var(--pf-v6-global--Color--200)', fontSize: '0.8rem' }}>
                    {assessment.slice(0, 120)}{assessment.length > 120 ? '…' : ''}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </div>
  )
}

function ClipsOutput({ output, onTimestampClick, videoSource }: {
  output: unknown
  onTimestampClick?: (s: number) => void
  videoSource?: VideoSource
}) {
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null)
  const embeddedPlayerRef = useRef<VideoPlayerHandle>(null)

  const data = output as {
    clips?: Array<{
      clip_id: string
      clip_title: string
      timestamp_start: string
      timestamp_end: string
      duration?: string
      scores?: { total_score?: number }
      thematic_tags?: { main_topics?: string[] }
    }>
    extraction_summary?: { total_clips_extracted: number; average_clip_score: number }
  }
  const clips = data?.clips
  if (!Array.isArray(clips) || !clips.length) return <NoOutput />

  const hasVideo = !!(videoSource && (videoSource.youtubeVideoId || videoSource.streamingUrl || videoSource.localFile))

  function handleClipClick(i: number) {
    const clip = clips![i]
    const startSecs = timeStringToSeconds(clip.timestamp_start)
    setSelectedIdx(i)
    embeddedPlayerRef.current?.seekTo(startSecs)
    onTimestampClick?.(startSecs)
  }

  function scoreColor(score: number | undefined): 'green' | 'blue' | 'orange' | 'grey' {
    if (score === undefined) return 'grey'
    if (score >= 80) return 'green'
    if (score >= 60) return 'blue'
    if (score >= 40) return 'orange'
    return 'grey'
  }

  const selectedClip = selectedIdx !== null ? clips[selectedIdx] : null

  return (
    <div>
      {data.extraction_summary && (
        <div style={{ marginBottom: 12, fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
          {data.extraction_summary.total_clips_extracted} clips · avg score {data.extraction_summary.average_clip_score?.toFixed(1)}
        </div>
      )}
      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
        {hasVideo && (
          <div style={{ flexShrink: 0, width: 300 }}>
            <VideoPlayer
              ref={embeddedPlayerRef}
              youtubeVideoId={videoSource!.youtubeVideoId}
              streamingUrl={videoSource!.streamingUrl}
              localFile={videoSource!.localFile}
              onTimeUpdate={() => {}}
            />
            {selectedClip && (
              <div style={{ fontSize: '0.75rem', marginTop: 6, color: 'var(--pf-v6-global--Color--200)', lineHeight: 1.4 }}>
                <strong style={{ color: 'var(--pf-v6-global--Color--100)' }}>{selectedClip.clip_title}</strong>
                <br />
                {selectedClip.timestamp_start} – {selectedClip.timestamp_end}
              </div>
            )}
            {!selectedClip && (
              <div style={{ fontSize: '0.75rem', marginTop: 6, color: 'var(--pf-v6-global--Color--200)' }}>
                Click a clip to seek video
              </div>
            )}
          </div>
        )}
        <div style={{ flex: 1, display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: 8 }}>
          {clips.map((clip, i) => {
            const score = clip.scores?.total_score
            const isSelected = i === selectedIdx
            return (
              <div
                key={clip.clip_id ?? i}
                onClick={() => handleClipClick(i)}
                style={{
                  border: isSelected
                    ? '2px solid var(--pf-v6-global--link--Color)'
                    : '1px solid var(--pf-v6-global--BorderColor--100)',
                  borderRadius: 4,
                  padding: 10,
                  cursor: 'pointer',
                  fontSize: '0.8rem',
                  background: isSelected ? 'var(--pf-v6-global--BackgroundColor--200)' : undefined,
                }}
              >
                <div style={{ fontWeight: 500, marginBottom: 4, lineHeight: 1.3 }}>{clip.clip_title}</div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  {score !== undefined && (
                    <Label color={scoreColor(score)} isCompact>{score}</Label>
                  )}
                  <span style={{ color: 'var(--pf-v6-global--Color--200)' }}>{clip.duration ?? `${clip.timestamp_start}–${clip.timestamp_end}`}</span>
                </div>
                {(clip.thematic_tags?.main_topics ?? []).slice(0, 2).map((t, j) => (
                  <div key={j} style={{ color: 'var(--pf-v6-global--Color--200)', marginTop: 2 }}>· {t}</div>
                ))}
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

function NoOutput() {
  return (
    <EmptyState variant="xs">
      <EmptyStateBody>No output to display.</EmptyStateBody>
    </EmptyState>
  )
}

// ── Main dispatcher ───────────────────────────────────────────────────────

export interface StepOutputRendererProps {
  stepId: string
  output: unknown
  isAdvanced: boolean
  onTimestampClick?: (seconds: number) => void
  metadataSchema?: MetadataSchema
  videoSource?: VideoSource
}

export function StepOutputRenderer({ stepId, output, isAdvanced, onTimestampClick, metadataSchema, videoSource }: StepOutputRendererProps) {
  if (!output) {
    return (
      <EmptyState variant="xs">
        <EmptyStateBody>Run this step to see output.</EmptyStateBody>
      </EmptyState>
    )
  }

  if (isAdvanced) {
    return (
      <CodeBlock>
        <CodeBlockCode>{JSON.stringify(output, null, 2)}</CodeBlockCode>
      </CodeBlock>
    )
  }

  switch (stepId) {
    case 'metadata':
      return <MetadataForm output={output} schema={metadataSchema} />
    case 'labeling':
      return <LabelingOutput output={output} />
    case 'toc':
      return <TocOutput output={output} onTimestampClick={onTimestampClick} videoSource={videoSource} />
    case 'chapterization':
      return <ChapterizationOutput output={output} onTimestampClick={onTimestampClick} videoSource={videoSource} />
    case 'summarization':
      return <SummarizationOutput output={output} onTimestampClick={onTimestampClick} videoSource={videoSource} />
    case 'questions':
      return <QuestionsOutput output={output} onTimestampClick={onTimestampClick} videoSource={videoSource} />
    case 'tuning':
      return <TuningOutput output={output} onTimestampClick={onTimestampClick} videoSource={videoSource} />
    case 'engagement':
      return <EngagementOutput output={output} />
    case 'clips':
      return <ClipsOutput output={output} onTimestampClick={onTimestampClick} videoSource={videoSource} />
    default:
      return (
        <CodeBlock>
          <CodeBlockCode>{JSON.stringify(output, null, 2)}</CodeBlockCode>
        </CodeBlock>
      )
  }
}

// Re-export for use in StepCard loading state
export function StepOutputLoading() {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 0' }}>
      <Spinner size="sm" />
      <span style={{ fontSize: '0.875rem', color: 'var(--pf-v6-global--Color--200)' }}>Running…</span>
    </div>
  )
}

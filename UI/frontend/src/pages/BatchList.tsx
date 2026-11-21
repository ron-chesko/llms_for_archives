import { useEffect, useState } from 'react'
import {
  Alert,
  Button,
  Label,
  Page,
  PageSection,
  Spinner,
  Stack,
  StackItem,
  Title,
} from '@patternfly/react-core'
import { Link, useNavigate } from 'react-router-dom'
import { AppNav } from '../components/AppNav'

interface BatchJob {
  id: string
  status: string
  total: number
  completed: number
  created_at: string
}

const STATUS_COLOR: Record<string, 'green' | 'blue' | 'red' | 'grey'> = {
  done: 'green', running: 'blue', error: 'red', cancelled: 'grey',
}

export default function BatchList() {
  const navigate = useNavigate()
  const [jobs, setJobs] = useState<BatchJob[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/api/batch/jobs')
      .then(r => r.json())
      .then(data => setJobs(Array.isArray(data) ? data : []))
      .catch(() => setError('Failed to load jobs'))
      .finally(() => setLoading(false))
  }, [])

  return (
    <Page masthead={<AppNav />}>
      <PageSection isFilled>
        <Stack hasGutter>
          <StackItem>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <Title headingLevel="h1" size="xl">Batch Jobs</Title>
              <Button variant="primary" onClick={() => navigate('/run')}>New batch</Button>
            </div>
          </StackItem>

          {loading && <StackItem><Spinner /></StackItem>}
          {error && <StackItem><Alert variant="danger" title={error} isInline /></StackItem>}

          {!loading && jobs.length === 0 && (
            <StackItem>
              <div style={{ color: 'var(--pf-v6-global--Color--200)' }}>
                No batch jobs yet. <Link to="/run">Start one</Link>.
              </div>
            </StackItem>
          )}

          {jobs.map(job => (
            <StackItem key={job.id}>
              <div
                style={{
                  padding: '12px 16px',
                  border: '1px solid var(--pf-v6-global--BorderColor--100)',
                  borderRadius: 4,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 12,
                  cursor: 'pointer',
                }}
                onClick={() => navigate(`/batch/${job.id}`)}
                role="button"
                tabIndex={0}
                onKeyDown={e => e.key === 'Enter' && navigate(`/batch/${job.id}`)}
              >
                <Label color={STATUS_COLOR[job.status] ?? 'grey'}>{job.status}</Label>
                <div style={{ flex: 1 }}>
                  <div style={{ fontSize: '0.875rem', fontWeight: 600 }}>
                    {job.completed}/{job.total} interviews
                  </div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--pf-v6-global--Color--200)' }}>
                    {new Date(job.created_at).toLocaleString()} · {job.id.slice(0, 8)}
                  </div>
                </div>
              </div>
            </StackItem>
          ))}
        </Stack>
      </PageSection>
    </Page>
  )
}

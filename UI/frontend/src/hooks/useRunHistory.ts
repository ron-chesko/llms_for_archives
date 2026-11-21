import { useQuery } from '@tanstack/react-query'

export interface RunSummary {
  id: number
  job_id: string | null
  preset_id: number | null
  preset_version: number | null
  interview_name: string
  created_at: string
}

async function fetchRuns(interviewName: string | null): Promise<RunSummary[]> {
  if (!interviewName) return []
  const r = await fetch(`/api/runs?interview_name=${encodeURIComponent(interviewName)}`)
  if (!r.ok) return []
  return r.json()
}

export function useRunHistory(interviewName: string | null) {
  return useQuery({
    queryKey: ['runs', interviewName],
    queryFn: () => fetchRuns(interviewName),
    enabled: !!interviewName,
    staleTime: 5000,
  })
}

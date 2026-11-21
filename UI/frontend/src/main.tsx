import '@patternfly/react-core/dist/styles/base.css'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import TuneWorkspace from './pages/TuneWorkspace'
import RunDashboard from './pages/RunDashboard'
import BatchDashboard from './pages/BatchDashboard'
import BatchList from './pages/BatchList'
import BatchInterview from './pages/BatchInterview'
import CollectionsPage from './pages/CollectionsPage'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 0 } },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<TuneWorkspace />} />
          <Route path="/run" element={<RunDashboard />} />
          <Route path="/batch/:jobId" element={<BatchDashboard />} />
          <Route path="/batch/:jobId/interview/:name" element={<BatchInterview />} />
          <Route path="/batches" element={<BatchList />} />
          <Route path="/collections" element={<CollectionsPage />} />
          <Route path="/collections/:slug" element={<CollectionsPage />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { App } from './app'
import './styles.css'
import './dashboard.css'

const client = new QueryClient()
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={client}>
  <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}><App /></BrowserRouter>
</QueryClientProvider>)

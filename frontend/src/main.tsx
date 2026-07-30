// Polyfills must be imported first
import './polyfills'

import React from 'react'
import ReactDOM from 'react-dom/client'
import axios from 'axios'
// Import CopilotKit's CSS BEFORE our index.css so our overrides
// (e.g. hiding the floating "Powered by CopilotKit" footer) win.
import '@copilotkit/react-ui/styles.css'
import App from './App'
import './index.css'
import { attachAuthRedirect } from './lib/authRedirect'
import { ErrorBoundary } from './components/ErrorBoundary'

// Send the JWT cookie on every request, including the few axios calls that
// don't go through one of the `api` axios instances (e.g. dataRoomApi.ts).
axios.defaults.withCredentials = true
// Same 401 -> /login redirect as the dedicated api/investorApi clients,
// covering dataRoomApi.ts's calls through the bare axios instance.
attachAuthRedirect(axios)

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>,
)

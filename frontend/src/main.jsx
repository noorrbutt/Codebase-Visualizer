import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/instrument-serif/latin-400.css'
import '@fontsource/instrument-serif/latin-400-italic.css'
import '@fontsource/dm-sans/latin-400.css'
import '@fontsource/dm-sans/latin-500.css'
import '@fontsource/dm-mono/latin-400.css'
import '@fontsource/dm-mono/latin-500.css'
import App from './App.jsx'
import { API_CONFIG_ERROR } from './utils/api.js'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {API_CONFIG_ERROR ? <p role="alert" style={{ padding: 24 }}>{API_CONFIG_ERROR}</p> : <App />}
  </StrictMode>,
)

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Fonts are served from our own server, not Google Fonts, so a page view doesn't send visitors' IP
// addresses to a third party (see legaltodo.md).
import '@fontsource/hanken-grotesk/400.css'
import '@fontsource/hanken-grotesk/500.css'
import '@fontsource/hanken-grotesk/600.css'
import '@fontsource/hanken-grotesk/700.css'
// The icons the client uses only (scripts/subset_icons.py: 87 KB, not 4 MB).
import './assets/icons/icons.css'
import './index.css'
import App from './App.tsx'
import { prepareScoreMatrixLink } from './scoreMatrixRoute'
import { applyTheme } from './theme'

// A shared scorecard link opens over its employer's page.
prepareScoreMatrixLink()
// The browser bar's colour for the theme index.html chose.
applyTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

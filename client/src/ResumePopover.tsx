import { useEffect, useMemo, useRef, useState, type ChangeEvent, type DragEvent } from 'react'
import { useControllableOpen } from './useControllableOpen'
import Icon from './Icon'
import './TopbarPopovers.css'
import { resumeLanguageNotice } from './resumeLanguage'

// VITE_RESUME_LANGUAGE_NOTE=false: no note for a résumé that isn't in English.
const LANGUAGE_NOTE = String(import.meta.env.VITE_RESUME_LANGUAGE_NOTE ?? 'true').toLowerCase() !== 'false'

const RESUME_META_KEY = 'jobFinder_resumeMeta_v1'
const ACCEPTED_EXTENSIONS = ['.pdf', '.docx', '.txt', '.rtf']

interface ResumeMeta {
  name: string
  size: number
  uploadedAt: number
}

interface ResumePopoverProps {
  uploadedResumeName: string
  resumeText: string
  isResumeLoading: boolean
  /** Current search text; terms that appear in it are highlighted. */
  query: string
  /** May return a note for the chooser (ResumeReader.resumeReadNotice: a file it read almost nothing from). */
  onResumeUpload: (file: File) => void | string | Promise<void | string>
  onRecalculate: () => void
  /** Removes the résumé from the search and from this browser. */
  onResumeClear?: () => void
  /** The on/off switch for résumé matching (see ResumeChooser). */
  matchingEnabled?: boolean
  onMatchingChange?: (enabled: boolean) => void
  /** Lets a parent open this popover (e.g. from an "Upload Resume" prompt elsewhere on the page). */
  isOpen?: boolean
  onOpenChange?: (open: boolean) => void
  /** false greys the trigger out and disables it (e.g. outside Jobs, where resume matching doesn't apply). */
  isEnabled?: boolean
}

function loadResumeMeta(): ResumeMeta | null {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(RESUME_META_KEY) ?? 'null') as Partial<ResumeMeta> | null
    if (parsed && typeof parsed.name === 'string' && Number.isFinite(parsed.size) && Number.isFinite(parsed.uploadedAt)) {
      return parsed as ResumeMeta
    }
  } catch {
    // Ignore unreadable stored metadata.
  }
  return null
}

function clearResumeMeta(): void {
  try {
    window.localStorage.removeItem(RESUME_META_KEY)
  } catch {
    // Storage can be unavailable (private mode).
  }
}

function saveResumeMeta(meta: ResumeMeta): void {
  try {
    window.localStorage.setItem(RESUME_META_KEY, JSON.stringify(meta))
  } catch {
    // Storage can be unavailable (private mode); the metadata line simply falls back.
  }
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatUploadDate(timestamp: number): string {
  const date = new Date(timestamp)
  const includeYear = date.getFullYear() !== new Date().getFullYear()
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', ...(includeYear ? { year: 'numeric' } : {}) })
}

function getExtension(fileName: string): string {
  const dot = fileName.lastIndexOf('.')
  return dot >= 0 ? fileName.slice(dot + 1).toUpperCase() : 'FILE'
}

interface ResumeChooserProps {
  uploadedResumeName: string
  resumeText: string
  isResumeLoading: boolean
  /** Current search text; terms that appear in it are highlighted. */
  query: string
  /** May return a note for the chooser (ResumeReader.resumeReadNotice: a file it read almost nothing from). */
  onResumeUpload: (file: File) => void | string | Promise<void | string>
  onRecalculate: () => void
  /** Removes the résumé from the search and from this browser (a visitor's ask, 2026-10-10). */
  onResumeClear?: () => void
  /** The on/off switch for résumé matching (the owner, 2026-12-13): off keeps the résumé saved but searches ignore it. Shown once a résumé is uploaded. */
  matchingEnabled?: boolean
  onMatchingChange?: (enabled: boolean) => void
  /** Called when the chooser is done (Recalculate closes the popover or the sidebar section). */
  onDone?: () => void
  /** 'sidebar': the compact flyout of the sidebar's Résumé section, in the other sidebar sections' style. */
  variant?: 'popover' | 'sidebar'
}

/**
 * The résumé: the file in use (name, size, date, a preview of its text), a drop zone or file picker for a new one, and
 * Recalculate (2026-12-10, the owner: "The resume popup is too cluttered"). The top bar's "Match Resume" popover and the sidebar's Résumé section (a visitor's ask,
 * 2026-10-08: "add a resume dropdown that copies the behavior of the upper right resume dropdown") both show it.
 */
export function ResumeChooser({
  uploadedResumeName,
  resumeText,
  isResumeLoading,
  onResumeUpload,
  onResumeClear,
  matchingEnabled = true,
  onMatchingChange,
  variant = 'popover',
}: ResumeChooserProps) {
  const [isPreviewOpen, setIsPreviewOpen] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [meta, setMeta] = useState<ResumeMeta | null>(() => loadResumeMeta())
  const [fileError, setFileError] = useState('')
  const [readNotice, setReadNotice] = useState('')
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const hasResume = uploadedResumeName.trim().length > 0 && resumeText.trim().length > 0
  // A résumé that isn't in English (resumeLanguage.ts, 2026-10-18): its matches may be weaker than their (relative) scores.
  const languageNotice = useMemo(() => (LANGUAGE_NOTE && hasResume ? resumeLanguageNotice(resumeText) : ''), [hasResume, resumeText])
  const wordCount = useMemo(() => (hasResume ? resumeText.trim().split(/\s+/).length : 0), [hasResume, resumeText])
  const activeMeta = meta && meta.name === uploadedResumeName ? meta : null
  const sidebar = variant === 'sidebar'

  const acceptFile = (file: File | undefined) => {
    if (!file) {
      return
    }
    const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
    if (!ACCEPTED_EXTENSIONS.includes(extension)) {
      setFileError(`Unsupported file type. Use ${ACCEPTED_EXTENSIONS.join(', ')}.`)
      return
    }
    setFileError('')
    setReadNotice('')
    const nextMeta = { name: file.name, size: file.size, uploadedAt: Date.now() }
    saveResumeMeta(nextMeta)
    setMeta(nextMeta)
    setIsPreviewOpen(false)
    void Promise.resolve(onResumeUpload(file)).then((notice) => setReadNotice(typeof notice === 'string' ? notice : ''))
  }

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    acceptFile(event.target.files?.[0])
    event.target.value = ''
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setIsDragging(false)
    acceptFile(event.dataTransfer.files?.[0])
  }

  const detailParts = [
    getExtension(uploadedResumeName),
    activeMeta ? formatFileSize(activeMeta.size) : `${wordCount.toLocaleString()} words`,
    activeMeta
      ? `Uploaded ${formatUploadDate(activeMeta.uploadedAt)}`
      : 'Saved in this browser',
  ]

  return (
    <>
      <input
        ref={fileInputRef}
        type="file"
        accept={ACCEPTED_EXTENSIONS.join(',')}
        className="tp-file-input"
        onChange={handleInputChange}
        tabIndex={-1}
      />
      {sidebar ? null : (
        <div className="tp-resume__head">
          <h3><Icon name="description" />Resume</h3>
        </div>
      )}

      {hasResume && (
        <div className={sidebar ? 'sf-resume__card' : 'tp-resume__card'}>
          <div className="tp-resume__file">
            <span className="tp-resume__file-icon"><Icon name="description" /></span>
            <div className="tp-resume__file-text">
              <strong title={uploadedResumeName}>{uploadedResumeName}</strong>
              <span>{detailParts.join(' • ')}</span>
            </div>
            <button
              type="button"
              className="tp-resume__preview-btn"
              onClick={() => setIsPreviewOpen((open) => !open)}
              aria-expanded={isPreviewOpen}
            >
              {isPreviewOpen ? 'Hide' : 'Preview'}
            </button>
            {onResumeClear && (
              <button
                type="button"
                className="tp-resume__remove-btn"
                onClick={() => {
                  clearResumeMeta()
                  setMeta(null)
                  setIsPreviewOpen(false)
                  onResumeClear()
                }}
                disabled={isResumeLoading}
                title="Remove this resume from your searches and from this browser"
                aria-label={`Remove ${uploadedResumeName}`}
              >
                <Icon name="delete" />
              </button>
            )}
          </div>

          {onMatchingChange && (
            <label className={`tp-resume__match${matchingEnabled ? '' : ' tp-resume__match--off'}`}>
              <span className="tp-resume__match-text">
                <strong>Match opportunities to this resume</strong>
                <span>{matchingEnabled ? 'On: searches use your resume.' : 'Off: your resume stays saved, but searches ignore it.'}</span>
              </span>
              <input
                type="checkbox"
                role="switch"
                className="tp-switch"
                checked={matchingEnabled}
                onChange={(event) => onMatchingChange(event.target.checked)}
                disabled={isResumeLoading}
                aria-label="Match opportunities to this resume"
              />
            </label>
          )}

          {isPreviewOpen && (
            <textarea className="tp-resume__preview" readOnly spellCheck={false} value={resumeText} aria-label="Extracted resume text" />
          )}

        </div>
      )}

      <div
        className={`tp-drop${sidebar ? ' sf-resume__drop' : ''}${isDragging ? ' tp-drop--active' : ''}`}
        onDragOver={(event) => { event.preventDefault(); setIsDragging(true) }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        role="button"
        tabIndex={0}
        onClick={() => fileInputRef.current?.click()}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            fileInputRef.current?.click()
          }
        }}
      >
        {(isResumeLoading || !hasResume) && <Icon name={isResumeLoading ? 'progress_activity' : 'cloud_upload'} className={isResumeLoading ? 'tp-spin' : undefined} />}
        {isResumeLoading ? (
          <strong>Reading your resume…</strong>
        ) : (
          <strong>
            {hasResume ? 'Replace file' : <>Drop your resume here, <span>or browse</span></>}
          </strong>
        )}
        {!hasResume && <span>PDF, DOCX, TXT or RTF</span>}
        {fileError && <span className="tp-drop__error">{fileError}</span>}
        {!fileError && readNotice && <span className="tp-drop__notice" role="status">{readNotice}</span>}
        {!fileError && !readNotice && languageNotice && <span className="tp-drop__notice" role="status">{languageNotice}</span>}
      </div>

      <p className={sidebar ? 'sf-seniority__note' : 'tp-note'}>Saved in this browser and sent with each search.</p>
    </>
  )
}

export default function ResumePopover({
  uploadedResumeName,
  resumeText,
  isResumeLoading,
  query,
  onResumeUpload,
  onRecalculate,
  onResumeClear,
  matchingEnabled = true,
  onMatchingChange,
  isOpen: isOpenProp,
  onOpenChange,
  isEnabled = true,
}: ResumePopoverProps) {
  const [isOpen, setIsOpen] = useControllableOpen(isOpenProp, onOpenChange)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const hasResume = uploadedResumeName.trim().length > 0 && resumeText.trim().length > 0

  useEffect(() => {
    if (!isOpen) {
      return
    }
    const onPointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
      }
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [isOpen, setIsOpen])

  return (
    <div className="tp tp--resume" ref={containerRef}>
      <button
        type="button"
        className={`tp-trigger tp-trigger--resume${isOpen ? ' tp-trigger--open' : ''}`}
        onClick={() => isEnabled && setIsOpen(!isOpen)}
        disabled={!isEnabled}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        title={isEnabled ? undefined : 'Resume matching only applies to Jobs'}
      >
        <Icon name="description" className="tp-trigger__icon" />
        <span>Match Resume</span>
        <span className={`tp-status${hasResume && matchingEnabled ? ' tp-status--active' : ''}`}>{hasResume ? (matchingEnabled ? 'Active' : 'Paused') : 'Off'}</span>
        <Icon name="expand_more" className="tp-trigger__chevron" />
      </button>

      {isOpen && (
        <div className="tp-popover tp-popover--resume" role="dialog" aria-label="Resume">
          <ResumeChooser
            uploadedResumeName={uploadedResumeName}
            resumeText={resumeText}
            isResumeLoading={isResumeLoading}
            query={query}
            onResumeUpload={onResumeUpload}
            onRecalculate={onRecalculate}
            onResumeClear={onResumeClear}
            matchingEnabled={matchingEnabled}
            onMatchingChange={onMatchingChange}
            onDone={() => setIsOpen(false)}
          />
        </div>
      )}
    </div>
  )
}

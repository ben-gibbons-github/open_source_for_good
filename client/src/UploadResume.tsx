import { useState } from 'react'
import Icon from './Icon'

interface UploadResumeProps {
  uploadedResumeName: string
  resumeText: string
  onResumeUpload: (file: File) => void
  isEnabled: boolean
  highlight?: boolean
}

function buildResumePreview(resumeText: string): string {
  const trimmed = String(resumeText ?? '').trim()
  return trimmed.length > 0 ? trimmed : 'No resume uploaded.'
}

export default function UploadResume({
  uploadedResumeName,
  resumeText,
  onResumeUpload,
  isEnabled,
  highlight = false,
}: UploadResumeProps) {
  const [isHovered, setIsHovered] = useState(false)
  const previewText = buildResumePreview(resumeText)

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const selectedFile = event.target.files?.[0]
    if (!selectedFile) {
      return
    }

    void onResumeUpload(selectedFile)
  }

  return (
    <div
      className={['resume-upload', 'app-resume-upload', !isEnabled ? 'resume-upload--disabled' : '', highlight ? 'resume-upload--highlight' : ''].filter(Boolean).join(' ')}
      onMouseEnter={() => {
        if (isEnabled) {
          setIsHovered(true)
        }
      }}
      onMouseLeave={() => setIsHovered(false)}
    >
      <input
        id="compact-resume-input"
        type="file"
        accept=".txt,.pdf,.docx,.rtf"
        className="resume-upload__input"
        onChange={handleFileChange}
        disabled={!isEnabled}
      />
      <label
        htmlFor="compact-resume-input"
        className="resume-upload__button"
        title={uploadedResumeName || 'Upload a resume to match jobs against it'}
      >
        <Icon name="description" />
        <span>{uploadedResumeName ? 'Match Resume' : 'Upload Resume'}</span>
        {uploadedResumeName && <span className="resume-upload__active">Active</span>}
      </label>

      <div
        className={`app-resume-upload__popover app-insights-hover-panel app-insights-hover-panel--resume ${isHovered ? 'app-insights-hover-panel--open' : ''}`.trim()}
        aria-hidden={!isHovered}
      >
        <div className="app-resume-upload__title">Resume Preview</div>
        <textarea
          readOnly
          spellCheck={false}
          value={previewText}
          className="app-resume-upload__textarea"
        />
      </div>
    </div>
  )
}

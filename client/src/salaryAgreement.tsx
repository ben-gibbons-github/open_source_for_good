// The estimates warning's dialog (the store and the rules are in salaryAgreementStore.ts), mounted once in App.
import React from 'react'
import GenericPopover from './GenericPopover'
import { agree, decline, useSalaryAgreementOpen } from './salaryAgreementStore'

export function SalaryAgreementHost(): React.ReactElement | null {
  const isOpen = useSalaryAgreementOpen()
  if (!isOpen) return null
  return (
    <GenericPopover isOpen onClose={decline} title="Some salaries are estimates" className="salary-agreement">
      <div className="salary-agreement__body">
        <p>
          Many jobs don&apos;t post their pay. For those, we estimate it from public wage data for the job&apos;s title and
          place, and the salary score and salary range filter use that estimate. An estimate can be well off from what the
          employer actually pays.
        </p>
        <p>Jobs scored from an estimate are marked as estimated.</p>
        <div className="salary-agreement__actions">
          <button type="button" className="salary-agreement__decline" onClick={decline}>Cancel</button>
          <button type="button" className="salary-agreement__agree" onClick={agree}>I understand, continue</button>
        </div>
      </div>
    </GenericPopover>
  )
}

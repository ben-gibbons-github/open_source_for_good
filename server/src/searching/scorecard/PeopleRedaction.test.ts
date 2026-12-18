import { describe, expect, it } from 'vitest'
import { redactPeople } from './PeopleRedaction.js'

// Cases from published summaries (python/experiments/2026-10-06_people_in_summaries.ipynb).
describe('summaries name no one and tell nothing personal (the owner, 2026-10-06)', () => {
  it('turns a name beside its role into the role', () => {
    expect(redactPeople('The company is led by CEO Ali Ansari, who founded it in 2021.', 'micro1').text)
      .toBe('The company is led by its CEO, who founded it in 2021.')
    expect(redactPeople('CEO John F. Fish said the firm would grow.', 'Suffolk').text).toBe('Its CEO said the firm would grow.')
    expect(redactPeople("Remitly's CEO Matt Oppenheimer announced layoffs.", 'Remitly').text).toBe("Remitly's CEO announced layoffs.")
    expect(redactPeople('Leadership remains steady under co-founder and CEO Matt Oppenheimer [18].', 'Remitly').text)
      .toBe('Leadership remains steady under its co-founder and CEO [18].')
    expect(redactPeople('Furthermore, the identified founder, Arikka Greene, moved to another firm.', '3 Little Birds Interactive').text)
      .toBe('Furthermore, the identified founder moved to another firm.')
    expect(redactPeople('The executive team remains led by Chief Executive Officer Donna Lynne, appointed in 2022.', 'Denver Health').text)
      .toBe('The executive team remains led by its chief executive officer, appointed in 2022.')
    expect(redactPeople('Gabriel Weinberg, the founder and chief executive officer, holds majority ownership.', 'DuckDuckGo').text)
      .not.toMatch(/Weinberg/)
  })

  it('drops the founder from "founded by" and follows later mentions', () => {
    const out = redactPeople('SpaceX was founded by Elon Musk in 2002. Musk\'s management style draws criticism.', 'SpaceX')
    expect(out.text).toBe('SpaceX was founded in 2002. The founder’s management style draws criticism.')
    expect(out.names).toEqual(['Elon Musk'])
  })

  it('leaves job titles, programmes, organisations and the employer itself alone', () => {
    for (const [text, employer] of [
      ['Benefits include mentorship programs (e.g., Executive Mentoring Program).', 'AbbVie'],
      ['The hiring manager, Software Engineer interviews were described as fair.', 'Acme'],
      ['It was acquired by Goldman Sachs Asset Management in 2021.', 'Acme'],
      ['Kurt Geiger is owned by Steve Madden.', 'Kurt Geiger'],
      ['The Ed Morse Automotive Group was founded in 1946.', 'Ed Morse Automotive Group'],
    ]) expect(redactPeople(text, employer).text).toBe(text)
  })

  it('drops a sentence telling something personal about someone', () => {
    const out = redactPeople('Reviews mention long hours. It also alleges that its CEO had affairs behind his husband\'s back. Pay is average.', 'Acme')
    expect(out.text).toBe('Reviews mention long hours. Pay is average.')
    expect(redactPeople('A sales representative was fired after asking to work remotely during his wife\'s cancer treatment.', 'Awardco').dropped).toHaveLength(1)
    expect(redactPeople('In July 2026 a 64-year-old director sued, alleging age discrimination.', 'WTW').dropped).toHaveLength(1)
  })

  it("keeps a cause's or a product's health words, a worker's death and a scandal", () => {
    for (const text of [
      'The role supports Redkite, a national children\'s cancer charity, hiring a General Manager.',
      'The company develops cancer medicines; its founders wanted to help cancer patients.',
      'A worker died at its plant in 2024 after a fall; OSHA fined the company.',
      "The 'Health Services Union expenses affair' revealed fraud by former national officials.",
    ]) expect(redactPeople(text, 'Acme').text).toBe(text)
  })

  it('drops only the personal sentence, also after a closing quote', () => {
    const out = redactPeople("Reviews cite 'low morale.' Accusations include the CEO and COO, who are married, being poor communicators. Some older reviews are positive.", 'Athenix')
    expect(out.text).toBe("Reviews cite 'low morale.' Some older reviews are positive.")
  })

  it("never takes a funding round's lead for the employer's leader", () => {
    const text = 'It raised a $60M Series A round led by Peter Thiel\'s Founders Fund and later a round led by Andreessen Horowitz.'
    expect(redactPeople(text, 'Acme').text).toBe(text)
  })

  it('splits sentences after their citations', () => {
    const out = redactPeople('It makes cancer medicines. [1, 2] Its CEO cited his daughter\'s diagnosis as his reason. [3] It employs 400.', 'Medeloop')
    expect(out.text).toBe('It makes cancer medicines. [1, 2] It employs 400.')
  })
})

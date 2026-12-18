/**
 * N2 (guardrails batch 3, the owner 2026-10-25: "for every medal that asks a numeric question, a number field exists ... present and
 * marked with a null"): the medals whose level is set by a number. Each answer's impact holds `<question>_number` for them: the figure
 * their fact states (Reach: the helped count first), or null when unfilled. python/medal_numbers.py writes them; `hand_score.py add`
 * writes them for new answers; ScoredWith shows them beside the medal (dev builds). Kept in its own file so the medal views don't load
 * the guardrails.
 */
export const NUMERIC_MEDAL_KEYS = ['reach', 'philanthropy', 'climate_solutions', 'nature_protected'] as const
export type NumericMedalKey = (typeof NUMERIC_MEDAL_KEYS)[number]

/** The name of a numeric medal's field in impact. */
export const numberField = (question: NumericMedalKey): string => `${question}_number`

"""Half-step medals for figure-set questions (the owner, 2026-10-20): Climate & Environmental Harm Prevented
(`climate_solutions`) and Nature & Animals Protected (`nature_protected`). The one place that turns a counted yearly
figure into a level, for every ladder (climate, pollution, animals); Reach can use it next (add its ladder to LADDERS and
its key to STEPPED).

The owner's rulings of 2026-10-20 (through the coordinator):
1. "self-reported figures climb the same ladder as verified ones, one level below. Outside, audited or third-party-assured
   figures get the full level" (they believe companies' own reports and doubt much can be audited, but want extra credit
   for verified figures: verification is always worth exactly one level).
2. "add more medals for even more emissions ... I want more scoring tiers!": Bronze at a tenth of Silver's line, and
   Diamond (verified only, the top) at ten times Titanium's.
3. "maybe double the number of medals? have a silver 1 and silver 2": every level split into two half-steps, the second
   at about 3x the line (half a power of ten). Only figure-set medals are split; judgement medals stay whole.
4. "scale environmental impact by company size; bigger companies need bigger impacts to achieve the same goals", option B:
   the BETTER of the absolute level and the per-staff level (the same ladder, each line divided by a reference staff count
   R: the median evidenced staff of the ladder's usual holders), so no level falls. The per-staff path needs an evidenced
   staff count and an absolute figure at Bronze 1's line or more, and never gives Diamond.
5. "the main goal is to raise the impact of small companies who are doing large climate impacts relative to their size.
   This should apply to all forms of pollution, climate impact, and animal harm reduction."

Levels, lowest first (a plain metal name is its step 1, so answers written before the split read as they did):
    bronze, bronze_2, silver, silver_2, gold, gold_2, platinum, platinum_2, titanium, titanium_2, diamond

    level_for('climate_solutions', 'co2e', 1_500_000)                 # its own report -> ('gold', 'absolute')
    level_for('climate_solutions', 'co2e', 1_500_000, verified=True)  # -> ('platinum', 'absolute')
    level_for('climate_solutions', 'co2e', 40_000, staff=12)          # 3,333 t for each of 12 staff -> ('gold', 'per_staff')
"""
from __future__ import annotations

STEPS = ('bronze', 'bronze_2', 'silver', 'silver_2', 'gold', 'gold_2', 'platinum', 'platinum_2', 'titanium', 'titanium_2', 'diamond')
METALS = ('bronze', 'silver', 'gold', 'platinum', 'titanium', 'diamond')
SILVER_1 = STEPS.index('silver')
TITANIUM_2 = STEPS.index('titanium_2')   # the top of a self-reported figure and of the per-staff path; Diamond is verified only
PLATINUM_1 = STEPS.index('platinum')     # a self-reported figure needs its method published to reach this


def metal(level: str) -> str:
    """'silver_2' -> 'silver'; any other level as it is."""
    return level[:-2] if level in STEPS and level.endswith('_2') else level


def step(level: str) -> int | None:
    """A stepped level's half-step (1 or 2); None for Diamond and for levels that aren't stepped."""
    if level not in STEPS or level == 'diamond':
        return None
    return 2 if level.endswith('_2') else 1


def medal_index(level: str) -> int:
    """The tray's medal (server CompanyScorecard.ts MEDALS): Bronze 1 ... Titanium 5, Diamond 6; a step keeps its metal's."""
    return METALS.index(metal(level)) + 1


def rank(level: str) -> int:
    """A level's place among STEPS (-1 for anything else)."""
    return STEPS.index(level) if level in STEPS else -1


def shown_name(level: str) -> str:
    """'Silver 2', 'Silver 1', 'Diamond'."""
    s = step(level)
    return metal(level).title() + (f' {s}' if s else '')


def _ladder(bronze, silver, gold, platinum, titanium):
    """One line per level of STEPS: each metal's line, its step 2 at 3x, Diamond at 10x Titanium's; a twelfth line (3x
    Diamond's) lets a self-reported figure reach Titanium 2."""
    out = []
    for line in (bronze, silver, gold, platinum, titanium):
        out += [line, 3 * line]
    return out + [10 * titanium, 30 * titanium]


# Each column: (unit, lines). The metals' lines are the tables' before 9.90.0 (scoringGuide 10.54 and item 33), unchanged
# where they were set; a line no level had set (Titanium miles, Titanium waste removed) continues its column by 10x.
LADDERS = {
    'climate_solutions': {
        'co2e': ('t CO2e avoided or removed', _ladder(1_000, 10_000, 100_000, 1_000_000, 10_000_000)),
        'co2_stored': ('t CO2 removed and stored', _ladder(10, 100, 1_000, 100_000, 10_000_000)),
        'mw': ('MW of carbon-free power or storage built or run', _ladder(1, 10, 100, 1_000, 10_000)),
        'units': ('homes, buildings, vehicles, chargers or heat pumps', _ladder(100, 1_000, 10_000, 100_000, 1_000_000)),
        'waste': ('t of waste diverted or prevented', _ladder(1_000, 10_000, 100_000, 1_000_000, 10_000_000)),
        'plastic': ('t of plastic avoided', _ladder(500, 5_000, 50_000, 500_000, 5_000_000)),
        'pollutants': ('t of air pollutants or hazardous substances prevented', _ladder(10, 100, 1_000, 10_000, 100_000)),
        'water': ('m3 of water saved or reused', _ladder(1_000_000, 10_000_000, 100_000_000, 1_000_000_000, 10_000_000_000)),
        'land': ('acres kept from conversion', _ladder(100, 1_000, 100_000, 1_000_000, 10_000_000)),
    },
    'nature_protected': {
        'acres': ('acres protected or restored', _ladder(100, 1_000, 100_000, 1_000_000, 10_000_000)),
        'miles': ('miles of river or coast protected or restored', _ladder(1, 10, 100, 1_000, 10_000)),
        'animals': ('animals rescued, treated or rehomed', _ladder(100, 1_000, 10_000, 100_000, 1_000_000)),
        'waste_removed': ('t of waste or pollution removed from nature', _ladder(10, 100, 10_000, 100_000, 1_000_000)),
        # 9.90.0 (the owner: "harm prevented by what it SELLS earns nothing today"): animals spared a year by its own
        # products or services (plant-based or cultivated protein, humane alternatives to lethal methods), by a stated
        # method. Lines as `animals`' (the stored evidence held too few such figures to set its own: the notebook).
        'animals_spared': ('animals spared by its products', _ladder(100, 1_000, 10_000, 100_000, 1_000_000)),
    },
}
STEPPED = set(LADDERS)

# R: the reference staff count each ladder's per-staff lines divide by, the median evidenced staff count (own_data.
# evidenced_staff) of its usual holders in the graded pool (python/experiments/2026-10-20_climate_check.ipynb):
# climate_or_clean_energy employers for climate_solutions (98 of 115 with a count, 2026-10-20), conservation_or_animal_welfare
# ones for nature_protected (88 of 117).
REFERENCE_STAFF = {'climate_solutions': 875, 'nature_protected': 458}


def _index(figure: float, lines) -> int:
    return max((i for i, line in enumerate(lines) if figure >= line), default=-1)


def _place(i: int, verified: bool, method_published: bool, top: int) -> int:
    """A raw index (the highest verified line reached) as the level it gives: verified, the full level up to `top`;
    self-reported, one full level (two half-steps) below, never under Silver 1 once Silver 1's line is reached, at most
    Titanium 2, and under Platinum without its method published."""
    if verified:
        return min(i, top)
    i = max(i - 2, SILVER_1) if i >= SILVER_1 else i
    i = min(i, TITANIUM_2, top)
    return i if method_published else min(i, PLATINUM_1 - 1)


# Climate or the environment as an employer's main line of work (the owner, 2026-10-20: Platinum and above are for such
# employers; others top out at Gold 2): its type, or its purpose answer.
MAIN_WORK_TYPES = {'climate_or_clean_energy', 'conservation_or_animal_welfare'}
MAIN_WORK_PURPOSES = {'carbon_free_power_or_removal', 'electrification_efficiency_or_recycling', 'clean_or_health_products',
                      'public_works_or_environment', 'land_wildlife_or_rescue'}


def main_work(employer_type: str | None, purposes=()) -> bool:
    """Whether climate or the environment is the employer's main line of work, by its type or a purpose answer."""
    return employer_type in MAIN_WORK_TYPES or any(p in MAIN_WORK_PURPOSES for p in purposes)


def level_for(question: str, column: str, figure: float, verified: bool = False, staff: int | None = None,
              disputed: bool = False, method_published: bool = True, is_main_work: bool = True) -> tuple[str | None, str | None]:
    """(level, path) for a year's figure on a question's column; (None, None) below Bronze 1's line. path is 'absolute' or
    'per_staff' (the better of the two; absolute on a tie). The per-staff path needs `staff` (an evidenced count) and the
    figure at Bronze 1's absolute line or more, and stops at Titanium 2. `disputed`: a credible outside source disputes the
    figure, one full level lower (one that disproves it: no figure at all). `is_main_work` False (main_work): at most Gold 2."""
    unit, lines = LADDERS[question][column]
    i = _index(figure, lines)
    if i < 0:
        return None, None
    best, path = _place(i, verified, method_published, len(STEPS) - 1), 'absolute'
    if staff and staff > 0:
        j = _index(figure * REFERENCE_STAFF[question] / staff, lines)
        k = _place(j, verified, method_published, TITANIUM_2) if j >= 0 else -1
        if k > best:
            best, path = k, 'per_staff'
    if disputed:
        best = max(best - 2, 0)
    if not is_main_work:   # Platinum and above only where climate or the environment is its main work (main_work)
        best = min(best, STEPS.index('gold_2'))
    return STEPS[best], path


def line_words(question: str, column: str, level: str, per_staff: bool = False) -> str:
    """A level's verified line on a column: '30,000 t CO2e avoided or removed'; per staff: 'about 63 t ... for each of its staff'."""
    unit, lines = LADDERS[question][column]
    line = lines[STEPS.index(level)]
    if per_staff:
        value = line / REFERENCE_STAFF[question]
        return f'about {value:,.{0 if value >= 10 else 1 if value >= 1 else 2}f} {unit} for each of its staff'
    return f'{line:,} {unit}'

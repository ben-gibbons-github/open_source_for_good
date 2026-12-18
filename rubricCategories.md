# Rubric categories (the three category types of every graded employer)

Every employer with a rubric grade also has **three category types** (the site's user-facing "chips", `python/chips.py`, the filter tiles of
`client/src/EmployerCategoryFilter.tsx`; the owner, 2026-11-05: "every company that gets a new rubric grade is also given the 3 type
classifications"). They are used only for sorting and filtering; they never change a grade.

## The list (use these exact tokens)

| token | what belongs there |
|---|---|
| `climate_energy_animal_welfare` | climate solutions and clean energy (solar, wind, storage, carbon removal, efficiency, electrification), conservation and nature protection, animal welfare and rescue, sustainable food and farming |
| `health_medtech_mental_care` | hospitals, clinics, mental health, senior and long-term care, home care, public health, medical research, medicines, devices and health technology that serve patients |
| `tech_ai_media_for_good` | technology, AI, data, open source, journalism and media whose product or mission is the public good (safety tools, civic tech, accessibility tech, child protection tech, education tech) |
| `education_skills_opportunity` | schools, colleges, universities, early education, tutoring, job training, apprenticeships, libraries, museums and the arts that teach or open access |
| `veterans_human_rights_global_aid` | veterans and military families, human rights, refugees and migrants, legal aid, peace, international relief and development, anti-trafficking |
| `social_safety_housing_community` | housing and homelessness, food banks, child and family welfare, abuse prevention and survivor services, community centres, youth work, emergency services, public safety |
| `disability_accessibility` | disability services, accessibility, inclusive employment, neurodiversity, independent living |
| `impact_finance_economic_inclusion` | community banks and development lenders, microfinance, credit unions, impact investing, fair-pay and worker-ownership models, fundraising and giving platforms, workforce and small-business support |
| `none` | padding only: used when the employer fits fewer than three real categories |

## How to choose (the same for every employer)

1. Read the block (TYPE, WHAT IT DOES, HOW IT IS RUN, STAFF). Use only what it says.
2. List the categories the employer's **actual work** serves, most important first. A child-safety technology nonprofit is
   `tech_ai_media_for_good` and `social_safety_housing_community`; a solar installer is `climate_energy_animal_welfare`; a community hospital is
   `health_medtech_mental_care` and often `social_safety_housing_community`.
3. Give exactly three tokens: the real categories it fits (best fit first, at most three, never the same one twice), then `none` for any place left.
   An ordinary business with no mission fit gets `none none none`; do not stretch a category to fill a place.
   **Second chip (the owner, 2026-11-06):** an employer with Impact above 50 that fits any real category has at least two real tokens: after its best fit, give the
   next-closest real category its work serves (a hospital: `health_medtech_mental_care` then `social_safety_housing_community`; an employer whose only fit is one
   category gets the nearest related one). An employer whose three tokens are all `none` is exempt (no mission fit, nothing to stretch). `npm run green` asserts it.
4. The categories describe what the work is, not how good the employer is: a fossil-fuel or weapons employer is not placed in a good-work
   category because it has a foundation or a pledge.

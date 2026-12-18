"""Testing rubric scoring (rubric.py, or the scorecard: pass rb=scorecard) on the golden set: rubric answers read from legacy summaries to fit the weights,
golden runs through the search-first pipeline, and how scores agree across models, repeats and legacy.
Used by rubric_testing.ipynb; every model answer is cached, so re-running only asks what's new."""
import collections
import concurrent.futures
import datetime
import hashlib
import importlib
import json
import re
import threading
from pathlib import Path

import lazy_import

import employer_ai as ea
import rubric
import search_first as sf

np = lazy_import.module('numpy')   # imported on first use: see lazy_import.py
pd = lazy_import.module('pandas')
spearmanr = lazy_import.function('scipy.stats', 'spearmanr')

METRICS = ('audit', 'impact', 'qualityOfLife')
KINDS = ('direct', 'rubric', 'stretched', 'equal', 'p1', 'designed')
# "Designed" scores: no fitting to legacy. Each score is the mean value of its answers (the 0-1 goodness each level is
# defined with, unknown answers left out), mapped onto this range, then dragged down by the serious-flag penalties.
DESIGNED_RANGE = {'audit': (25, 95), 'qualityOfLife': (20, 95), 'impact': (5, 98)}

# ── Training answers: the rubric read from legacy summaries (no search) ──────────────────────────
TRAINING_PROMPT = """An analyst researched an employer and wrote the report below. Answer the rubric questions from this report alone.

Employer: {name}

## Report
### Due-diligence audit
{audit}

### Real-world impact
{impact}

### Workplace quality of life
{qol}

{section}"""


def training_section(rb=rubric):
    if hasattr(rb, 'training_section'):
        return rb.training_section()
    return (rb.prompt_section(sources=False)
            .replace('Judge from the evidence and well-established facts only.', 'Judge from the report only.')
            .replace('when the evidence (public records included) shows nothing', 'when the report mentions nothing')
            .replace("when the evidence doesn't settle", "when the report doesn't settle"))


def read_rows(path):
    path = Path(path)
    return [json.loads(line) for line in path.read_text().split('\n') if line.strip()] if path.exists() else []


def extract_training(client, candidates, path, size, model='gemini-3.8-flash', concurrency=24, seed=11, log=print, rb=rubric):
    """Rubric answers for legacy employers (not in the golden set) until `path` holds `size` of them. Employers already
    answered are kept, so a bigger size only asks for the extra ones."""
    done = {row['employer_key'] for row in read_rows(path) if not row.get('error') and row.get('model') == model}
    pool = [c for c in candidates if c['employer_key'] not in done]
    import random
    random.Random(seed).shuffle(pool)
    todo = pool[:max(0, size - len(done))]
    log(f'Training answers: {len(done)} cached, {len(todo)} to ask {model}')
    if not todo:
        return
    schema = {'type': 'OBJECT', 'properties': {'rubric': rb.rubric_schema(cited=False)}, 'required': ['rubric']}
    section, lock = training_section(rb), threading.Lock()

    def one(candidate):
        summaries = candidate['legacy']['summaries']
        prompt = TRAINING_PROMPT.format(name=candidate['name'], audit=summaries['audit'], impact=summaries['impact'],
                                        qol=summaries['qualityOfLife'], section=section)
        row = {'employer_key': candidate['employer_key'], 'name': candidate['name'], 'model': model,
               'legacy_scores': candidate['legacy']['scores'], 'hash': hashlib.sha256(prompt.encode()).hexdigest()[:16],
               'asked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
        try:
            row.update(ea.ask(client, model, prompt, '', False, response_schema=schema))
        except Exception as error:  # noqa: BLE001
            row['error'] = str(error)[:300]
        with lock, open(path, 'a') as out:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')

    with concurrent.futures.ThreadPoolExecutor(concurrency) as executor:
        for count, _ in enumerate(executor.map(one, todo), start=1):
            if count % 100 == 0:
                log(f'  {count}/{len(todo)}')


def load_training(path):
    answers, targets = [], collections.defaultdict(list)
    for row in read_rows(path):
        if row.get('error'):
            continue
        try:
            answers.append(json.loads(row['text'])['rubric'])
        except (ValueError, KeyError, TypeError):
            continue
        for metric in METRICS:
            targets[metric].append(row['legacy_scores'][metric])
    return answers, targets


class Scorer:
    """Weights fitted on training answers, plus a fixed linear stretch per score (a regression shrinks its predictions,
    so 'stretched' restores legacy's mean and spread)."""

    def __init__(self, answers, targets, log=print, rb=rubric, rules=False, fit_options=None):
        """fit_options: {metric: keyword arguments for rb.fit} (e.g. the fair quality-of-life fit's exclude / shrink_below)."""
        self.rb, self.rules = rb, []
        self.weights, self.stretch, self.reports = {}, {}, {}
        design = getattr(rb, 'DESIGN', None)
        # From the scorecard module itself: a version's module would build the source on its own questions.
        source = importlib.import_module('scorecard').version(design['points_from']) if design else rb
        for metric in METRICS:
            w, report = source.fit(answers, targets[metric], metric, **((fit_options or {}).get(metric) or {}))
            fitted = np.array([source.score(a, {metric: w})[metric] for a in answers])
            report['rho'] = spearmanr(fitted, targets[metric]).correlation
            self.stretch[metric] = (fitted.mean(), np.std(targets[metric]) / fitted.std(), float(np.mean(targets[metric])))
            if design:
                # The source version's fitted points with the designed changes (scorecard.design_points), its stretch kept
                # (so the designed points are what the tray shows) and its average kept: the intercept moves by what the
                # changes did to the practice employers' average points.
                fitted_w = w
                w = rb.design_points(metric, fitted_w, self.stretch[metric][1], answers, source.feature_names(metric))
                before = np.mean([fitted_w[0] + source.features(a, metric) @ fitted_w[1:] for a in answers])
                after = np.mean([w[0] + rb.features(a, metric) @ w[1:] for a in answers])
                w[0] += before - after
            self.weights[metric], self.reports[metric] = w, report
            log(f"{metric:14} ridge {report['ridge']:>5}  CV MAE {report['cv_mae']:.1f}  rank agreement with legacy {report['rho']:.2f}  "
                f"fitted spread {report['fitted_std']:.1f} vs legacy {report['target_std']:.1f}  (n={report['n']})")
        if rules:
            self.rules = rb.fit_rules(answers, targets)
        # The highest lifted value each score can have, where SCORE_RANGE's top is reached (8.27.0).
        self.tops = {}
        if getattr(rb, 'SCORE_RANGE', None) and hasattr(rb, 'best_points'):
            for metric in METRICS:
                mean, factor, target_mean = self.stretch[metric]
                self.tops[metric] = target_mean + (max(0.0, rb.best_points(metric, self.weights[metric])) - mean) * factor + rb.LIFT.get(metric, 0)

    def scores(self, answers, stretched=False, rules=True, top=100.0, size_temper=None):
        """top=None leaves the points and stretched scores unclipped above (the soft ceiling in penalized bends them);
        size_temper tempers a big employer's exposure answers (scorecard.SIZE_TEMPER)."""
        if size_temper:
            out = self.rb.score(answers, self.weights, top=top, size_temper=size_temper)
        else:
            out = self.rb.score(answers, self.weights, top=top) if top != 100.0 else self.rb.score(answers, self.weights)
        if rules and self.rules:
            out = self.rb.apply_rules(out, answers, self.rules)
        if stretched:
            for metric in METRICS:
                mean, factor, target_mean = self.stretch[metric]
                out[metric] = float(np.clip(target_mean + (out[metric] - mean) * factor, 0, top))
        return out

    def scores_p1(self, answers, top=None, **options):
        """'Lift, then drag down hard': the stretched points, lifted, then multiplied down by each serious flag
        (scorecard.penalized, which also takes shrink / max_take / floor / ceiling / size_temper); the stretched points as
        they are for a rubric without penalties. Unclipped above for the soft ceiling; top=100 and ceiling=100 give the
        hard clip. A big employer's exposure answers are tempered as production does (size_temper={} for none)."""
        if not hasattr(self.rb, 'penalized'):
            return self.scores(answers, stretched=True, rules=False)
        size_temper = options.get('size_temper', getattr(self.rb, 'SIZE_TEMPER', None))
        base = self.scores(answers, stretched=True, rules=False, top=top, size_temper=size_temper)
        if self.tops and 'ceiling_top' not in options:
            options = {**options, 'ceiling_top': self.tops}
        return self.rb.penalized(base, answers, **options)

    def scores_designed(self, answers):
        """Designed scores (see DESIGNED_RANGE), then the serious-flag penalties and floors, with no lift."""
        base = {}
        for metric, (low, high) in DESIGNED_RANGE.items():
            value = self.rb.equal_weight_score(answers, metric)
            base[metric] = low + (high - low) * (50 if value is None else value) / 100
        return self.rb.penalized(base, answers, lift={}) if hasattr(self.rb, 'penalized') else base

    def weights_table(self, metric, min_abs=0.5):
        return pd.DataFrame([{'feature': name, 'points': round(value, 1)} for name, value in self.rb.weights_table(self.weights[metric], metric)
                             if abs(value) >= min_abs])

    def rules_table(self):
        return pd.DataFrame([{'score': score, 'kind': kind, 'when': ' and '.join(f"{k} = {'/'.join(v)}" for k, v in condition.items()),
                              'limit': limit, 'training employers': n} for score, kind, condition, limit, n in self.rules])

    def cv_with_rules(self, answers, targets, folds=5, seed=0):
        """Held-out MAE and low/high shares for straight-line points vs points plus fitted caps and floors."""
        order = np.random.default_rng(seed).permutation(len(answers))
        rows = []
        for metric in METRICS:
            y = np.array(targets[metric], float)
            plain, ruled = np.zeros(len(y)), np.zeros(len(y))
            for held in np.array_split(order, folds):
                train = np.setdiff1d(order, held)
                w, _ = self.rb.fit([answers[i] for i in train], y[train], metric)
                rules = [r for r in self.rb.fit_rules([answers[i] for i in train], {m: [targets[m][i] for i in train] for m in METRICS}) if r[0] == metric]
                for i in held:
                    base = self.rb.score(answers[i], {metric: w})
                    plain[i] = base[metric]
                    ruled[i] = self.rb.apply_rules(base, answers[i], rules)[metric]
            rows.append({'score': metric, 'MAE points': round(float(np.abs(plain - y).mean()), 1), 'MAE with rules': round(float(np.abs(ruled - y).mean()), 1),
                         'under 30: legacy': f'{np.mean(y < 30):.0%}', 'points': f'{np.mean(plain < 30):.0%}', 'with rules': f'{np.mean(ruled < 30):.0%}',
                         '70+: legacy': f'{np.mean(y >= 70):.0%}', 'points ': f'{np.mean(plain >= 70):.0%}', 'with rules ': f'{np.mean(ruled >= 70):.0%}'})
        return pd.DataFrame(rows)


# ── Golden runs ─────────────────────────────────────────────────────────────────────────────────
def evidence_count(evidence):
    return max([int(n) for n in re.findall(r'^\[(\d+)\]', evidence or '', re.M)] or [0])


def load_run(path, scorer, offsets, cited):
    """{employer_key: {'direct', 'rubric', 'stretched', 'equal' scores, 'answers', 'row', 'dropped'}} for a golden run;
    cited runs have uncited answers gated first (rubric.gate)."""
    out = {}
    for key, row in sf.latest_rows(path).items():
        text = row.get('text') or ''
        if sf.is_unidentified(text):
            continue
        try:
            full = json.loads(text)
        except ValueError:
            continue
        parsed = ea.parse_answer(text)
        if not parsed or 'rubric' not in full:
            continue
        answers, dropped = scorer.rb.gate(full['rubric'], evidence_count(row.get('evidence'))) if cited else (full['rubric'], 0)
        out[key] = {'direct': ea.shown_scores(parsed['raw_scores'], offsets), 'rubric': scorer.scores(answers),
                    'stretched': scorer.scores(answers, stretched=True), 'equal': {m: scorer.rb.equal_weight_score(answers, m) for m in METRICS},
                    'p1': scorer.scores_p1(answers), 'designed': scorer.scores_designed(answers),
                    'answers': answers, 'raw_answers': full['rubric'], 'row': row, 'dropped': dropped, 'summaries': parsed['summaries']}
    return out


def run_costs(data):
    rows = []
    for run, per in data.items():
        costs = [c for c in (ea.call_cost({**v['row'], 'searches': 0}) for v in per.values()) if c is not None]
        rows.append({'run': run, 'scored': len(per), 'model $/employer': round(float(np.mean(costs)), 4) if costs else None,
                     'uncited answers dropped/employer': round(np.mean([v['dropped'] for v in per.values()]), 1) if per else None})
    return pd.DataFrame(rows).set_index('run')


def agreement(data, pairs):
    """Per pair of runs and score: rank agreement, mean absolute gap and mean shift, for each kind of score."""
    rows = []
    for a, b in pairs:
        if a not in data or b not in data:
            continue
        for metric in METRICS:
            line = {'pair': f'{a} vs {b}', 'score': metric}
            for kind in KINDS:
                keys = [k for k in data[a] if k in data[b] and data[a][k][kind][metric] is not None and data[b][k][kind][metric] is not None]
                x = np.array([data[a][k][kind][metric] for k in keys]); y = np.array([data[b][k][kind][metric] for k in keys])
                line[f'{kind} rank'] = round(spearmanr(x, y).correlation, 2)
                line[f'{kind} gap'] = round(float(np.abs(x - y).mean()), 1)
                line[f'{kind} shift'] = round(float((y - x).mean()), 1)
            rows.append(line)
    return pd.DataFrame(rows)


def against_legacy(data, golden, candidates):
    """Per run, kind and score: slope, spread ratio, bias, rank agreement and gap against legacy, and the share of
    scores under 30 / at least 70 weighted to all scored employers (the golden set is stratified by legacy score)."""
    import build_golden_dataset as b
    populations = {m: collections.Counter(b.score_bin(c['legacy']['scores'][m]) for c in candidates) for m in METRICS}
    rows = []
    for run, per in data.items():
        for kind in KINDS:
            for metric in METRICS:
                keys = [k for k in per if per[k][kind][metric] is not None]
                x = np.array([golden[k]['legacy']['scores'][metric] for k in keys], float)
                y = np.array([per[k][kind][metric] for k in keys], float)
                bins = collections.Counter(b.score_bin(int(v)) for v in x)
                w = np.array([populations[metric][b.score_bin(int(v))] / bins[b.score_bin(int(v))] for v in x])
                rows.append({'run': run, 'scores': kind, 'score': metric, 'slope': round(np.polyfit(x, y, 1)[0], 2),
                             'spread': round(y.std() / x.std(), 2), 'bias': round(float((y - x).mean()), 1),
                             'rank': round(spearmanr(x, y).correlation, 2), 'gap': round(float(np.abs(y - x).mean()), 1),
                             'under 30': f'{np.average(y < 30, weights=w):.0%}', '70+': f'{np.average(y >= 70, weights=w):.0%}'})
    return pd.DataFrame(rows)


def legacy_population_shares(candidates):
    return pd.DataFrame([{'score': m, 'under 30': f"{np.mean([c['legacy']['scores'][m] < 30 for c in candidates]):.0%}",
                          '70+': f"{np.mean([c['legacy']['scores'][m] >= 70 for c in candidates]):.0%}"} for m in METRICS])


def question_agreement(data, pairs, rb=rubric):
    """Per question: how often two runs gave the same answer."""
    rows = []
    for a, b in pairs:
        if a not in data or b not in data:
            continue
        common = [k for k in data[a] if k in data[b]]
        for metric, questions in rb.RUBRIC.items():
            for question in questions:
                same = [data[a][k]['answers'][metric].get(question['key']) == data[b][k]['answers'][metric].get(question['key']) for k in common]
                rows.append({'question': f"{metric}.{question['key']}", 'pair': f'{a} vs {b}', 'same answer': round(float(np.mean(same)), 2)})
    table = pd.DataFrame(rows).pivot(index='question', columns='pair', values='same answer')
    return table.sort_values(table.columns[0])


def unknown_rates(data, rb=rubric):
    rows = []
    for metric, questions in rb.RUBRIC.items():
        for question in questions:
            if question['unknown']:
                rows.append({'question': f"{metric}.{question['key']}",
                             **{run: round(float(np.mean([v['answers'][metric].get(question['key']) == rb.UNKNOWN for v in per.values()])), 2)
                                for run, per in data.items()}})
    return pd.DataFrame(rows).set_index('question')


def scorecard(entry, metric, rb=rubric):
    """One employer's rubric answers for a score, with the evidence each cited answer points to."""
    evidence = {int(n): line for n, line in re.findall(r'^\[(\d+)\] (.*)$', entry['row'].get('evidence') or '', re.M)}
    raw = entry['raw_answers'].get(metric) or {}
    rows = []
    keys = ([rb.REVIEW_RATING] if metric == 'qualityOfLife' else []) + [q['key'] for q in rb.RUBRIC[metric]]
    for key in keys:
        source = raw.get(f'{key}_source')
        rows.append({'question': key, 'answer': raw.get(key), 'counted as': entry['answers'][metric].get(key),
                     'source': (evidence.get(source, '')[:140] if isinstance(source, int) else '')})
    return pd.DataFrame(rows)


# [3], and grouped [2, 4, 5] (both appear; the UI should render both as hover links).
CITATION = re.compile(r'\[(\d+(?:\s*,\s*\d+)*)\]')


def citations(text):
    return [int(n) for group in CITATION.findall(text or '') for n in group.split(',')]


def summary_stats(data, short=80):
    """Per run and summary: words (citation markers left out), the share under `short` words, citations per summary,
    and citations pointing at no evidence item (a UI hover would find nothing)."""
    rows = []
    for run, per in data.items():
        for metric in METRICS:
            words, cites, bad, uncited = [], [], 0, 0
            for entry in per.values():
                text = entry['summaries'].get(metric) or ''
                found = citations(text)
                words.append(len(CITATION.sub('', text).split()))
                cites.append(len(found))
                bad += sum(1 for n in found if not 1 <= n <= evidence_count(entry['row'].get('evidence')))
                uncited += not found
            rows.append({'run': run, 'summary': metric, 'words (mean)': round(float(np.mean(words))), 'words (min)': int(np.min(words)),
                         f'under {short} words': f'{np.mean(np.array(words) < short):.0%}', 'citations (mean)': round(float(np.mean(cites)), 1),
                         'with no citation': f'{uncited / max(1, len(per)):.0%}', 'citations to nothing': bad})
    return pd.DataFrame(rows)


def tags_table(data, rb):
    """How often each tag was given (after dropping uncited ones), per run, plus the other_tags seen."""
    rows = []
    for name in rb.TAG_NAMES:
        rows.append({'tag': name, **{run: sum(any(t.get('tag') == name for t in v['answers'].get('tags') or []) for v in per.values()) for run, per in data.items()}})
    others = collections.Counter(t.get('label', '').strip().lower() for per in data.values() for v in per.values() for t in v['answers'].get('other_tags') or [])
    return pd.DataFrame(rows).set_index('tag'), others.most_common(30)


def cited_summary(entry):
    """A summary's citations resolved to their evidence (what a hover in the UI would show)."""
    evidence = {int(n): line for n, line in re.findall(r'^\[(\d+)\] (.*)$', entry['row'].get('evidence') or '', re.M)}
    out = {}
    for metric in METRICS:
        text = entry['summaries'].get(metric) or ''
        out[metric] = (text, {n: evidence.get(n, '(no such evidence item)')[:160] for n in sorted(set(citations(text)))})
    return out


def answer_shift(training_answers, data, run, questions, rb):
    """Share of each answer among training employers (read from legacy summaries) and in a golden run (read from
    search evidence): where they differ, points fitted on one don't fit the other."""
    rows = []
    for metric, key in questions:
        train = collections.Counter((rb.normalize(a).get(metric) or {}).get(key) for a in training_answers)
        gold = collections.Counter(v['answers'][metric].get(key) for v in data[run].values())
        for level in [name for q in rb.RUBRIC[metric] if q['key'] == key for name in rb.levels(q)]:
            rows.append({'question': f'{metric}.{key}', 'answer': level, 'training (summaries)': f'{train[level] / max(1, sum(train.values())):.0%}',
                         f'{run} (evidence)': f'{gold[level] / max(1, sum(gold.values())):.0%}'})
    return pd.DataFrame(rows)


def expand_short_summaries(client, data, run, golden, cache_path, rules, model='gemini-3.5-flash-lite', min_words=None, concurrency=12, log=print):
    """One small call per summary under min_words (scorecard.MIN_SUMMARY_WORDS): rewritten longer from the same evidence,
    keeping its citations. Cached per employer, summary and text. Returns {employer_key: {metric: new summary}}."""
    import scorecard
    min_words = min_words or scorecard.MIN_SUMMARY_WORDS

    def pick(old, new, count):
        # The rewrite with citations to nothing removed; the original if the rewrite came back no longer.
        new = scorecard.clean_citations(new, count)
        return new if scorecard.word_count(new) > scorecard.word_count(old) else old
    cache = {(r['employer_key'], r['metric'], r['hash']): r for r in read_rows(cache_path) if not r.get('error')}
    todo, out = [], collections.defaultdict(dict)
    for key, entry in data[run].items():
        for metric in METRICS:
            text = entry['summaries'].get(metric) or ''
            words = scorecard.word_count(text)
            if words >= min_words:
                continue
            count = evidence_count(entry['row'].get('evidence'))
            prompt = scorecard.EXPAND_PROMPT.format(title={'audit': 'due-diligence', 'impact': 'real-world impact', 'qualityOfLife': 'workplace quality-of-life'}[metric],
                                                    name=golden[key]['name'], words=words, rules=rules, summary=text, count=count,
                                                    topic=scorecard.SUMMARY_TOPICS[metric],
                                                    evidence=scorecard.EVIDENCE_INSTRUCTIONS + '\n' + (entry['row'].get('evidence') or ''))
            digest = hashlib.sha256((model + prompt).encode()).hexdigest()[:16]
            if (key, metric, digest) in cache:
                out[key][metric] = pick(text, json.loads(cache[(key, metric, digest)]['text'])['summary'], count)
            else:
                todo.append((key, metric, prompt, digest, text, count))
    log(f'{sum(len(v) for v in out.values())} short summaries rewritten before, {len(todo)} to ask {model}')
    lock = threading.Lock()

    def one(item):
        key, metric, prompt, digest, text, count = item
        row = {'employer_key': key, 'metric': metric, 'hash': digest, 'model': model}
        try:
            row.update(ea.ask(client, model, prompt, '', False, response_schema=scorecard.EXPAND_SCHEMA))
            new = json.loads(row['text'])['summary']
        except Exception as error:  # noqa: BLE001
            row['error'], new = str(error)[:300], None
        with lock:
            with open(cache_path, 'a') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
            if new:
                out[key][metric] = pick(text, new, count)

    with concurrent.futures.ThreadPoolExecutor(concurrency) as executor:
        list(executor.map(one, todo))
    return dict(out)


def with_summaries(per, replacements):
    """A copy of a run's entries with some summaries replaced (e.g. by expand_short_summaries)."""
    out = {}
    for key, entry in per.items():
        entry = dict(entry)
        if key in replacements:
            entry['summaries'] = {**entry['summaries'], **replacements[key]}
        out[key] = entry
    return out


def clean_all_citations(per, rb):
    """A copy of a run's entries with every summary's citations to missing evidence removed (as the UI would get them)."""
    out = {}
    for key, entry in per.items():
        count = evidence_count(entry['row'].get('evidence'))
        out[key] = {**entry, 'summaries': {m: rb.clean_citations(t, count) for m, t in entry['summaries'].items()}}
    return out


def population_weights(golden, candidates, metric, keys):
    """Weights that turn the golden set (stratified by legacy score) back into all scored employers."""
    import build_golden_dataset as b
    population = collections.Counter(b.score_bin(c['legacy']['scores'][metric]) for c in candidates)
    bins = [b.score_bin(golden[k]['legacy']['scores'][metric]) for k in keys]
    sample = collections.Counter(bins)
    return np.array([population[x] / len(candidates) / (sample[x] / len(keys)) for x in bins])


BANDS = [(0, 30, 'under 30'), (30, 50, '30-49'), (50, 70, '50-69'), (70, 101, '70+')]


def distribution_table(sources, golden, candidates):
    """Per score: mean, spread and share per band for the legacy population and for each source, a dict of
    {name: {employer_key: {metric: score}}} on the golden set, weighted back to all scored employers."""
    rows = []
    for metric in METRICS:
        legacy = np.array([c['legacy']['scores'][metric] for c in candidates], float)
        rows.append({'score': metric, 'source': 'legacy (all employers)', 'mean': round(legacy.mean()), 'spread': round(legacy.std()),
                     **{label: f'{np.mean((legacy >= lo) & (legacy < hi)):.0%}' for lo, hi, label in BANDS}})
        for name, scores in sources.items():
            keys = [k for k in scores if scores[k].get(metric) is not None]
            y = np.array([scores[k][metric] for k in keys], float)
            w = population_weights(golden, candidates, metric, keys)
            mean = np.average(y, weights=w)
            rows.append({'score': metric, 'source': name, 'mean': round(mean), 'spread': round(float(np.sqrt(np.average((y - mean) ** 2, weights=w)))),
                         **{label: f'{np.average((y >= lo) & (y < hi), weights=w):.0%}' for lo, hi, label in BANDS}})
    return pd.DataFrame(rows)


def text_histogram(values, weights=None, width=40):
    """A 10-point histogram as text bars."""
    counts = np.histogram(values, bins=list(range(0, 101, 10)), weights=weights)[0]
    counts = counts / counts.sum()
    return '\n'.join(f'{lo:>3}-{lo + 9:<3} {"█" * int(round(c * width)):<{width}} {c:.0%}' for lo, c in zip(range(0, 100, 10), counts))


def impact_by_kind(per, golden, rb):
    """Impact by the scorecard's impact area and mission answer: new scores against legacy."""
    rows = []
    for key, entry in per.items():
        answers = entry['answers']['impact']
        rows.append({'impact_area': answers.get('impact_area'), 'mission_first': answers.get('mission_first', answers.get('mission_integrity')),
                     'new impact': entry['rubric']['impact'], 'legacy impact': golden[key]['legacy']['scores']['impact']})
    df = pd.DataFrame(rows)
    by_area = df.groupby('impact_area').agg(employers=('new impact', 'size'), new_mean=('new impact', 'mean'), legacy_mean=('legacy impact', 'mean'),
                                            new_min=('new impact', 'min'), new_max=('new impact', 'max')).round(0).sort_values('new_mean')
    by_mission = df.groupby('mission_first').agg(employers=('new impact', 'size'), new_mean=('new impact', 'mean'), legacy_mean=('legacy impact', 'mean')).round(0)
    return by_area, by_mission


REASON_KEYS = {'audit': ['identity', 'financial_health', 'legal_severity', 'posting_legitimacy', 'product_service_health'],
               'qualityOfLife': ['review_rating', 'overall_sentiment', 'management', 'culture', 'compensation'],
               'impact': ['impact_area', 'mission_centrality', 'depth_of_need', 'harm', 'mission_first']}


def extremes(per, golden, metric, n=8, kind='rubric'):
    """The n highest and lowest employers on a score (of the given kind), with the answers most behind it, and the
    penalties that applied when the kind has them."""
    rows = []
    for key, entry in per.items():
        answers = entry['answers'][metric]
        row = {'employer': golden[key]['name'][:38], 'score': round(entry[kind][metric]), 'legacy': golden[key]['legacy']['scores'][metric],
               'answers': ', '.join(f'{k}={answers.get(k)}' for k in REASON_KEYS[metric] if answers.get(k) not in (None, 'unknown'))}
        if 'penalties' in entry[kind]:
            row['penalties'] = ', '.join(entry[kind]['penalties'])
        rows.append(row)
    df = pd.DataFrame(rows).sort_values('score')
    return df.tail(n).iloc[::-1], df.head(n)


def load_answers(path, rb, cited=True):
    """{employer_key: scorecard answers} from a run, gated and normalised as production would read them (no scores:
    for fitting). Unidentified employers and unparseable answers are left out."""
    out = {}
    for key, row in sf.latest_rows(path).items():
        text = row.get('text') or ''
        if sf.is_unidentified(text):
            continue
        try:
            answers = json.loads(text)['rubric']
        except (ValueError, KeyError, TypeError):
            continue
        out[key] = rb.gate(answers, evidence_count(row.get('evidence')))[0] if cited else answers
    return out


def answers_side_by_side(summary_answers, evidence_answers, rb, questions):
    """For employers answered both ways: how often each answer matches, and how often each way says unknown."""
    rows = []
    for metric, key in questions:
        same, unknown_s, unknown_e, n = 0, 0, 0, 0
        for employer, e in evidence_answers.items():
            s = summary_answers.get(employer)
            if s is None:
                continue
            a, b = (rb.normalize(s).get(metric) or {}).get(key), (e.get(metric) or {}).get(key)
            n += 1; same += a == b; unknown_s += a == rb.UNKNOWN; unknown_e += b == rb.UNKNOWN
        if n:
            rows.append({'question': f'{metric}.{key}', 'same answer': f'{same / n:.0%}', 'unknown from summaries': f'{unknown_s / n:.0%}',
                         'unknown from search': f'{unknown_e / n:.0%}', 'employers': n})
    return pd.DataFrame(rows)


def _flagged(rb, answers, metric, min_factor=0.25):
    return any(score == metric and factor >= min_factor and rb._matches(answers, condition) for score, condition, factor, _ in getattr(rb, 'PENALTIES', []))


def pipeline_report(runs, golden, candidates, rb_of, kind='p1'):
    """One row per run: how its `kind` scores behave. runs: {name: load_run output}; rb_of: {name: scorecard module}.
    - mean / spread / under 30 / 70+: weighted back to all scored employers;
    - flags caught: employers whose answers carry a serious flag (a penalty taking 25%+) scoring under 40 (audit) or 45 (QoL);
    - clean passed: employers with no penalty at all scoring 55+;
    - legacy lows caught: golden employers legacy put under 30 that score under 40 here;
    - impact means for ordinary businesses, harmful industries and mission-driven employers;
    - unknown: share of quality-of-life questions answered unknown; words: mean summary length; cost per employer."""
    rows = []
    for name, per in runs.items():
        rb, line = rb_of[name], {'run': name, 'scores': kind}
        for metric in ('audit', 'qualityOfLife', 'impact'):
            keys = list(per)
            y = np.array([per[k][kind][metric] for k in keys], float)
            w = population_weights(golden, candidates, metric, keys)
            mean = np.average(y, weights=w)
            short = {'audit': 'A', 'qualityOfLife': 'Q', 'impact': 'I'}[metric]
            line[f'{short} mean'] = round(mean)
            line[f'{short} spread'] = round(float(np.sqrt(np.average((y - mean) ** 2, weights=w))))
            line[f'{short} <30'] = f'{np.average(y < 30, weights=w):.0%}'
            line[f'{short} 70+'] = f'{np.average(y >= 70, weights=w):.0%}'
            legacy_low = [k for k in keys if golden[k]['legacy']['scores'][metric] < 30]
            limited = [per[k][kind].get(f'{metric}_limited') for k in keys]
            if any(v is not None for v in limited):
                line[f'{short} limited'] = f'{np.mean([bool(v) for v in limited]):.0%}'
            line[f'{short} legacy lows caught'] = f"{np.mean([per[k][kind][metric] < 40 for k in legacy_low]):.0%}" if legacy_low else ''
            if metric != 'impact':
                bar = 40 if metric == 'audit' else 45
                flagged = [k for k in keys if _flagged(rb, per[k]['answers'], metric)]
                clean = [k for k in keys if not _flagged(rb, per[k]['answers'], metric, min_factor=0.0)]
                line[f'{short} flags caught'] = f"{np.mean([per[k][kind][metric] < bar for k in flagged]):.0%} of {len(flagged)}" if flagged else '-'
                line[f'{short} clean passed'] = f"{np.mean([per[k][kind][metric] >= 55 for k in clean]):.0%} of {len(clean)}" if clean else '-'
        groups = {'ordinary': lambda a: a.get('impact_area') == 'ordinary_commercial', 'harmful': lambda a: a.get('impact_area') == 'harmful_industry',
                  'mission': lambda a: a.get('mission_centrality') in ('core_mission', 'major_part')}
        for label, test in groups.items():
            values = [per[k][kind]['impact'] for k in per if test(per[k]['answers'].get('impact') or {})]
            line[f'I {label}'] = round(float(np.mean(values))) if values else ''
        qol_questions = [q['key'] for q in rb.RUBRIC['qualityOfLife'] if q['unknown']]
        line['Q unknown'] = f"{np.mean([per[k]['answers']['qualityOfLife'].get(q) == rb.UNKNOWN for k in per for q in qol_questions]):.0%}"
        line['words'] = round(float(np.mean([rb.word_count(per[k]['summaries'].get(m)) for k in per for m in METRICS])))
        costs = [c for c in (ea.call_cost({**per[k]['row'], 'searches': 0}) for k in per) if c is not None]
        search = [(per[k]['row'].get('stats') or {}).get('search_cost_full', 0) for k in per]
        line['$/employer'] = round(float(np.mean(costs) + np.mean(search)), 4) if costs else None
        rows.append(line)
    return pd.DataFrame(rows).set_index('run')


class DesignedScorer:
    """Designed scores only (no fitting, so no practice answers needed), with the Scorer interface load_run uses:
    every kind ('rubric', 'stretched', 'p1', 'designed') is the designed score."""

    def __init__(self, rb):
        self.rb = rb

    def scores_designed(self, answers):
        return Scorer.scores_designed(self, answers)

    def scores(self, answers, stretched=False, rules=True):
        return self.scores_designed(answers)

    def scores_p1(self, answers):
        return self.scores_designed(answers)

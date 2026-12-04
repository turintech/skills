# Discovery report design

A report exists so someone can take a conclusion away from it. Every figure answers one question and says its answer in words beside the chart. Render the snapshot; do not re-join CLI JSON.

## 0. The user's prompt takes precedence

A chart, chart type, colours, versions or layout the user asks for is drawn exactly as asked. "Box plot of all versions, best in green, worst in red, the middling ones in yellow, baseline in bright blue" gets box plots of every version in exactly those colours. Every kit figure takes a per-item `color` for this. The data truth rules still hold: real runs, gaps not zeros, `n` shown. Everything below is the default for what the prompt leaves open.

## 1. Settle the story first

Work out what the reader wants to take away before choosing a chart. Most prompts say it:

| The prompt says | The story | Figures |
|---|---|---|
| only "compare", "show", "chart", "visualise" the run (**the default**) | Best vs baseline: how much better, and is it real? | Title with the % and falcon's verdict, chips, headline, `compareRuns`, `forest`, method note |
| "is it real", "is it noise", "significant", "reliable" | Is the gain bigger than run-to-run noise? | The default, or every run against the baseline's spread (`strip`) for one version |
| "how did it go", "over time", "did steering help" | How did the search unfold? | Generation-order trajectory, annotated |
| "what did it try", "what worked", "why did it fail" | What did the agent try, and what came of it? | Versions grouped by outcome, with the Experiments' conclusions |
| "AI-assessed", "code quality", "what did the model think" | How did the Orchestrator model score the code? | AI Metrics, in their own figure |
| two metrics, "trade-off", "cost of" | What does one metric cost in the other? | Pareto scatter over the named axes |
| a specific chart ("a bar chart of...", "just the table") | Theirs | Exactly what they asked for (section 0) |

When the prompt names no story, build the default. Do not ask first.

**Before building anything, check what was named exists:** the run, the version number, the metric. If it does not (a "version 12" in a run of ten), say what does exist and ask; never chart the nearest match silently.

### The default: best vs baseline

In this order, with the kit calls from [report-kit.md](report-kit.md):

1. **Title:** the finding with the % and falcon's verdict: "v5 is 10.9% faster than the baseline, a real gain". The version is the Web UI's Best (`webUiBest`, the highest Composite score). The lede is `bestLines.lede`, word for word: it says how the version was chosen, names each measured metric whose own best version is another, and flags a stored direction worth checking in Settings > Metrics. A page you write yourself carries it too; `check_report.py` fails without it. Without a Web UI Best, the collector leads with the best on the lead metric (`bestLines.metric`, the one the Web UI's Versions graphs open on) and the lede says why.
2. **Chips:** falcon's verdict (the strong chip only for `better`), the 95% interval, and the runs per side.
3. **Headline:** baseline mean, then the %, then the best version's mean.
4. **Figure 1, `baselineBest`:** per metric, two bars: the baseline and the headline version, values on the bars, Artemis's change as the badge in the panel title, and `bestLines.notes[metric]` as the panel's note, word for word.
5. **Figure 2, `compareRuns`:** every run of the lead metric's (`bestLines.metric`) baseline and best version, the gap between the means labelled with the %; only when the collector had each reading.
6. **Figure 3, `forest`:** every measured version's % change with its 95% interval, best first.
7. **Method note** (quiet bullets): runs per version; verdicts, changes and intervals are Artemis's own (`discovery compare`), as the Web UI shows them; falcon's suggested runs when a verdict is `pending`; and, when the Experiment's conclusion disagrees with falcon's verdict, one bullet that says so.

With one run per side there is no test: Figure 1 shows the baseline against each version (the best 8 when there are more), labelled "1 run each, not confirmed", with no badge, and Figures 2 and 3 are left out. Answer in text only when there is a single number.

### Custom requests

When the user names the chart, build that chart, in the colours they name, with the same page anatomy and truth rules:

| The user asks for | Draw |
|---|---|
| a distribution, spread, or "how noisy" | every measurement (`strip`) below about ten per group; box plots (`boxes`: box and whiskers, no dots over them) from there, or whenever they ask for box plots |
| two things compared (a version and the baseline, two versions) | a two-row `strip` or `boxes`, the gap between the groups labelled when they do not overlap |
| a change over the run, or since a steer | `trajectory`, annotated at the steer |
| a relationship between two metrics | `scatter`, with ratio lines when one is a reference |
| a ranking, "which is best" | `rankedBars` of the change, best first |
| "all the runs", a project, "all the branches" | `--project`, then section 6 |

If the request fits none of these, draw it with the kit's SVG helpers in the same style, and keep one finding under it.

An unattended run (scheduled, nobody to ask) builds the default too. Three figures at most by default; more only on request.

## 2. Page anatomy

1. **Eyebrow:** project or repository and the metric key. Small, neutral.
2. **Title: the main finding, as a sentence.** It must be true of the raw measurements on the page, for example "v5 is 10.9% faster than the baseline, a real gain" or "No version beat the baseline". Numbers are welcome in the title; adjectives need evidence on the page.
3. **Chips** under the title: falcon's verdict, the interval and the runs per side. A one-line lede only when the task needs explaining.
4. **Headline comparison:** baseline mean, then the change (`pctBetter`, with `timesBetter` under it), then the best measured version's mean and name. It sits at the top of Figure 1's card.
5. **Figures**, each as: the **question as its heading**, the chart, then **findings as bullets** directly under it. A caption line only when a mark needs explaining.
6. **Method note:** quiet bullets under the figures.
7. **Every version** table, collapsed, when asked for.
8. **Footer:** run id, runner, baseline commit, source command, and **Open in Artemis**.

### Findings

A finding is what a reader should remember from its figure. Few words, bullets not paragraphs, one idea per bullet.

- **Lead with the answer, in bold:** "**No overlap:** all 3 v5 runs beat every baseline run".
- Then one fact per bullet, with numbers from the snapshot: "Weakest v5 run 2.96 fps against the baseline's best 2.72 fps".
- Answer the heading's question, not a description of the chart.
- Name versions by label and change: "v4, merged neighbour cell lists".
- Say when the answer is "no" or "within the noise". A report that finds nothing is still a finding.

### Captions

Optional. One line when a mark needs explaining: what a mark is (mean of `n`, or one run), the baseline commit, the source command.

## 3. The figures

**Baseline against the best (`baselineBest`).** One small panel per metric, two bars: the baseline in the baseline colour and the best version in the accent, labelled "Artemis vN". Values print on the bars; no grid lines, axes or grey. The panel title carries Artemis's change ("1.67× better"), green only for a `better` verdict, red only for `worse`, plain otherwise with "within the noise" or "too few runs to tell". With `bars` it draws the baseline against each version instead.

**Best vs baseline, every run (`compareRuns`).** Two rows, the baseline and the best version. Every run is a large dot, a tick marks the mean, a band spans slowest to fastest run (accent-soft for the best, neutral for the baseline). Mean labels sit above the baseline's row and below the best's, so they never meet the bracket between the means, which carries the % and p.

**Every version's change (`forest`).** One row per measured version, best first: the % change as a dot, its 95% interval (`vsBaseline.ciLowPct` to `ciHighPct`) as a bar, a zero line labelled "baseline". Filled dot: falcon says `better` or `worse`. Hollow: `noise` or `pending`. The best version in the accent; better or worse ones in ink; the rest muted grey. The right column gives the % and falcon's verdict.

**Change per version (ranked bars).** Horizontal bars of `pctBetter` (or `timesBetter`), sorted best first, from a zero line that is the baseline. Value label at each bar's end, version label on the left. The best version in the accent colour, the rest neutral. Versions with no measurement listed at the bottom as text, not as zero-length bars.

**Distributions.** When the user asks to compare distributions, show every individual run until there are about ten per version; a box plot, violin or density curve drawn from three points invents a shape. Smoothed density curves need about ten runs in every group, not just most of them; below that, use box plots (box and whiskers, no dots over them; under five runs, the runs themselves as a strip). Mark each group's range and mean, and label the gap between the groups when they do not overlap. With enough runs, or when the user asks for them, draw box plots with every measurement overlaid: box from first to third quartile, a line at the median, whiskers from slowest to fastest run (no outliers at these sample sizes), `n` beside each label, and a small key that says how to read a box. When the run has an in-run reference (cuBLAS beside a Triton kernel), draw the same box plots for the reference: a wide reference box means the machine moved, not the code.

**Every run against the baseline (strip plot).** One row per version, baseline first. Each individual run (`runs`) is a dot; a short tick marks the mean. A shaded band spans the baseline's min to max across the whole plot. This is the honest answer to "is it real": say how many of a version's runs fall inside the baseline band. Skip it when `count` is 1 and say so in the lede.

**Search trajectory.** `pctBetter` by version number (versions are numbered in the order they were made). A zero line for the baseline, a line through consecutive measured versions that breaks at gaps, a ring on the best version, and a value label on the points the finding mentions. Annotate what explains the shape when it is known from this conversation or the run: a steer ("steered toward the solver loops" between v5 and v6), a version set aside. Do not add a running-best line unless the reader is judging how fast the search found things.

Steers: the collector reads them from the run's chat (`steering.points`), so a new conversation marks them too. Each has the guidance and `firstVersion`, the first version made after it; draw the mark just before that version. Every later user message on the chat counts, apart from a resent task and a `/` command, so a question someone typed to the agent shows as a steer too; its text is shown as written, so the reader can tell. The default page marks steers on the Composite score chart, which is drawn only when three or more versions have different scores; otherwise the steer is a line in the method note. When `steering.reason` is set the chat could not be read: say the steers are unknown, and never guess one from the shape of the line.

The default report ends with the Composite score per version once three or more versions have one and the scores differ (the same score everywhere is one line in the method note), and draws it the same way when the user asks for it over time: each version's `fitness` as its own trajectory, titled "Composite score (the platform's roll-up of the metrics by importance)", never on the same axis as a measured metric and without a zero line.

**Versions by outcome.** Cards or a compact table grouped as measured improvement, no measurable change, slower, and failed or not measured. Each row: label, the experiment title, the measured change, and the Experiment's conclusion, visibly separate from the measurement.

**AI Metrics.** Metrics with `kind: quality` are scored by the Orchestrator model from the code, not measured. Give them their own figure, after the measured ones: `rankedBars` of each version's score per metric, with the baseline as the reference line when it has a score. Caption it "Scored by the Orchestrator model from the code; a judgement, not a measurement." Never put them in the title, the headline, `forest` or a verdict, and never average them with measured metrics. When the user asks for "all metrics", show measured metrics and AI Metrics as two separate figures.

**Pareto scatter.** Only for two named axes. Label the points on the front the snapshot stores (`fronts[a][b]`, the collector's dominance rule on falcon's means) and work none out on the page; caption it "the front over falcon's means, no claim of significance".

## 4. Visual standard

A professional data designer should be happy to put their name to it.

- **Three colours by default:** ink, a muted grey for noise, pending and supporting marks, and one accent for the best version (or everything after a steer). A second hue only for a real category the reader needs (before and after a steer). Colour by better and worse only when the user asks for it, and then exactly as they ask.
- **Validate the palette** when the dataviz skill's validator is available, in both themes.
- **Recessive structure:** faint grid lines, no chart borders, no drop shadows on marks. Axis labels name the metric and unit.
- **Label directly:** value labels on the marks the finding talks about; no legend for a single series; a legend when colour carries a category.
- **Type:** one family (IBM Plex Sans, with a system fallback) and tabular figures everywhere. No monospace anywhere in the report. Headings at least one step above body text; the title is the largest thing on the page. No `ch` width limits on report text: findings run the full width.
- **Figures sized to read:** at least 520px of drawing width, horizontal scroll on phones rather than squashing.
- **Hover** shows the exact values (mean, runs, % vs baseline, the Experiment's conclusion). Nothing on the page depends on hover.
- Light and dark themes both designed, and a background set on the page.

## 5. What the data can and cannot say

- The report leads with the Web UI's Best (`bestLines`); each metric's own best is its raw winner (`perMetricWinners[metric].raw`). If a raw winner fails the eligibility gate, a note names the gate and the best eligible version.
- Directions are the project's stored ones, as in the Web UI, even when the task suggests otherwise; `bestLines.lede` flags one that looks reversed, so the user can check Settings > Metrics. Never rank by the direction you think it should have.
- A version with a strong measurement and a **refuted** conclusion usually means it did not beat an earlier version. Say so in the finding, from `experimentConclusion`, so the table does not read as a failure.
- Missing measurements are gaps with a reason (`executionStatus`, `lifecycle`), never zeros.
- "Real" means falcon's verdict in `vsBaseline` is `better` (or `worse` for a real loss). Never compute a p-value, interval or verdict in the page or by hand.
- Always show the runs beside a verdict. Say "within the noise" for `noise`, never "worse", and "too few runs to tell" for `pending`.
- Say what the runs show too: "all 3 v1 runs beat all 3 baseline runs", or "two of v2's runs sit inside the baseline band".
- One direction per metric, from the snapshot (`higherIsBetter`, the platform's). When it is `null`, ask which way is better before naming a winner.
- No single overall winner across several objectives unless the user gives the rule.

## 6. Comparing several runs

When the user asks about a project, several runs, or "all the branches", collect every run (`artemis discovery list --project <id> --all`, then the collector per run) and compare versions across them.

- **Each run has its own baseline measurement,** and the same code can measure differently on different days. Never rank raw values across runs. Compare each version against its own run's baseline (`pctBetter`, `timesBetter`).
- **Look for a built-in control first.** A reference measured in the same benchmark process (cuBLAS next to a Triton kernel, a reference implementation next to the candidate) cancels machine drift: rank by candidate ÷ reference. The collector finds these pairs (`references`) and gives each version `vsReference`. Check it works: the baseline's ratio should agree across runs. Say that the ratio is the report's analysis, not an Artemis score.
- **Colour follows the run,** in date order, one categorical hue each, labelled in a legend and in the figures.
- **Account for every run,** including the ones that produced nothing: all versions failed to run, still in setup, cancelled. A table of runs with what happened is usually a figure in its own right.
- Flag versions measured once, and versions that failed their correctness check, in the ranking itself (faded bars, a label), not only in the table.

## 7. Sparse states

- **Baseline only:** provenance, progress, the baseline number, and "No version has been measured yet". No arrow, no figures.
- **Nothing beat the baseline:** the title says so. Keep the forest (it shows how close each came) and lead the findings with why, from the experiment conclusions.
- **One measurement per version:** no test, no intervals, no strip plot: `baselineBest` with `bars`, the baseline against each version, noted "1 run each, not confirmed".
- **Several target metrics:** one headline and one ranked figure per metric, no combined winner.

## Fallback HTML

If the host has no native surface, write one self-contained `.html` file (inline CSS and JS, no npm) outside the repository unless the user asks to keep it, with the same anatomy.

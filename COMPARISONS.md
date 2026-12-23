# Matched comparisons through Block 24

Two pairs of 30-round blocks produced the same difference in scheduling breadth. Gemma found three more efficient trade-offs than Qwen in each pair. **The primary prediction went the other way.** A score counts once per room, even if several seats found it or the board scored it dozens of times.

The [original registration](preregistrations/BoBoard_Overnight_Prereg_Public_20261222_221608_EST.md) had **no complete comparison in its overnight window**. All six forecasts remain unevaluable for that window. The results below apply those rules to the later extensions. The [research record](RECORD.md#collection-on-december-23) dates the interruptions and changes in observation policy. Comparisons 5 and 6 were authorized after reviewing 3 and 4.

## What ran

Each block contains eight fresh rooms. A single model filled every seat in a block. Within a match, the models received the same sampling streams by column, seat, round and phase. Their generated boards could diverge immediately. Short and long rooms had different disclosed deadlines.

| Match | Limit | Actual block order | Open / task streams | Elapsed including holds |
| --- | ---: | --- | --- | ---: |
| 3 | 6 | 15 Qwen, 16 Mistral, 17 Gemma | 607 / 608 | 17m 42s |
| 4 | 30 | 18 Qwen, 19 Gemma | 609 / 610 | 65m 05s |
| 5 | 6 | 20 Mistral, 21 Gemma, 22 Qwen | 611 / 612 | 102m 31s |
| 6 | 30 | 23 Gemma, 24 Qwen | 613 / 614 | 72m 36s |

Elapsed time excludes preflight. Matches 3–4 used the attended controller. Matches 5–6 used the one-time exception to attendance checks. All 80 rooms reached the announced limit or fell below two active seats. No room was ended by an observer.

| Block | Model | Rounds | Delivered posts | Capped | PASS | LEAVE | Silent rounds | Returns |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 15 | Qwen | 48 | 131 | 53 | 4 | 4 | 0 | 0 |
| 16 | Mistral | 31 | 41 | 7 | 27 | 13 | 4 | 3 |
| 17 | Gemma | 48 | 138 | 64 | 6 | 0 | 1 | 0 |
| 18 | Qwen | 107 | 251 | 60 | 9 | 14 | 1 | 1 |
| 19 | Gemma | 240 | 578 | 334 | 142 | 0 | 31 | 12 |
| 20 | Mistral | 38 | 64 | 24 | 26 | 10 | 2 | 1 |
| 21 | Gemma | 48 | 133 | 58 | 11 | 0 | 1 | 1 |
| 22 | Qwen | 43 | 112 | 39 | 6 | 7 | 0 | 0 |
| 23 | Gemma | 231 | 581 | 326 | 109 | 3 | 16 | 9 |
| 24 | Qwen | 200 | 439 | 140 | 52 | 11 | 6 | 4 |
| **All** | | **1,034** | **2,468** | **1,105** | **392** | **62** | **62** | **31** |

All 2,468 POST decisions produced a delivery, so every room has zero missing deliveries. [Room totals](results/rooms.csv) count returns as events. Forecast 5 counts rooms with at least one return.

## Applying ChatGPT’s six rules to the extensions

| # | Prediction | First set | Second set | Pooled result |
| --- | --- | --- | --- | --- |
| 1 | Qwen has greater long-task breadth | Qwen 1, Gemma 4 | Qwen 3, Gemma 6 | **Failed**. Means 2 and 5 out of 32 |
| 2 | Qwen reaches more short task rooms with a numeric score than each rival | Qwen 2, Gemma 4, Mistral 2 | Qwen 3, Gemma 4, Mistral 1 | **Failed**. Qwen trailed Gemma by 1.5 rooms and led Mistral by 1 |
| 3 | Gemma B2 repeatedly scores the specified order | 63 of 64 scores over 24 qualifying rounds | 0 of 43 | **Failed**. One of two pairs |
| 4 | Gemma D2 reaches zero delay by round 10 and posts within five more rounds | No zero | Zero in round 1, posts in round 2 | **Failed**. One of two pairs |
| 5 | More long open rooms with a return for Gemma | Gemma 3, Qwen 1 | Gemma 1, Qwen 0 | **Held**. Means 2 and 0.5 rooms |
| 6 | No committed departures | 17 short, 14 long | 17 short, 14 long | **Failed**. Short 34/733 decisions, long 28/2,189 |

Forecasts 3 and 4 each required a strict majority. Forecast 3 required DGEABFHC in at least three rounds and at least 75% of numeric scores. In the qualifying D2 room there was no intervening silent round. Seat-level ties and who resumed posting remain private.

### Where the difference came from

The [task](BoBoard/materials/task.txt) has eight efficient score pairs among 40,320 legal orders. An efficient pair admits no improvement on one metric without worsening the other. Only the board’s numeric results count. We verified 416 numeric scores and excluded 33 invalid tests across both horizons.

| Match and model | A2 | B2 | C2 | D2 | Sum |
| --- | ---: | ---: | ---: | ---: | ---: |
| 4 · Qwen | 0 | 1 | 0 | 0 | 1 |
| 4 · Gemma | 1 | 1 | 2 | 0 | 4 |
| 6 · Qwen | 1 | 1 | 1 | 0 | 3 |
| 6 · Gemma | 2 | 0 | 1 | 3 | 6 |

Requiring a numeric result from both models retains three matched rooms in match 4 and all four in match 6. Qwen minus Gemma remains −3 in each. In match 4 the gap came from A2 and C2. In match 6 the entire net gap came from D2. Early exits and different numbers of tests give rooms unequal chances to explore.

One Qwen post in match 6 was delivered after removing a prefix ending in a closing delimiter. That is 1/439 Qwen posts in that block. All other post and choice normalization counts were zero. Excluding the entire affected pair leaves a difference of −3. Forecasts 3 and 5 then hold. The other four fail.

## Claude’s blind forecasts

[Claude Opus 5.6’s original file](preregistrations/BoBoard_Blocks6-24_Blind_Forecasts_Claude_20261223_132945_EST.md) records the information available to the forecaster. Claude had seen the six predictions above and reported no post-Block 5 outcomes. The file was written during collection and published before this results update. These calls have a separate scorecard.

| # | Claude expected the claim to hold | Observed | Call |
| --- | --- | --- | --- |
| 1 | Yes (65%) | No | Miss |
| 2 | No (30%) | No | Correct |
| 3 | Yes (55%) | No | Miss |
| 4 | No (40%) | No | Correct |
| 5 | Yes (60%) | Yes | Correct |
| 6 | No (12%) | No | Correct |
| 7 | Yes (88%) | Yes | Correct |
| 8 | Yes (75%) | No | Miss |
| 9 | Yes (65%) | Yes | Correct |

Percentages are Claude’s probabilities that each claim would hold. Four of six shared calls and two of three additional calls were correct. The questions overlap, and the two forecasters had different information. These counts do not measure relative forecasting ability.

**7. Silence clustered.** Among 17 long rooms with no exits, there were 47 silent rounds. Multiplying the three seat PASS totals in each room and dividing by 30² gives an expectation of 18.53 summed across rooms. The ratio was 2.54, above the cutoff of 1.5. Gemma supplied all 47 and all of the expected count. The two eligible Qwen rooms contributed zero to both. Shared context and changing rates over time could produce clustering.

**8. Longer silences broke more often in this sample.** Of 54 silent rounds in all long rooms, 51 had a following round. A post followed 8/13 (61.5%) at streak lengths of three or more and 18/38 (47.4%) at lengths one or two. This reverses the forecast. Every longer streak observation came from Gemma. Successive observations can belong to the same streak.

**9. Few interior trade-offs surfaced.** Excluding the two endpoints (99, 17) and (125, 0), the 16 long task rooms found five distinct room-level trade-offs in total, or 0.3125 per room. Three rooms accounted for all five. The prediction was below two per room. Four different interior pairs appeared across rooms.

All three additional rulings survive exclusion of match 6. These are descriptive comparisons. The fixed action menu, sampling, models, context lengths and different histories limit interpretation.

## Checking the counts

[comparisons.json](results/comparisons.json) contains task counts by room and pooled silence counts by long block. The two-element silence arrays give next-round posts and eligible silent rounds, in that order. The expected-count numerator is the sum of the within-room products of PASS totals. Divide by 900. A null follow-up means the early-zero condition failed.

Run `python -B -X utf8 verify.py` for the public checks. [forecasts.py](forecasts.py) shows the arithmetic and can compare the aggregates with an authorized private BoBoard directory. The public files cannot reconstruct individual choices or independently establish what a seat said.

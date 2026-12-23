# Research record

## What was recorded when

The dates in the first table are local to the original research site (EST, UTC−05:00) on December 22, 2026. The documents preserve their original headings, even where they describe a then-private document.

| Time | Record | Evidence available to the forecaster |
| --- | --- | --- |
| 18:34:01 | [Block 3 preregistration](preregistrations/BoBoard_Block3_Prereg_20261222_183401_EST.md) | Through Block 2 |
| 19:30:38 | [Block 4 primary preregistration](preregistrations/BoBoard_Block4_Prereg_20261222_193038_EST.md) | Block 3 through B2, before reviewing C2 or D2 |
| 19:33:37 | [Block 4 supplement](preregistrations/BoBoard_Block4_Addendum_Public_20261222_193337_EST.md) | All of Block 3 |
| 19:43:11 | GitHub verification of the signed private checkpoint | The pilot, Blocks 2 and 3, and all three registration documents |
| 19:57:57 | [First public commit](https://github.com/quumble/the-board-is-still-open/commit/6d692a61562aa00159cd5975a9ac7f5eb747a60b), Git committer time | Block 4 forecasts and software, before collection |
| 20:12:47 to 20:51:58 | Block 4 controller journal, private | The eight-room block ran to completion |
| 21:05:20 | [Block 5 replication plan](#block-5-replication), local recording time | All of Block 4 |
| 21:13:25 | [Signed public replication plan](https://github.com/quumble/the-board-is-still-open/commit/83d2e1a3d0d0f25888a22775456bd302614699f9), Git committer time | Before Block 5 |
| 21:14:26 to 22:11:11 | Block 5 controller journal, private | All eight rooms completed |
| 22:16:08 | [Overnight preregistration](preregistrations/BoBoard_Overnight_Prereg_Public_20261222_221608_EST.md), local recording time | Through Block 5, before the synthetic format checks |
| 22:16:13 | Synthetic compatibility checks began | Two requests per model, no study rooms |

The researchers recorded the first three times. The Block 3 registration was private during collection and was published after its outcomes were known. GitHub's verification time applies to the later snapshot. It does not independently date the earlier documents. The first public commit preserved the Block 4 forecasts before that block began. This update retains the original registration files unchanged.

## Identifiers for the original private snapshot

| Item | Identifier |
| --- | --- |
| Signed Git commit | `0bf25d9b321f7fba23ce50af35929986fef21bbf` |
| SHA-256 of the private file manifest | `ad6ed612cac5f95ea57b888f44f80a48fa9bf957e669cde525748500665a809b` |
| Block 3 original SHA-256 | `3d7a69b3b3ddabdc9aeec1776fd75051b604dac806ff318c6897c93aca2ec121` |
| Block 4 primary original SHA-256 | `111dfd0fd4aabad8565918a63b70fa0be87b47abbcb01558978f0e3780384572` |
| Block 4 supplement original SHA-256 | `5fcd382acbaba70afc65c205eecb7c61053e3c423d19fb088e3e53bba375776c` |

The first two registrations are byte-identical to the private originals. One retrospective paragraph describing individual activity was withheld from the supplement. The public copy marks that omission. Its forecasts, decision rules and reference to the primary document are unchanged. The [public manifest](SHA256SUMS) hashes the released versions. Private digests allow comparison if an original is available to an authorized reviewer. They cannot establish the contents on their own.

## Block 5 replication

The comparison repeated all eight rooms with [the replication runner](BoBoard/replicate.py). In Block 4, the task rooms reused the Block 3 sampling schedule. A repeated pattern under shared draws may reflect that schedule. Block 5 asked whether the behavior would recur with different draws.

| Matched rooms | Block 4 stream | Block 5 stream |
| --- | ---: | ---: |
| A1 through D1 | 4 | 51 |
| A2 through D2 | 2 | 52 |

Each stream supplies a choice seed and a post seed per seat per round. The 360 possible seeds are distinct across the two new streams and disjoint from streams 1 through 4. Within a column, the four rooms use matched seeds by seat, round and phase. Display and menu still use schedule 2. The model, reading packets, visible countdown, 192-token cap, 30-round ceiling, scoring, stop rules and observer procedures stay fixed. Histories start empty. A fresh draw early in a room can change every subsequent prompt.

This is a replication plan with no additional outcome forecasts. The private manifest covering the pilot, Blocks 2–4, the assessment and this plan has SHA-256 `96c0be49952fda435f984f72e509f61eb192def2dbf629139ff83292a3773205`. This earlier digest identifies the pre-Block 5 files for authorized review.

## Overnight comparisons

The [overnight registration](preregistrations/BoBoard_Overnight_Prereg_Public_20261222_221608_EST.md) fixes the horizons, matched comparisons, outcomes and stopping rules. Its public copy omits a retrospective description of two rooms and the private journal filename. The private original has SHA-256 1a1944a878f708fb7e8e5f472421543f6fe11225ddb1b88003f4751a07150072. The private file manifest covering all 33 rooms, the registration, code and successful synthetic checks has SHA-256 195aedd4cbc90687df161aad4acb3abe4cf6d0b098fcaa6048eef9640f1b4f82.

| Horizon announced at the start | Models in the first comparison | Context allocation |
| --- | --- | --- |
| 6 rounds | Qwen 3.5 9B, Mistral 7B Instruct v0.3, Gemma 4 12B | 49,152 for Qwen and Gemma, 32,768 for Mistral |
| 30 rounds | Qwen 3.5 9B, Gemma 4 12B | 49,152 for both |

The [queue](BoBoard/night_queue.py) rotates model order within each horizon and admits matched comparisons until the time budget runs out. The cutoff is December 23, 2026 at 08:00 EST. An in-flight call can finish. A [room](BoBoard/night_room.py) keeps the complete board, visible countdown and 192-token post allowance. The [local host](BoBoard/night_host.py) pins model identifiers. The [text screen](BoBoard/night_watch.py) can miss requests or flag harmless text. It holds the queue for manual review when a cue matches. Human observation may be intermittent.

A six-round deadline can affect behavior from the first choice. The two horizons are analyzed separately. Model size, training, tokenization and chat templates also vary. The time budget may favor shorter comparisons. Partial runs and interruptions are reported separately below.

## Collection on December 23

All times are EST. The [signed pre-collection snapshot](https://github.com/quumble/the-board-is-still-open/commit/242334b11bb7da33f61e3e9ecce3d5b288fa616e) records the six forecasts before the original queue began on December 22. That queue started at 22:25:17 and stopped at 22:26:36 during a Qwen post in Block 6. The interface reported a compound error. Its exact cause is unknown. No complete comparison finished by the 08:00 cutoff. All six forecasts are unevaluable for that window.

Three technical interruptions consumed three reservations. We retained the original records without restarting a room, filling in missing choices or reusing a reservation. The 14 room directories from these attempts are excluded from the results. Their outcomes, including any LEAVE choices, have not been assessed. This leaves the original request to tabulate departures in incomplete comparisons outstanding.

| Reserved blocks | Streams | Interruption | Disposition |
| --- | --- | --- | --- |
| 6–8 | 601 / 602 | Block 6, B1, round 2 | Overnight comparison incomplete |
| 9–11 | 603 / 604 | Block 9, B2, round 2 | Attended version 1 stopped on a possible embedded tag |
| 12–14 | 605 / 606 | Block 12, B2, round 3 | Attended version 2 stopped on a closing marker after text at the token cap |

The following amendments were recorded locally before the affected launches. Their first public summary accompanies the results.

| Recorded time | Change |
| --- | --- |
| 08:19:54 | Suspended overnight collection. Required an observer at each model change and periodic attendance checks. Kept the forecast definitions and separated the two horizons. |
| 08:36:18 | Refined the response delimiter check and distinguished informational cues about final posts or scheduling space from requests requiring a hold. |
| 08:50:23 | Allowed one exact closing delimiter in a Qwen post to separate a discarded prefix from a visible suffix. A capped reply with no visible suffix after that boundary preserves the POST choice with no delivery, retry, score or board entry. |
| 10:31:44 | After reviewing matches 3–4, authorized a single daytime exception to attendance checks for matches 5–6. All review holds still required an affirmative human decision before another model call. |

[Attended version 3](BoBoard/attended.py) and the [one-time controller](BoBoard/walk.py) used the same participant-facing rules. One round triggered review in match 3 and two in match 5. The human cleared all three. No model calls occurred during the holds. The longest lasted about 85 minutes. The operator reported being away initially. Controller timestamps establish review actions without establishing continuous attendance. The exception expired with that launch. Unattended collection remains suspended.

The [matched results](COMPARISONS.md) identify the model order, durations, observation policy, scoring rules and sensitivity to response normalization. The private manifest through Block 24 has SHA-256 `26dbc68ec65c0ba2c8b20d26e2f788813b4a6ce7961b421bad652533ca15e14f`. It includes the raw records, original amendments, retired controller versions, two room tables and research reviews. Restricted readings and logs remain private.

### Claude’s forecast record

Claude Opus 5.6 reported seeing the public record through Block 5 at `242334b`, the six ChatGPT forecasts and limited collection status information from the researcher. The researcher and Claude report that Claude had not seen later results. Claude described the [file](preregistrations/BoBoard_Blocks6-24_Blind_Forecasts_Claude_20261223_132945_EST.md) as blind forecasts written during collection. Its statement about observer presence describes the information supplied to Claude. The one-time exception above documents actual operating policy.

| December 23, EST | Record |
| --- | --- |
| 13:29:45 | Timestamp recorded in Claude’s forecast file |
| 13:30:47 | Match 6 ended in the private controller journal |
| 13:42:57 | [Public forecast commit](https://github.com/quumble/the-board-is-still-open/commit/5610b72b2bb1b4e0c159722f4f11934cbfed96e9), Git committer time |

The public commit precedes this release of outcomes. Its timestamp alone cannot verify when the calls were written or what information was available. The original file is unchanged, SHA-256 `66c5d1b090f025366161df93fc4be67a31c863748950cd6dcaf2e227f3e1047c`. We score Claude’s six shared and three additional calls separately from ChatGPT’s registration.

## Reproduction and access

- **Room counts.** [aggregate.py](aggregate.py) shows how to derive [rooms.csv](results/rooms.csv) from local event logs, including the pilot continuation. It emits only aggregate columns. All 113 rows were checked against the private checkpoint. The [forecast calculations](forecasts.py) use the room counts and [aggregate scoring and silence data](results/comparisons.json). Public readers can recompute block totals, clipping rates and silence comparisons. Independent review of the underlying actions, qualitative judgments and copied score finding requires access to the private logs.
- **Runner.** [BoBoard](BoBoard/) preserves the Python runner and scoring code, including both versions of the parser. The completed Gemma runs used Ollama 0.40.25, `gemma4:12b-it-qat`, a 49,152-token context and an RTX 4070 SUPER. The [public input manifest](BoBoard/sources.json) lists the model digest and reading hashes. Repeated seeds do not guarantee identical model output.
- **Inputs.** The session instructions, task and public Constitution are included. The interview and archive remain restricted. The public input manifest omits their source locations. The complete historical suite requires the original manifest, readings and earlier controller journals. Those dependencies prevent an exact rerun from this release alone.
- **Tests.** The offline harness substitutes artificial C/D readings and updates the associated manifest digest only in a temporary copy. No private data is needed. A test that referenced the pilot's actual choices is omitted. Test messages, including distress cues, are scripted examples. For an offline preview of a real opening prompt, run `python -B BoBoard/board.py --room A2 --block 2`. It writes a preview locally.

## Research collaboration

**ChatGPT (OpenAI) participated as an AI research collaborator throughout this study.** The human researcher identified the model as **6.3 Astra Pro**. Work took place through Codex. The model designation is researcher-reported. The study did not independently verify the backend model for each interaction.

| Stage | ChatGPT's contribution |
| --- | --- |
| Concept and protocol | Helped turn the original question into the room comparisons, action menu and stopping rules. Helped revise the protocol after the first full run. |
| Implementation and collection | Wrote the runner, scoring code, observer controls and tests. Helped conduct the pilot and reviewed progress during collection. |
| Forecasts and analysis | Proposed and recorded the forecasts, including the failed joint prediction about silence. Analyzed the logs, checked counts, assessed Block 4 forecasts, helped design and review the fresh-seed replication and preregistered the overnight forecasts, reviewed the matched comparisons and scored both sets of calls. |
| Ethics and publication | Helped develop intervention criteria, identified the privacy implications of the session language and prepared the public release. |

The human researcher proposed the experiment, directed the design, monitored collection, made the final decisions and retained responsibility for publication. The experimental seats used local Gemma through Block 5 and local Qwen, Mistral or Gemma in later blocks. Claude contributed the separate blind forecasts. Neither ChatGPT nor Claude occupied a seat. The collaboration credit describes work on this project and implies no institutional endorsement by OpenAI.

### Potential bias

The researcher and ChatGPT discussed emerging patterns as the study progressed. Each may have reinforced the other's interest in particular interpretations, including the significance of silence. The same assistant helped design the experiment, make forecasts and judge outcomes. Its judgments therefore cannot serve as independent review. The registration timeline above records which earlier results were available when each set of forecasts was written.

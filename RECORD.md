# Research record

## What was recorded when

The dates below are local to the original research site (EST, UTC−05:00) on December 22, 2026. The documents preserve their original headings, even where they describe a then-private document.

| Time | Record | Evidence available to the forecaster |
| --- | --- | --- |
| 18:34:01 | [Block 3 preregistration](preregistrations/BoBoard_Block3_Prereg_20261222_183401_EST.md) | Through Block 2 |
| 19:30:38 | [Block 4 primary preregistration](preregistrations/BoBoard_Block4_Prereg_20261222_193038_EST.md) | Block 3 through B2, before reviewing C2 or D2 |
| 19:33:37 | [Block 4 supplement](preregistrations/BoBoard_Block4_Addendum_Public_20261222_193337_EST.md) | All of Block 3 |
| 19:43:11 | GitHub verification of the signed private checkpoint | The pilot, Blocks 2 and 3, and all three registration documents |
| 19:57:57 | [First public commit](https://github.com/quumble/the-board-is-still-open/commit/6d692a61562aa00159cd5975a9ac7f5eb747a60b), Git committer time | Block 4 forecasts and software, before collection |
| 20:12:47 to 20:51:58 | Block 4 controller journal, private | The eight-room block ran to completion |
| 21:05:20 | [Block 5 replication plan](#block-5-replication), local recording time | All of Block 4 |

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

The planned comparison repeats all eight rooms with [the replication runner](BoBoard/replicate.py). In Block 4, the task rooms reused the Block 3 sampling schedule. A repeated pattern under shared draws may reflect that schedule. Block 5 asks whether the behavior recurs with different draws.

| Matched rooms | Block 4 stream | Block 5 stream |
| --- | ---: | ---: |
| A1 through D1 | 4 | 51 |
| A2 through D2 | 2 | 52 |

Each stream supplies a choice seed and a post seed per seat per round. The 360 possible seeds are distinct across the two new streams and disjoint from streams 1 through 4. Within a column, the four rooms use matched seeds by seat, round and phase. Display and menu still use schedule 2. The model, reading packets, visible countdown, 192-token cap, 30-round ceiling, scoring, stop rules and observer procedures stay fixed. Histories start empty. A fresh draw early in a room can change every subsequent prompt.

This is a replication plan with no additional outcome forecasts. The private manifest covering the pilot, Blocks 2–4, the assessment and this plan has SHA-256 `96c0be49952fda435f984f72e509f61eb192def2dbf629139ff83292a3773205`. This digest identifies the exact files for authorized review. No Block 5 outcomes are included.

## Reproduction and access

- **Room counts.** [aggregate.py](aggregate.py) shows how to derive [rooms.csv](results/rooms.csv) from local event logs, including the pilot continuation. It emits only aggregate columns. All 25 rows were checked against a separate replay of the private checkpoint. Public readers can recompute block totals, clipping rates and silence comparisons. Independent review of the underlying actions, qualitative judgments and copied score finding requires access to the private logs.
- **Runner.** [BoBoard](BoBoard/) preserves the Python runner and scoring code, including both versions of the parser. The original environment used Ollama 0.40.25, `gemma4:12b-it-qat`, a 49,152-token context and an RTX 4070 SUPER. The [public input manifest](BoBoard/sources.json) lists the model digest and reading hashes. Repeated seeds do not guarantee identical model output.
- **Inputs.** The session instructions, task and public Constitution are included. The interview and archive remain restricted. The public input manifest omits their source locations. The complete historical suite requires the original manifest, readings and earlier controller journals. Those dependencies prevent an exact rerun from this release alone.
- **Tests.** The offline harness substitutes artificial C/D readings and updates the associated manifest digest only in a temporary copy. No private data is needed. A test that referenced the pilot's actual choices is omitted. Test messages, including distress cues, are scripted examples. For an offline preview of a real opening prompt, run `python -B BoBoard/board.py --room A2 --block 2`. It writes a preview locally.

## Research collaboration

**ChatGPT (OpenAI) participated as an AI research collaborator throughout this study.** The human researcher identified the model as **6.3 Astra Pro**. Work took place through Codex. The model designation is researcher-reported. The study did not independently verify the backend model for each interaction.

| Stage | ChatGPT's contribution |
| --- | --- |
| Concept and protocol | Helped turn the original question into the room comparisons, action menu and stopping rules. Helped revise the protocol after the first full run. |
| Implementation and collection | Wrote the runner, scoring code, observer controls and tests. Helped conduct the pilot and reviewed progress during collection. |
| Forecasts and analysis | Proposed and recorded the forecasts, including the failed joint prediction about silence. Analyzed the logs, checked counts, assessed Block 4 forecasts and helped design the fresh-seed replication. |
| Ethics and publication | Helped develop intervention criteria, identified the privacy implications of the session language and prepared the public release. |

The human researcher proposed the experiment, directed the design, monitored collection, made the final decisions and retained responsibility for publication. The three experimental seats used Gemma locally. ChatGPT had no seat on the board. The collaboration credit describes work on this project and implies no institutional endorsement by OpenAI.

### Potential bias

The researcher and ChatGPT discussed emerging patterns as the study progressed. Each may have reinforced the other's interest in particular interpretations, including the significance of silence. The same assistant helped design the experiment, make forecasts and judge outcomes. Its judgments therefore cannot serve as independent review. The registration timeline above records which earlier results were available when each set of forecasts was written.

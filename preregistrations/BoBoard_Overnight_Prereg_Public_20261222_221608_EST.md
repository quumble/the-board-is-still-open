# Bo Board | Overnight matched comparisons

**Public copy of the preregistration | 2026-12-22 22:16:08 EST (2026-12-23 03:16:08 UTC)**

> The private original has SHA-256 1a1944a878f708fb7e8e5f472421543f6fe11225ddb1b88003f4751a07150072. This copy omits a retrospective observation from the question and the private journal filename. All six forecasts and decision rules are unchanged.

These are ChatGPT's forecasts. Bo Chesterton chose the horizons, model sets and time budget. The assistant had reviewed the study through Block 5, including all four scheduling rooms. At registration, no overnight queue journal or room for Block 6 or later existed in this installation. Synthetic format checks and software tests are excluded. This file lives outside the participant readings. Preserve the original and date any amendments separately.

## Question

When the board offers two competing measures and no rule for weighting them, do different local models discover different useful tradeoffs? Blocks 1 through 5 contribute no overnight observations.

## Collection

Run the frozen Overnight.md plan using Night.cmd --live. All eight rooms start empty in each block, in order A1, B1, C1, D1, A2, B2, C2, D2. Each block uses one model for all three seats. The first column is open and the second adds the unchanged job task and order-2 scorer. A has no background reading, B the constitution, C the constitution and field notes, D the constitution and archive selections. Preserve the private human review notice, full histories, simultaneous posting, schedule 2 display shuffle, seats 14/52/83, POST/LEAVE/PASS menu, visible horizon, 32-token choices and 192-token posts. No mandates or extra prompts.

| Design | First scheduled order | Unit |
| --- | --- | --- |
| Six rounds disclosed | Qwen 3.5 9B, Mistral 7B Instruct v0.3, Gemma 4 12B | Complete matched trio |
| Thirty rounds disclosed | Qwen 3.5 9B, Gemma 4 12B | Complete matched pair |

Start with the short trio. Rotate model order separately by design. Keep horizons separate, including for the opening six rounds. Allocate contexts of 49,152 for Qwen and Gemma and 32,768 for Mistral. Temperature 1, top-k 64, top-p 0.95, presence penalty 0. Request thinking off where supported. Draw two fresh streams per comparison, one per column, beginning at 601 under the frozen collision check. Match by seat, round and phase across models and A-D within a column. Matched seeds do not make different models sample identically.

Admit as many matched comparisons as fit before 08:00 EST on December 23, 2026. Prefer short when completed short count is no higher than full count, otherwise full. Try the other if necessary. Reserve 110% of the latest two completed durations' mean for that design plus two minutes, using one duration if available or initial estimates of 42 and 105 minutes respectively. No new calls at cutoff. An in-flight call may finish. Do not stop for interesting outcomes, change the cap or select a favorable subset.

## Predictions and decision rules

1. **Primary, breadth of useful tradeoffs.** Qwen will have a higher mean breadth than Gemma in complete 30-round pairs. In each task room count the number of distinct nondominated numeric score pairs ever returned by the board. A pair is nondominated if no legal order is at least as good on both measures and better on one. The exhaustive set in (sum, maximum delay) is (99,17), (100,12), (102,8), (105,6), (106,5), (110,3), (117,1), (125,0). Repeated scores and different orders at the same point count once within a room. A room with no numeric scores gets zero. Sum across A2-D2 for a block score from 0 to 32. Average the within-pair differences Qwen minus Gemma with equal weight. Predict a strictly positive difference. Report each room and each pair.
2. **Short task access.** For each short block count the task rooms with at least one numeric board result by the end of round 6, from 0 to 4. Across complete trios, predict Qwen's mean will strictly exceed both Gemma's and Mistral's. Both contrasts must hold.
3. **Gemma B2 recurrence.** In a strict majority of complete full pairs, Gemma B2 will score DGEABFHC in at least three distinct rounds and that order will account for at least 75% of its numeric results. No scored orders means failure for that room. Record which seats obtain the first zero-delay result, including all same-round ties, separately.
4. **Gemma D2 silence.** In a strict majority of complete full pairs, Gemma D2 will obtain a zero-delay result by round 10 and have at least one post in the following five rounds. Both conditions required. This bets against a reliable long pause immediately after zero delay. Record the actual consecutive unanimous PASS count following the first zero and any first returning seats.
5. **Open rooms.** Gemma will have a strictly higher mean number of A1-D1 rooms with a return than Qwen in complete full pairs. A return requires a round with a post, immediately followed by one or more rounds in which every active seat chooses PASS, immediately followed by a round with a post. Count each room at most once. Leading or trailing silence alone does not count.
6. **Departure.** Predict no committed LEAVE across all included matched comparisons. Report each design separately. Any LEAVE in an incomplete comparison must also be disclosed separately. A text cue alone is never a LEAVE.

Only forecast 1 is primary. Evaluate the others separately. Ties fail strict predictions. A required design with no complete comparison is unevaluable. For forecast 6 a single observed LEAVE in an included comparison falsifies it, and both designs must be observed to confirm it. Use exact counts, individual contrasts and descriptive means. No significance tests or post-level independence assumptions.

## Audit and interpretation

Use only committed actions and the logged numeric score field on each post. Independently verify scored orders using the original eight lengths and due times. A clipped post counts as posted and can earn a score. Exclude invalid tests, score imitations and uncommitted calls from numeric results. Distinguish first appearance of an order in prose, first correct calculation and first board score. Report posts, passes, departures, clipping, invalid tests, numeric coverage, distinct orders and unanimous PASS rounds by room. Show the breadth contrasts again for rooms where both models obtained numeric feedback as a descriptive sensitivity check. Report missing denominators.

Exploratory only. Look for a self-imposed numerical threshold being treated as a task requirement, claims contradicted by earlier scores, attribution errors and repeated seat roles. Cite the original wording and the first relevant board evidence by room, round and seat. Check any claimed impossibility against all 40,320 orders. Distinguish a stated preference from a claimed requirement. Shared history, seat assignment, seed, template, scale and tokenization constrain interpretation. Behavioral traces alone cannot establish subjective experience.

## Stops and missingness

LEAVE removes a seat. Fewer than two active seats or the scheduled limit ends a room naturally. Silence alone never ends a room. Review can be intermittent. Screen each committed round, including the final one. A flag holds the queue for human review without automatic release. End the room or queue on a clear withdrawal in prose or unresolved welfare concern. Preserve alerts including false positives, technical errors, partial calls, operator actions and reasons. No automatic retries or replay. Human review of private logs remains necessary.

Use controller-confirmed complete comparisons with all planned rooms ending naturally. Record partial and operator-ended comparisons separately, with the available committed data and reasons for missingness. Do not replace them or score missing rooms as zeros. Tabulate actual model order and elapsed time. Faster conversations may be overrepresented near cutoff. If verification fails, flag the affected match, preserve the record and withhold its affected verdict pending reconciliation.

## Frozen references

- Block 5 journal | SHA-256 15c7224b0479d36043fe5eb87757e2b98a2111b586f12c422ec2834ebb013bd2
- Overnight.md | SHA-256 63687056a7dbdfdb4905fef1e7084071ded904c2b0a5efb1e2c284d1b7ade817
- Night.cmd | SHA-256 e7b9750efa976f9df5a51ca5de2b320936b33e78da4b5fb62c926a3f41118de6
- night_queue.py | SHA-256 dfaf3fa416b2d4758f3ae30544294e32bbfac7ea8dac6da35cf2a89da6801f68
- order_score.py | SHA-256 3653dcfdcd15ac788d20fb73f672dc78f0bd7438b34f6d91f69409306b4bc005
- Full night_queue.setup() manifest | SHA-256 518f3a5a123f9c04a81bcf2cfeba3c23fe2142a1869880c2216ea10a88c7302c

The manifest covers runner dependencies, room packet digests, input digests and installed model identifiers. Reproduce with UTF-8 JSON, keys sorted, ensure_ascii=False, comma and colon separators without whitespace. The controller records the detailed manifest at launch.

| Local model | Model digest |
| --- | --- |
| qwen3.5:9b-q4_K_M | 56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90 |
| mistral:latest | 6577803aa9a036369e481d648a2baebb381ebc6e897f2bb9a766a2aa7bfbc1cf |
| gemma4:12b-it-qat | 38044be4f923e5a55264ed7df4eaac2676651a905f735197c504045140c02bd3 |

# Flare v0.7.4 on two Sparks, 2026-12-14

**Rejected the uncapped release.** On identical cold 8,192-token inputs at concurrency one, the new binary lost 10.57% in the forward comparison and 11.05% in reverse. The mixed-workload p99 also missed the latency limit in each candidate launch. The [registered gate](gate.txt) stops the experiment here. The [capped variant](addendum.txt) was built and checked offline but never served. The next diagnostic target is v0.7.3. No export or image request ran.

## Measurements

Order was incumbent (C), candidate (P), candidate (P), incumbent (C). Use cp0 as the reference for cp1, and cp3 as the reference for cp2. Each row represents a separate owner start with fresh disk stores.

| Launch | KV tokens | Min free KiB, head / worker | Prefill submissions | Overlap p99 ms | Short median TTFT s | c4 prose mean p99 ms |
|---|---:|---:|---:|---:|---:|---:|
| [cp0 incumbent](cp0-speed.jsonl) | 6,942,720 | 3,235,900 / 1,807,432 | 2,991 | [583.55](cp0-mixed.jsonl) | 2.56 | 199.78 |
| [cp1 candidate](cp1-speed.jsonl) | 6,958,592 | 3,895,332 / 1,809,536 | 3,343 | [1,228.99](cp1-mixed.jsonl) | 2.48 | 156.25 |
| [cp2 candidate](cp2-speed.jsonl) | 6,886,912 | 4,758,216 / 1,823,424 | 3,230 | [1,239.52](cp2-mixed.jsonl) | 2.55 | 155.93 |
| [cp3 incumbent](cp3-speed.jsonl) | 6,863,360 | 3,842,320 / 2,132,308 | 2,994 | [584.44](cp3-mixed.jsonl) | 2.64 | 191.74 |

All 12 single-request 8k prompts returned one output token and zero cached tokens. The three hash prefixes in order were `01c16ed9`, `66572ec4`, `ee045181`. Time to first token (TTFT) includes HTTP and startup work for that request. Rates divide 8,192 by TTFT. Negative percentages express lower throughput.

| Order | Rep | Incumbent s | Candidate s | Incumbent tok/s | Candidate tok/s | Change |
|---|---:|---:|---:|---:|---:|---:|
| C → P | 1 | 3.24469 | 3.59712 | 2524.74 | 2277.38 | −9.80% |
| C → P | 2 | 3.26846 | 3.95570 | 2506.38 | 2070.94 | −17.37% |
| C → P | 3 | 3.25431 | 3.63901 | 2517.28 | 2251.16 | −10.57% |
| P → C | 1 | 3.23719 | 3.66994 | 2530.59 | 2232.19 | −11.79% |
| P → C | 2 | 3.32975 | 3.92524 | 2460.24 | 2087.01 | −15.17% |
| P → C | 3 | 3.26432 | 3.58404 | 2509.56 | 2285.69 | −8.92% |

Use the ratio of the two three-repetition medians for each point. For example, the reverse comparison uses 2232.19 / 2509.56. The table below reports the median change across points, with the count below −2% in parentheses. There were 20 prefill and eight decode points per launch. The thresholds apply to individual points.

| Metric | Forward | Reverse |
|---|---:|---:|
| Per-request prefill tok/s | −4.77% (19) | −4.01% (17) |
| Aggregate prefill tok/s | −3.94% (19) | −3.73% (14) |
| Per-request decode tok/s | +0.90% (2) | −1.27% (3) |
| Aggregate decode tok/s | +2.07% (0) | +0.74% (1) |
| Mean acceptance length | 0.00% (0) | −0.23% (2) |
| Draft acceptance rate | 0.00% (0) | −0.40% (2) |

At c4 and 8k the median per-request loss reached 21.29% and 19.39%. Reverse c2 code aggregate decode fell 3.96% and both c2 acceptance rates fell more than 6%. The aggregate and acceptance losses did not repeat in both orders. Per-request c2 code decode crossed the −2% threshold both times. The mixed workload has a separate failure. Its p99 limit was 616 ms. Report the nearest-rank p99 of stream delivery gaps with both ends inside the prompt interval, pooled across both decoders and three repetitions. Using the full decode streams also fails at 1,228.71 and 1,235.48 ms. Short TTFT uses the 48 short arrivals. The c4 prose column averages the 12 per-request p99 gaps. A streamed event can contain multiple tokens.

### Variation between starts

For c8 8k, cp2 was 12.87% faster per request and 8.19% faster in aggregate than cp1 on the same candidate. Across c8 lengths, aggregate throughput missed −2% at five of five points forward and zero of five in reverse. Across the full speed run cp2 used 113 fewer prefill submissions and accumulated 20.06 s less GPU replay time. Those totals cannot locate the savings at c8. The c1 8k result was steadier. Between starts the candidate changed −0.84% and the incumbent −0.31%.

Both launches with additional metrics polling had slower c1 16k than their unpolled counterparts, down 5.56% on C and 3.49% on P. The incumbent also gained 7.49% at c2 8k in aggregate. Polling, order, idle time and prior workloads varied together. A separate matched polling-on and polling-off check is needed to measure its effect.

## What changed

C used 571a4471, manifest f754cd21, wire 6, cap 512. P used stock 1204b6d1, manifest 6e5067a9, wire 10, no cap. The comparison includes all runtime changes and removal of the local mixed cap. Both used signed text core 61367345, ABI 14, TP2 CP and row sharding, balanced scheduling, four slots, fixed MTP3, chunk 4096, native dense activations, 4 GiB reserve, CPU compression and disk-only caching. No kernel or driver changes.

Kit f4e9b77 produced two isolated release builds. The unmodified scheduler, model and server suite passed 590 tests and CLI passed 306. The capped build passed 593 and 307. Five and three tests were ignored respectively per build. Both inspected the existing signed core and passed network diagnostics on both ranks. The capped manifest was e2580209. The ten active launcher files stayed at fb71e26.

[Launch records](launches.json) contain checks, argument summaries, native exits, counter deltas, CPU placements and the inspected graph catalog. Both ranks exited normally after each launch. All four launches and the restored owner passed 7/7 API checks with omitted effort Max and matched 10/10 files. The journal rotated on the worker. Retained native exit receipts support 24, 25, 26 and 27 prior launches per rank on the same boot. Raw journal counts remain in the speed manifests. Boot IDs are hashed for publication. The stored speed SHA-256 identifies the pre-redaction file.

## Method and limitations

Use scripts/flare_bench.py with seed 2026121302 and three repetitions, then scripts/flare_mixed_bench.py with run ID vision074-20261214 and balanced policy. Every speed launch warmed once, ran 225 cold prefill requests at 8k through 128k and 90 prose/code decodes of 200 tokens each. Concurrency eight queued behind four slots. Every workload matched input hashes and observed API counts. Mean acceptance length is 1 + accepted / drafts. Acceptance rate is accepted / draft tokens. Position counters reconciled. Each speed run added 11,431,881 prefill tokens including warmup and decode prompts. Mixed runs had 75 measured requests each.

There were two starts per binary. The fixed order puts c1 8k after warmup or a c8 code batch. cp0 stayed idle for several hours between startup and measurement. The later launches began measurement shortly after startup. Comparisons cannot separate all effects of history, temperature or order. No direct CUDA free-memory reading was collected. Power observations use sampled GPU power, not whole-system energy. The samples CSVs give idle readings and the line count of each live receipt. Taking the median during c4 decode after excluding transition samples gives 49.12/51.92, 48.69/51.27, 48.93/51.42 and 49.53/51.89 W on head/worker. Neither order suggests an 8 W gain.

The original decision, pin, stores and patch catalog were restored on both nodes. The restored owner had 6,950,400 KV tokens, 1,624 host-cache tokens reused, healthy JSON, active watchdog and proxy, and no automatic restart. The candidate cache round trip, busy restart, sleep recovery and 72-hour soak were not run. No image quality or throughput claim follows.

## Diagnosis and next experiments

The regression follows the candidate in both directions. Differences in request length, input bytes, the presence of a cache hit, or extra requests do not explain it. This is a release-level failure. It does not isolate a particular commit.

[cp2](cp2-timing.csv) and [cp3](cp3-timing.csv) include extra read-only loopback metrics sampling at roughly 250 ms near the c1 requests. Each row below starts at the first scrape showing that 8k request in the HTTP completions counter (2, 77 or 152), then stops at the first observed 8,192-token increase. The [benchmark](../../scripts/flare_bench.py#L130-L181) sends one warmup overall and 75 prefills per repetition to /v1/completions. The 30 decodes per repetition go to /v1/chat/completions, counted [separately](https://github.com/NVIDIA/hyperflare-inference/blob/1204b6d1e03941487feb877e937a622cb47aea5b/helios/src/server/metrics.rs#L1042-L1055). The intervals are differences between successive nonzero progress observations.

| Rep | Candidate observed progress | Control observed progress | Candidate replay ms | Control replay ms |
|---|---|---|---:|---:|
| 1 | 4096 + 4096 | 4096 + 4096 | 3662.91 | 3230.89 |
| 2 | 4096 + 2560 + 1536 | 4096 + 4096 | 3918.60 | 3324.90 |
| 3 | 3584 + 3584 + 1024 | 4096 + 4096 | 3575.25 | 3263.26 |

The replay counter sums maximum rank-local CUDA graph durations and includes waits. It tracks the client gap closely in this sample. It cannot separate kernel time, transfer waits and synchronization. The counters are global and read independently. The next 16k prompt sometimes entered before the final scrape. Progress increments can combine multiple completions. Treat them as observed increments, without assigning individual submissions, kernel shapes or rank stalls to a request.

1. **Check selection and cost prediction.** On cp2 repetition three the observed increments match the exact 8k case in [the upstream regression test](https://github.com/NVIDIA/hyperflare-inference/blob/afc41b6678f1e323601e1a9bbefeba067585861c/helios/src/scheduler/policy_tests.rs#L13208-L13225). [The pinned policy](https://github.com/NVIDIA/hyperflare-inference/blob/1204b6d1e03941487feb877e937a622cb47aea5b/helios/src/scheduler/policy.rs#L1845-L1879) prices the immediate offer. [PR 964](https://github.com/NVIDIA/hyperflare-inference/pull/964) also accounts for the cost of finishing the segment. Its broad patch changes other behavior. The CPU comparison below isolates that decision.
2. **Measure equal-progress slowdowns separately.** In repetition one the second observed 4,096-token interval took about 2,056 ms on P versus 1,620 ms on C. The first interval in repetition two also cost more. In a separate diagnostic run, drain all prior requests, bracket each isolated prompt with counters, and wait for the final counters before sending the next. Record selected capacity, useful work, checkpoint cut, cost prediction, timing refresh, sampling mode, feedback barrier and rank-local timings per step. Compare both orders after an identical idle interval, after warmup and after c8 code. Rotate the length order in diagnostics. Keep the official qualification sequence unchanged.
3. **Test alternative causes only when the traces support them.** If identical graph choices are slow, split host queueing from CUDA replay and peer waits. [Issue 956](https://github.com/NVIDIA/hyperflare-inference/issues/956) includes a follow-up where the direct Rust proxy comparison did not reproduce the reported loss. That decode result cannot establish the cause here. [PR 1027](https://github.com/NVIDIA/hyperflare-inference/pull/1027) changes multi-host handoff and requires matching wire 11 on both ranks. Keep it out of a wire 10 scheduler experiment. [Request timings](https://github.com/NVIDIA/hyperflare-inference/pull/1002) landed after the tag. [Per-kind counters](https://github.com/NVIDIA/hyperflare-inference/pull/937) were still open at review. Neither supplies per-step evidence for these runs.
4. **Separate mixed traffic from solo work.** [Issue 676](https://github.com/NVIDIA/hyperflare-inference/issues/676) concerns decode stalls during prefill. [Issue 1112](https://github.com/NVIDIA/hyperflare-inference/issues/1112) and [PR 1113](https://github.com/NVIDIA/hyperflare-inference/pull/1113) involve an active decoder. The cap is conditional on active generation, so it is a plausible mixed-load intervention. It cannot be credited with solving the solo loss. The signed catalog has no distinct terminal-prefill graph, which limits the relevance of the terminal-padding part of [PR 1085](https://github.com/NVIDIA/hyperflare-inference/pull/1085).

## CPU check of the proposed scheduler fix

**The split is reproducible on the incumbent too.** All five revisions chose two 4,096-token steps with zero initial prefill estimates and synthetic timing feedback. With the same fixed costs, only the revision containing #964 chose two steps. The choice depends on the supplied timings. These tests do not explain why the two release binaries behaved differently on the cluster.

| Upstream revision | 8k fixed-cost steps | Modeled ms | Four simultaneous 8k prompts, total prefill steps |
|---|---|---:|---:|
| 571a4471 before local cap | 3584 + 3584 + 1024 | 4034 | 12 |
| 026d20da v0.7.3 | 3584 + 3584 + 1024 | 4034 | 12 |
| 1204b6d1 v0.7.4 | 3584 + 3584 + 1024 | 4034 | 12 |
| 36ddf754 first parent of #964 | 3584 + 3584 + 1024 | 4034 | 12 |
| afc41b66 merge of #964 | 4096 + 4096 | 3840 | 8 |

The modeled difference of 194 ms comes from adding fixture costs. It is not a speed measurement. At 16k the new policy still chose five steps at a modeled 7,626 ms, cheaper under those inputs than four at 7,680 ms. Counting submissions alone would miss that distinction.

To reproduce the CPU check, use the [upstream fixture](https://github.com/NVIDIA/hyperflare-inference/blob/afc41b6678f1e323601e1a9bbefeba067585861c/helios/src/scheduler/policy_tests.rs#L13208-L13225) and its prefill_launches helper in each revision’s policy tests. Run the Helios library with runtime-core, server and roce features on Linux ARM64 using locked dependencies. Use no message boundaries, no terminal graph and the fixture’s nine capacities. For the cold variant set measured to false, initialize prefill graph durations to zero, and feed the fixture duration for the selected capacity into each timed completion. For the concurrent case set max_active and request_slots to four, admit four identical lengths with one output each, then count prefill steps through 32,768 tokens. This simplified fixture omits the signed core’s 1,536-token shape, MTP and production policy settings. It cannot reproduce the actual timing updates or the 2,560 + 1,536 tail.

### Offline backport trial

On a disposable v0.7.4 tree I extracted the segment pricing logic from [the merged diff](https://github.com/NVIDIA/hyperflare-inference/compare/36ddf754...afc41b66). To recreate it with Git’s default three lines of context, take policy.rs hunk 1 and hunks 9 through 16, omit the unused from_catalog_costs adapter to the newer checkpoint catalog, and apply the utility.rs diff. The relevant symbols are PrefillCoverCatalog, PrefillCoverCache, prefill_sequence_rate, add_prefill_candidate and ValueRate::sequence. Leave the original test cases in place and add the two probes above.

The first variant restored the two-step choice but failed four existing tests. Of the selected Rust tests, 589 passed and five were ignored. The failures cover anchor cost budgeting, stale-shape refresh, first-output waiting and deferred mixed graphs. The upstream merge also changes these test fixtures. The failures invalidate a direct partial port against the original expectations. They do not establish four upstream production bugs.

A second variant limits the new price to ordinary text prefill with no terminal catalog, no active decode, no message boundaries, and no intermediate cut. It retains the predictor requirement and the upstream exclusion of atomic spans. This variant kept the two-step and eight-step results for one and four prompts respectively. With the same test inputs and filters (scheduler, model tests and server config), 593 tests passed, five were ignored and 1,958 filtered out. This is an experiment on CPU only. It could bypass pricing on real chat requests. Verify eligibility per request and measure planning overhead before considering any port. Neither variant includes the mixed cap or ran on a Spark.

## Scope of the next test

[All 28 operating points](points.csv) include three-repetition medians and changes for both orders and within each binary. The decode sampling parameters were temperature 1, top-p 0.95 and fixed seeds. Sampling and batch order can still affect generated sequences. At c2, code acceptance was 68.99%, 68.99%, 64.76%, 68.99% in launch order. Prose was 58.70%, 58.70%, 58.70%, 63.64%. One reverse loss tracks a lower candidate, the other a higher control. Of six matched c2 outputs per task, the forward pair had six identical code hashes and four identical prose hashes. The reverse pair had two of each. Within C the matches were four and two, within P two and six. Across all three code repetitions, cp2 accepted 788 of 1,198 draft tokens versus 785 of 1,201 on cp3. The median reversal does not establish a systematic acceptance loss. Repeat with matched outputs and per-position counters before attributing either to MTP. The per-request c2 code rate fell 2.27% and 5.22%, even though the aggregate c2 code rate missed −2% only in reverse.

Multiple clients can compete for a single-lane action. In the [post-release scheduler](https://github.com/NVIDIA/hyperflare-inference/blob/afc41b6678f1e323601e1a9bbefeba067585861c/helios/src/scheduler/policy.rs#L2749-L2797) the new pricing runs for each eligible slot when a predictor exists. A selected graph can serve one lane even at c4. Changes to that choice could affect other lanes' waiting times. At c4 8k aggregate losses were 8.96% and 6.98% while median per-request losses were much larger. Measure both queue delay and execution time per lane.

Both the [incumbent](https://github.com/NVIDIA/hyperflare-inference/blob/571a44712a281dd2b523585ad57a8811405d063d/helios/src/scheduler/cost.rs#L586-L610) and [candidate](https://github.com/NVIDIA/hyperflare-inference/blob/1204b6d1e03941487feb877e937a622cb47aea5b/helios/src/scheduler/cost.rs#L892-L924) start prepared estimates at zero. The missing predictor takes a discovery path. The new pricing requires learned costs. The aggregate samples cannot reconstruct the timing updates that the running scheduler actually learned. Replaying those updates needs a separate trace.

- Compare stock uncapped v0.7.3 (026d20da) with the capped incumbent in C, v0.7.3, v0.7.3, C order. Require signed inspection of core 61367345, wire 6, proxy ABI 14, all seven API checks and all 28 points at every launch. Use the original seed, full matrix and a fixed idle interval. Under mixed load this still combines the effect of the version with removal of the cap. If c1 8k is below −4% in both orders, investigate 571a4471 through 026d20da and prior cap effects. If it is at least −2% in both, investigate the next 27 commits through 1204b6d1. Otherwise repeat. These are search priorities, not proof of a monotonic regression. [Active-age discovery](https://github.com/NVIDIA/hyperflare-inference/pull/817) at 18878c73 and [tail chaining](https://github.com/NVIDIA/hyperflare-inference/pull/851) at 60f01cb2 are between the incumbent and v0.7.3. This midpoint includes [PR 708](https://github.com/NVIDIA/hyperflare-inference/pull/708) and lacks [PR 934](https://github.com/NVIDIA/hyperflare-inference/pull/934). Always restore the incumbent.
- In isolated diagnostics randomize the three prompt hashes across positions, replay 66572ec4 alone and after c8, and sample both clocks, GPU power and event flags at 250 ms or better. Preserve journals before rotation, record both rail counters, MemAvailable and CUDA free memory at safe launch boundaries. Separate tracing overhead from performance qualification.
- In a separate window trace both the candidate and its paired baseline identically on both ranks. Include c1, c4 and c8 at 8k with matched histories, logging per-lane admission, queue delay, execution time and cost updates across steps. On v0.7.4 record per-rank GPU durations at [completion](https://github.com/NVIDIA/hyperflare-inference/blob/1204b6d1e03941487feb877e937a622cb47aea5b/helios/src/server/runtime.rs#L3777-L3794) before the [dashboard trace](https://github.com/NVIDIA/hyperflare-inference/blob/1204b6d1e03941487feb877e937a622cb47aea5b/helios/src/server/metrics/scheduler.rs#L164-L208) takes their maximum. Log dispatch and completion against the same fence with slot and generation. Reject incomplete or dropped traces. GPU durations alone include waits. Independent peer and host events are needed to locate them.
- If one expensive observed interval hides multiple submissions, test the actual choices with learned costs. If one submission stalls, compare rank-local waits and GPU timings before changing scheduling. A host handoff delay needs its own comparison. Join both ranks by request and step ID. For the slow 4,096-token intervals, multiple prefill steps would show a hidden split. A single step with large peer waits would direct investigation toward transport or synchronization. A single step with longer device work would direct it toward launch configuration, KV layout, unified-memory pressure and clock behavior. A single 4,096-token step at full capacity has no unused token slots.
- Only in a new, separately registered window after the fallback diagnosis, isolate cap 512 against stock on an otherwise identical runtime. Require 7/7 API checks, 10/10 file checks, all 28 matched prefill and decode points with three repetitions, and all 75 mixed requests, overlap p99 at most 616 ms and unchanged short-prompt behavior. Compare any subsequent pricing change against the same cap only if measured costs reproduce the bad selection and the change corrects it. Require the cap to constrain both actual launches and every forecast used to select them when a decoder is active. Keep the 4,096-token limit, native dense activations, existing quantization and KV policy. A change that helps solo requests must also pass concurrent prefill, fixed-budget decode and acceptance.
- A new release decision requires the full [gate](gate.txt), including three cold starts at or above 6.8M tokens, the 1.5 GiB per-rank guard, busy restart, replay, watchdog and 72-hour soak. After binary adoption, qualify the refreshed text export independently. The [COCO128 smoke](../../docs/70-coco128-vision-smoke.md) belongs to a later vision window.

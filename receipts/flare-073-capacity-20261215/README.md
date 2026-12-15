# Capacity check before the v0.7.3 comparison

**Stopped on the incumbent.** Both fresh-store control launches missed the [6,800,000-token minimum](gate.txt). No v0.7.3 process served a request. No benchmark, export or live image test ran. The [previous v0.7.4 rejection](../flare-074-abba-20261214/README.md) stands. The [upstream review](upstream.md) identifies tests that could separate scheduler choices from transport waits.

## What ran

Kit 2a51860 built upstream 026d20da on the idle head. The selected Helios tests passed 557 with five ignored, and the CLI tests passed 272 with three ignored. Both hosts verified identical artifact digests, the signed text core and 24 command options, and passed network diagnostics. The artifact remained staged separately from the incumbent.

Every serving start below used the incumbent f754cd21, cap 512, text core 61367345, TP2 with four slots, MTP3, balanced scheduling, chunk 4096 and a 4 GiB reserve. Both original disk stores were set aside while stopped. Each control got an empty directory. Rollback put the original stores back. No audio, watermark, driver or kernel changes.

| Start in order | KV tokens | Margin to floor | API |
| --- | ---: | ---: | ---: |
| Post-build, excluded from timing | 6,823,424 | +23,424 | 7/7 |
| First control | 6,791,680 | −8,320 | 7/7 |
| First restoration | 6,815,744 | +15,744 | 7/7 |
| Second control | 6,783,488 | −16,512 | 7/7 |
| Second restoration | 6,783,488 | −16,512 | 7/7 |

[Startup records](startup.json) give the owner snapshots, measured pools, API checks and prelaunch probes. Each page holds 512 tokens. Both control starts and both restorations matched the incumbent binary and argv on each rank. Retained exit records counted 30 and 32 prior launches per host. Worker journal rotation left fewer start messages.

The first control stopped because the measurement script read the wrong field for omitted reasoning. The API returned Max with 15 matching tokens. The capacity miss was independently visible in the owner receipt. The corrected verifier checked the named test and its nested omitted-effort result. It accepted the original and reordered receipts and rejected five negative cases. The [second attempt](addendum.txt) passed this check and stopped at the pool threshold.

## What this establishes

A 20-second delay after the probes and a second memory check did not recover the capacity margin. The worker had 119,291,328 KiB available in the first control snapshot and 119,241,964 KiB in the second. The post-build start had less available memory than either control and a larger pool. Those snapshots alone cannot predict the allocation.

Before the second attempt the worker user WirePlumber process had 469,292 KiB of anonymous resident memory. The [December 13 intervention](../flare-idle-worker-20261213/README.md) recovered headroom on one occasion. We did not isolate its effect on KV capacity. Do not automate a service restart or lower the threshold based on these observations. Requalify the control with sustained worker headroom before starting the four-launch comparison.

Both ranks exited cleanly at every switch. The restored service passed seven API checks, reused 1,624 host-cache tokens, matched all ten runtime files and reported healthy with the watchdog and proxy active. The final allocation still misses the comparison floor.

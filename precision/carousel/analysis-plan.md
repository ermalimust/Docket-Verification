# Comparing two persistent proposal omissions

This is a separate experiment. It has no rows in the original set of 114 trials, the four Work/Flat omission runs or the high-load Work/RR comparison.

## Design fixed before the regional runs

Use three new matched triples at each of 128 and 512 requests per second. Each of the six permutations of Stock (P), Carousel (C) and Work (T) occurs once across the two rates. At each rate each rule runs once in each position. Alternate the rates by group. The precise order and the file hashes are recorded in protocol.json. Capture one attempt per cell. Retain any failures and distinguish them from empty or censored windows. The number of triples to run can be limited by the remaining monetary or lease budget, never by an effect size.

Each triple shares a fresh fixed genesis, seven one-vote validators, host placement, the issuing key's public half and the identical ordered stream of signed synthetic requests. Start over from genesis for each rule. The two lowest addresses in the fixed address order withhold proposals for every height 21 through 40, including retries, while still signing votes. All jobs name the first address. There are no real validator identities. Work uses the original seven-round omission plan. Flag any round beyond that coverage. Inspect the records of silent proposals and the votes from both designated members, independent of the eventual block author.

Use the same four validator hosts and separate client host. Map validator slot i to worker (i modulo 4), with slots numbered from zero. The highest address is the ingress. Rotate the second omitted rank across slots 1, 2 and 3 within each rate. Placement and the signing keys are shared only within a triple. Controls keep the unmodified application used by Stock. Carousel changes leader selection on Stock. Both controls use the same loopback proposal gate. Docket uses its own work-checking application, in-process gate and signing guard.

## Outcomes

Measure twenty commits starting at the ingress read of block 20 and ending at its read of block 40. Report wall time, blocks per second, skipped rounds and delayed heights. Count omissions and distinct disagreements separately. A missing proposal, local disagreement and a later decision can overlap. A later decision round is not proof of an omission. Compare the masks of the last two distinct authors and the signers of the certified parent for every Carousel decision. Include missing records explicitly.

For comparable offered work, use the full 144-second injection for the deadline and latency comparison. The client begins after the first six commits and follows up for at most 25 seconds. Count scheduled requests, successful submissions and reads. The deadline fraction uses all scheduled requests, including unsent and unread requests, and runs from scheduled release. The p99 runs from actual dispatch to the first read of the containing block for observed requests, using the ceiling rank. Also preserve the height-defined interval and the 32 seconds from the block-20 read. These intervals overlap. Requests are assigned by scheduled release time. Mark an interval ending after injection as partly loaded. If block 40 was outside follow-up, leave that period rate unavailable. Do not replace a missing read time with a later diagnostic timestamp.

Show every triple and use per-rate medians and paired differences as descriptive summaries. Do not pool within-run requests as independent replicates. The earlier Work/Flat comparison holds the engine and checks fixed. It is the control for the weight effect. The new comparison evaluates the three deployed configurations on the same faults and inputs. Neither the cryptographic work of the applications nor the position of the test gates is identical across all three.


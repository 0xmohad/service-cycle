# ServiceCycle

ServiceCycle is an experimental standalone GenLayer Intelligent Contract for tracking recurring maintenance tasks against a user-supplied meter. It combines a consensus-based reading of a service report with deterministic meter and scheduling rules.

For example, a workshop can record that a vacuum filter should be replaced every 100 operating hours. A report saying the filter was only cleaned should not advance the service schedule. A report describing a completed replacement can advance the schedule if the validators agree. If the recorded meter is 120, the next due reading becomes 220.

ServiceCycle interprets the owner's report. It does not verify that maintenance actually occurred, authenticate a meter reading, or certify that equipment is safe to use.

## How it works

1. A caller creates a cycle with an equipment name, a maintenance task, an interval, a last-service reading, and a current reading. The caller becomes the owner. A deployment can hold multiple independent cycles.
2. The owner can update the current reading, which must increase and stay within the contract's meter limit. The next due reading is `last_service_meter + interval`; `due` is true when the current reading reaches or exceeds it.
3. The owner submits a report at the current reading. Only one report can be pending per cycle. The meter is frozen while the report is pending, so the report remains bound to its submission reading.
4. The owner calls `assess_report`. The semantic result is `COMPLETED`, `NOT_COMPLETED`, or `UNCLEAR`. A completed result advances the last-service reading to the report's reading and computes a new due reading. The other results leave the schedule unchanged.
5. The owner can cancel a pending report. Completed, not completed, unclear, and cancelled reports stay in the cycle's history. A settled report cannot be reassessed in place. A new report can be submitted if the rules permit it.

Early service is allowed. The current meter must exceed the last-service reading before a report can be submitted. The same trimmed report text cannot be submitted again at the same reading, even if it was cancelled. This does not prevent reworded reports or distinguish two real-world service events. Each cycle accepts at most 30 reports, including cancelled reports.

## Consensus

`assess_report` uses `gl.vm.run_nondet_unsafe`. The leader assesses the equipment, task, and report, and proposes a result plus an exact quote from the report. Each validator checks the leader's response and quote, independently runs the same assessment, and compares its own result with the leader's result. Different valid quotes are allowed when the result agrees. The schedule is updated only after the nondeterministic call returns an accepted result.

The code checks that a quote is an 8 to 300 character substring of the report. This does not prove that the quotation supports the classification or that the report is true. A malformed response raises an error; disagreement may prevent the assessment from being committed. Model errors, misleading reports, and prompt injection remain possible even when validators agree.

## Interface

| Method | Purpose |
| --- | --- |
| `create_cycle(key, equipment, task, interval, last_service_meter, current_meter)` | Create a cycle and make the caller its owner. |
| `update_meter(cycle_id, meter)` | Owner advances the current reading when no report is pending. |
| `submit_report(cycle_id, report)` | Owner creates one pending report at the current reading. |
| `assess_report(cycle_id)` | Owner requests an independent validator assessment of the pending report. |
| `cancel_report(cycle_id)` | Owner cancels a pending report without changing the service schedule. |
| `get_cycle(cycle_id)` | Return the cycle, derived `due` flag, and report history as JSON. |
| `get_cycle_by_key(owner, key)` | Return the cycle ID for an owner and key. |
| `get_count()` | Return the number of created cycles. |

Cycle IDs are strings. Keys are unique per owner within one deployment. A deployment supports at most 1,000 cycles. After trimming, keys are 1 to 64 characters, equipment names are 3 to 100, tasks are 12 to 400, and reports are 12 to 1,200. The interval is an integer from 1 to 1,000,000; meter readings are nonnegative integers up to 1,000,000,000.

The due reading can exceed the maximum permitted meter reading. In that edge case, the contract cannot record a meter high enough to reach the due reading. The contract does not support meter resets or rollovers; a new cycle would be needed.

## Studio evidence

- Contract: [`0xD87AF1a0E7e500D85c2b3bd6B0E0659109D8a4Aa`](https://explorer-studio.genlayer.com/address/0xD87AF1a0E7e500D85c2b3bd6B0E0659109D8a4Aa)
- [Deployment](https://explorer-studio.genlayer.com/tx/0xb5c390974cff43551e91dcea4161c5b34c52dc89e2b061fdfb8ebdd2d4ea9874)
- [Create cycle 0](https://explorer-studio.genlayer.com/tx/0xd49d2ae48b468142c44e2f38658dc4ece184650d6ddc6b6afe1b6eb6558d1184)
- [Submit cleaning report](https://explorer-studio.genlayer.com/tx/0xbdaa834cf9a3009bcb0318963849dfb478c2700375bd2424b1d0f08ef4941599)
- [Assess cleaning report](https://explorer-studio.genlayer.com/tx/0xbd88e1c61fd85659d55fd2e9f6ecb8575b0609656c5b8d0287ec34c48f96f545), returned `NOT_COMPLETED`
- [Submit replacement report](https://explorer-studio.genlayer.com/tx/0xddf39553634472e160b3c3b908d4a52aad17c2adf8ca05e5c67dd04bc50c25dc)
- [Assess replacement report](https://explorer-studio.genlayer.com/tx/0x1d9662261579c97da6e3e3aee2c7224dc3163ce1ab506c5815e8c4f65d49a910), returned `COMPLETED`

All listed transactions finalized with accepted consensus and successful execution in Normal mode with five initial validators. Studio reads reported by the operator showed the due reading remained 100 after the first assessment, then became 220 after the second. The test used one wallet and synthetic reports; no real vacuum or maintenance was verified. The deployment receipt shows the contract source in its input, but exact byte equality between the deployed source and this repository has not been independently verified.

## Local tests

The following checks passed with Python 3.13, `genvm-linter` 0.11.0, `genlayer-test` 0.29.2, and a cached SDK v0.2.16 bundle:

```sh
python -m pip install genvm-linter==0.11.0 genlayer-test==0.29.2 pytest
python -m py_compile contracts/service_cycle.py tests/test_direct.py
genvm-lint check contracts/service_cycle.py
genvm-lint typecheck contracts/service_cycle.py
python -m pytest -q tests/test_direct.py
```

The suite contains 34 Direct Mode cases covering schedule changes, pending reports, meter boundaries, permissions, malformed model responses, and validator replay with disagreement. LLM responses are mocked. These tests do not reproduce a distributed network, prove real-world maintenance, or measure live model accuracy. A fresh environment may need a working SDK download or a compatible cache.

## Limitations

- The equipment, task, readings, and reports are supplied by the owner. A completed assessment means the report was interpreted as describing completion, not that the work actually happened.
- There is no sensor integration, maintenance notification, timer, payment, arbitration, or independent inspection.
- The owner can submit reworded reports. Exact-text duplicate checks do not establish event uniqueness or prevent attempts to obtain a different model result.
- Agreement does not guarantee correct interpretation. The contract is experimental and unaudited, and should not be used as a safety certification or a substitute for professional maintenance procedures.
- Contract data can be public and durable. Do not submit secrets, personal data, or confidential maintenance records. Depending on the network, model processing may involve external services.

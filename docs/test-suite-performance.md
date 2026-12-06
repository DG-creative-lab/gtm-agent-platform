# Earlier test-suite cost assessment

The November assessment at baseline `137db62` is retained in
[the accepted historical revision](https://github.com/DG-creative-lab/gtm-agent-platform/blob/c86359c49b1df8355bc2212e3bffe8d7c6d5c3ff/docs/test-suite-performance.md).
It records the original profiling, coverage obligations and proposed optimization
order. Its stale shard weights, Python matrix and pending-work list are not the
current CI contract.

Use [CI gate audit](ci-gate-audit.md) for current checks and cost discipline, and
[CI performance](ci-performance.md) for subsequent measurements, fixture
isolation and completed optimizations. The original report and its evidence
remain recoverable; no behavioral test is removed by this consolidation.

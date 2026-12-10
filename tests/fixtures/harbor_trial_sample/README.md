Real Harbor 0.28.0 job output, captured on 2026-12-10 by running the `oracle` agent on
`tasks/smoke-java-maven` (`harbor run -c job.yaml`, one trial). Used to test output
normalisation (FR-RUN-3) and status mapping. Absolute host paths in the JSON files are left as
captured; tests must not depend on them. Real agents additionally write `agent/trajectory.json`
(ATIF); the oracle does not.

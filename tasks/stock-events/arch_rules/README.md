# arch_rules (Java / ArchUnit)

Generic rules that the `arch_rules` evaluator injects into a *scratch copy* of the agent's workspace
(`src/test/java/harnesstester/archrules/`), together with the `archunit-junit5` test dependency.
It runs them with `mvn test -Dtest='harnesstester.archrules.*Test' -Dsurefire.failIfNoSpecifiedTests=false`.
Each `@ArchTest` field is one rule and one metric (1 = violated). Verified against the reference
solution (all pass) and against planted violations (stdout and java.io in a `domain` package both fail).

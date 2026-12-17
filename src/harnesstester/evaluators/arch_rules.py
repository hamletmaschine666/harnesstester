"""``arch_rules``: rule-based architecture checks (FR-EV-RULES-1).

java-maven (ArchUnit): the rule classes from the task's ``arch_rules/`` folder (or the
``rules`` setting) are copied into a scratch copy of the workspace under
``src/test/java/harnesstester/archrules/``, the ``archunit-junit5`` test dependency is added to
the copy's ``pom.xml``, and only those tests run. Each ``@ArchTest`` becomes a score
``arch_rule.<name>`` (1 = violated) with the offending classes as evidence, plus
``arch_violations_total``. Other profiles are skipped until M2.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from harnesstester.config.paths import ExistingPath
from harnesstester.containers import ContainerSpec, Mount, copy_workspace
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.base import Evaluator, TrialContext
from harnesstester.evaluators.registry import register
from harnesstester.parsers.xml import load as load_xml
from harnesstester.profiles.models import ToolchainProfile

POM_NS = "http://maven.apache.org/POM/4.0.0"
RULES_PACKAGE = "harnesstester.archrules"
ARCHUNIT = ("com.tngtech.archunit", "archunit-junit5", "1.4.1")
WORKDIR = "/work"
DEFAULT_CMD = [
    "mvn",
    "-B",
    "test",
    f"-Dtest={RULES_PACKAGE}.*Test",
    "-Dsurefire.failIfNoSpecifiedTests=false",
    "-DfailIfNoTests=false",
    "-Djacoco.skip=true",
]
TOTAL = "arch_violations_total"
_VIOLATED = re.compile(r"was violated \((\d+) times?\)")
_CLASS = re.compile(r"\b(?:Class|Method|Constructor|Field) <([\w.$]+?)(?:\.[\w$<>]+\(.*?\))?>")
_LOCATION = re.compile(r"\((\w+\.java):(\d+)\)")


class ArchRulesSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rules: ExistingPath | None = None
    """Rules folder; default <task>/arch_rules/."""
    tool: str | None = None
    cmd: list[str] = Field(default_factory=list)
    """Command that runs the rules; default for archunit: mvn test on the rule classes only."""
    image: str = ""
    """Defaults to the profile's eval_image."""
    timeout_minutes: PositiveInt = 20


def add_archunit_dependency(pom: Path) -> None:
    """Add the ArchUnit test dependency to a (scratch) pom.xml, in place."""
    ET.register_namespace("", POM_NS)
    ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")
    tree = SafeET.parse(pom)
    root = tree.getroot()
    if root is None:
        raise ValueError("pom.xml is empty")
    ns = POM_NS if root.tag.startswith(f"{{{POM_NS}}}") else ""

    def q(tag: str) -> str:
        return f"{{{ns}}}{tag}" if ns else tag

    deps = root.find(q("dependencies"))
    if deps is None:
        deps = ET.SubElement(root, q("dependencies"))
    for existing in deps.findall(q("dependency")):
        if existing.findtext(q("artifactId")) == ARCHUNIT[1]:
            return
    dep = ET.SubElement(deps, q("dependency"))
    for tag, text in zip(("groupId", "artifactId", "version"), ARCHUNIT, strict=True):
        ET.SubElement(dep, q(tag)).text = text
    ET.SubElement(dep, q("scope")).text = "test"
    tree.write(pom, encoding="utf-8", xml_declaration=True)


def parse_rule_reports(paths: list[Path]) -> list[tuple[str, int, list[str]]]:
    """(rule name, violation count, evidence) per test case of the rule classes."""
    rules: list[tuple[str, int, list[str]]] = []
    for path in paths:
        for case in load_xml(path).iter("testcase"):
            name = case.get("name") or "rule"
            problem = case.find("failure")
            if problem is None:
                problem = case.find("error")
            if problem is None:
                rules.append((name, 0, []))
                continue
            # the message holds the violations; the element text is mostly a stack trace
            text = problem.get("message") or problem.text or ""
            m = _VIOLATED.search(text)
            count = int(m.group(1)) if m else 1
            evidence = list(dict.fromkeys(_CLASS.findall(text)))
            evidence += [f"{f}:{n}" for f, n in dict.fromkeys(_LOCATION.findall(text))]
            rules.append((name, count, evidence[:50]))
    return rules


@register
class ArchRulesEvaluator(Evaluator):
    type = "arch_rules"
    version = "1.0.0"
    settings_model = ArchRulesSettings

    @classmethod
    def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
        out: dict[str, Any] = {"image": profile.eval_image}
        if profile.arch_rules is not None:
            out |= {"tool": profile.arch_rules.tool, "cmd": list(profile.arch_rules.cmd)}
        return out

    def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
        assert isinstance(settings, ArchRulesSettings)
        if settings.tool != "archunit":
            return [self._skip(ctx, f"not supported for profile '{ctx.profile.name}' until M2")]
        rules_dir = settings.rules or ctx.task_dir / "arch_rules"
        rule_files = sorted(rules_dir.glob("*.java")) if rules_dir.is_dir() else []
        if not rule_files:
            return [self._skip(ctx, f"no ArchUnit rule classes in {rules_dir}")]
        scratch = copy_workspace(ctx.workspace, ctx.scratch_dir)
        try:
            return self._evaluate(ctx, settings, scratch, rule_files)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    def _evaluate(
        self, ctx: TrialContext, s: ArchRulesSettings, scratch: Path, rule_files: list[Path]
    ) -> list[Score]:
        pom = scratch / "pom.xml"
        if not pom.is_file():
            raise RuntimeError("the workspace has no pom.xml")
        target = scratch / "src" / "test" / "java" / Path(*RULES_PACKAGE.split("."))
        target.mkdir(parents=True, exist_ok=True)
        for f in rule_files:
            shutil.copy(f, target / f.name)
        add_archunit_dependency(pom)
        result = ctx.containers.run(
            ContainerSpec(
                image=s.image,
                cmd=s.cmd or DEFAULT_CMD,
                mounts=[Mount(str(scratch), WORKDIR), *ctx.cache_mounts()],
                workdir=WORKDIR,
                timeout_s=s.timeout_minutes * 60,
            )
        )
        ctx.write_artifact("build.log", result.output)
        result.raise_for_docker()
        report_dir = scratch / "target" / "surefire-reports"
        rules = parse_rule_reports(sorted(report_dir.glob(f"TEST-{RULES_PACKAGE}.*.xml")))
        if not rules:
            why = "timed out" if result.timed_out else f"exit code {result.exit_code}"
            raise RuntimeError(
                f"the rules did not run ({why}); see artifacts/{self.name}/build.log"
            )
        scores = [
            self.score(
                ctx,
                f"arch_rule.{name}",
                value=1.0 if count else 0.0,
                label=f"{count} violations" if count else None,
                evidence=evidence,
            )
            for name, count, evidence in rules
        ]
        scores.append(self.score(ctx, TOTAL, value=float(sum(c for _, c, _ in rules))))
        return scores

    def _skip(self, ctx: TrialContext, why: str) -> Score:
        return self.status_score(ctx.trial_id, ScoreStatus.SKIPPED, why, metric=TOTAL)


import re


def analyze_failure(
    failed_tests,
    failure_text,
    changed_files,
    source_files,
):
    """Generate an evidence-based, deterministic root-cause analysis."""

    failed_tests = failed_tests or []
    changed_files = changed_files or []
    source_files = source_files or {}
    failure_text = failure_text or ""

    root_cause = (
        "A CI test failed, but the available evidence "
        "was insufficient to determine the exact cause."
    )
    confidence = 0.35
    evidence = []
    suggested_fix = (
        "Inspect the failed assertion and changed source files "
        "to identify the faulty logic."
    )
    affected_file = None

    if failed_tests:
        evidence.append(
            "Failed tests: " + ", ".join(failed_tests)
        )

    for filename in changed_files:
        if filename in source_files:
            evidence.append(
                f"Changed source file retrieved: {filename}"
            )

    for filename, content in source_files.items():
        if not isinstance(content, str):
            continue

        for line_number, line in enumerate(
            content.splitlines(),
            start=1,
        ):
            assignment = re.search(
                r"^\s*(\w+)\s*=\s*(.+)$",
                line,
            )

            if not assignment:
                continue

            variable = assignment.group(1)
            expression = assignment.group(2)

            percentage_context = bool(
                re.search(
                    r"discount|percent|percentage",
                    f"{variable} {expression} {filename}",
                    re.IGNORECASE,
                )
            )

            wrong_denominator = bool(
                re.search(
                    r"/\s*\(?\s*10(?:\.0+)?\s*\)?\b",
                    expression,
                )
            )

            failure_mentions_percentage = bool(
                re.search(
                    r"discount|percent|percentage",
                    failure_text + " " + " ".join(failed_tests),
                    re.IGNORECASE,
                )
            )

            if (
                percentage_context
                and wrong_denominator
                and failure_mentions_percentage
            ):
                affected_file = filename

                root_cause = (
                    f"The percentage calculation in {filename} "
                    "divides by 10 instead of 100. This makes "
                    "the calculated percentage amount ten times "
                    "larger than intended."
                )

                suggested_fix = (
                    f"Change the denominator in the {variable} "
                    "calculation from 10 to 100."
                )

                confidence = 0.96

                evidence.append(
                    f"{filename}, line {line_number}: {line.strip()}"
                )
                break

        if affected_file:
            break

    assertion_match = re.search(
        r"assert\s+(.+?)\s*==\s*(.+)",
        failure_text,
    )

    if assertion_match:
        actual = assertion_match.group(1).strip()
        expected = assertion_match.group(2).strip()

        evidence.append(
            f"Assertion mismatch: actual {actual}; expected {expected}."
        )

    report = [
        "# DevGuardian Root Cause Analysis",
        "",
        "## Root Cause",
        root_cause,
        "",
        "## Confidence",
        f"{confidence:.0%}",
        "",
        "## Failed Tests",
    ]

    report.extend(
        [f"- {test}" for test in failed_tests]
        or ["- No pytest test name was extracted."]
    )

    report.extend(["", "## Evidence"])

    report.extend(
        [f"- {item}" for item in evidence]
        or ["- No supporting evidence was extracted."]
    )

    report.extend([
        "",
        "## Suggested Fix",
        suggested_fix,
        "",
        "## Modified Files",
    ])

    report.extend(
        [f"- {filename}" for filename in changed_files]
        or ["- No changed files identified."]
    )

    return {
        "root_cause": root_cause,
        "confidence": confidence,
        "evidence": evidence,
        "suggested_fix": suggested_fix,
        "affected_file": affected_file,
        "report_markdown": "\n".join(report),
    }

import re


def extract_pytest_failures(log_text: str) -> dict:
    """Extract pytest failure sections, failed tests, and error types."""

    result = {
        "failures": "",
        "summary": "",
        "failed_tests": [],
        "error_types": [],
    }

    if not log_text:
        return result

    # Match pytest section headings regardless of separator length.
    failure_heading = re.search(
        r"(?im)^=+\s*FAILURES\s*=+\s*$",
        log_text,
    )

    summary_heading = re.search(
        r"(?im)^=+\s*short test summary info\s*=+\s*$",
        log_text,
    )

    fail_block = ""
    summary_block = ""

    if failure_heading:
        start = failure_heading.end()

        # Stop the failure section at the summary heading, if present.
        end = (
            summary_heading.start()
            if summary_heading and summary_heading.start() > start
            else len(log_text)
        )

        fail_block = log_text[start:end].strip()

    if summary_heading:
        summary_block = log_text[summary_heading.end():].strip()

    # Search extracted sections and recent log content.
    combined = "\n".join([
        fail_block,
        summary_block,
        log_text[-4000:],
    ])

    failed_tests = re.findall(
        r"\bFAILED\s+([^\s]+)",
        combined,
        re.IGNORECASE,
    )

    error_types = re.findall(
        r"\b([A-Za-z_][A-Za-z0-9_]*(?:Error|Exception))\b",
        combined,
    )

    result["failures"] = fail_block
    result["summary"] = summary_block
    result["failed_tests"] = list(dict.fromkeys(failed_tests))
    result["error_types"] = list(dict.fromkeys(error_types))

    return result

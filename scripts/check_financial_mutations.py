"""Small, reproducible mutation gate; never modify the working repository.

This is a targeted demonstration of test sensitivity, not a full mutation score.
Each controlled defect is applied in an isolated temporary copy and must cause
at least one genuine assertion/test failure in its focused suite.
"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
MUTATIONS = (
    ("half-even tie", "packages/accounting.py", "whole % 2 == 1", "whole % 2 == 0",
     "tests/test_portfolio_accounting.py"),
    ("fee sign", "packages/accounting.py", "cash = balances.cash - direction * gross - config.fee",
     "cash = balances.cash - direction * gross + config.fee", "tests/test_portfolio_accounting.py"),
    ("oversell", "packages/accounting.py", 'if order.side == "sell" and quantity > balances.holdings:',
     'if False and order.side == "sell" and quantity > balances.holdings:', "tests/test_portfolio_accounting.py"),
    ("stop equality", "packages/simulation.py", "if candle.open * multiplier >= threshold:",
     "if candle.open * multiplier > threshold:", "tests/test_stop_orders.py"),
    ("snapshot integrity", "packages/market_data.py", "if self.checksum != snapshot_checksum(content):",
     "if False:", "tests/test_market_gateway.py"),
    ("provider identity", "services/market_gateway/main.py", "(candle.instrument_id, candle.exchange, candle.interval)",
     "(request.instrument_id, candle.exchange, candle.interval)", "tests/test_provider_contract.py"),
    ("unfinished candle", "services/market_gateway/main.py",
     "if candle.retrieved_at.astimezone(UTC) >= candle.market_timestamp.astimezone(UTC) + duration)",
     "if True)", "tests/test_provider_contract.py"),
    ("overlapping schedule", "services/market_gateway/main.py",
     "right.astimezone(UTC) - left.astimezone(UTC) < duration",
     "right.astimezone(UTC) - left.astimezone(UTC) < timedelta(0)", "tests/test_provider_contract.py"),
    ("exchange-local date", "services/market_gateway/main.py",
     "if not request.start <= local_date <= request.end:", "if False:", "tests/test_provider_contract.py"),
    ("blank instrument", "packages/market_data.py", "if not value.strip():", "if False:",
     "tests/test_provider_contract.py"),
    ("strategy allocation cap", "packages/strategy_runner.py",
     "or not 0 <= decision.allocation_percent <= config.allocation_percent",
     "or not 0 <= decision.allocation_percent <= 100", "tests/test_strategies.py"),
)


def run_tests(directory: Path, targets: list[str]) -> tuple[int, int, int]:
    report = directory / "mutation-junit.xml"
    report.unlink(missing_ok=True)
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short",
                             *targets, f"--junitxml={report}"], cwd=directory,
                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                            capture_output=True, text=True, timeout=120, check=False)
    if not report.exists():
        raise RuntimeError(f"Test runner failed without a report: {result.stderr[-1000:]}")
    root = ET.parse(report).getroot()
    failures = sum(int(s.get("failures", "0")) for s in root.findall(".//testsuite"))
    errors = sum(int(s.get("errors", "0")) for s in root.findall(".//testsuite"))
    return result.returncode, failures, errors


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="montroy-mutations-") as tmp:
        directory = Path(tmp)
        for name in ("packages", "services", "tests"):
            shutil.copytree(ROOT / name, directory / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        baseline = run_tests(directory, sorted({m[-1] for m in MUTATIONS}))
        if baseline != (0, 0, 0):
            raise RuntimeError(f"Unmodified baseline did not pass: {baseline}")
        survived = []
        for name, filename, original, changed, test in MUTATIONS:
            path = directory / filename
            source = path.read_text(encoding="utf-8")
            if source.count(original) != 1:
                raise RuntimeError(f"Mutation target changed: {name}; review the probe")
            try:
                path.write_text(source.replace(original, changed), encoding="utf-8")
                code, failures, errors = run_tests(directory, [test])
                if code == 1 and failures > 0 and errors == 0:
                    print(f"KILLED: {name} ({failures} failing tests)", flush=True)
                else:
                    print(f"NOT KILLED: {name} (exit={code}, failures={failures}, errors={errors})", flush=True)
                    survived.append(name)
            finally:
                path.write_text(source, encoding="utf-8")
        print(f"Targeted mutations killed: {len(MUTATIONS)-len(survived)}/{len(MUTATIONS)}")
        return int(bool(survived))


if __name__ == "__main__":
    raise SystemExit(main())

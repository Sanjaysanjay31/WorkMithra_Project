"""Run the isolated Phase 2 checks, or just the search benchmark."""
import argparse
import os
import subprocess
import sys

from start import BACKEND, PYTHON, ROOT, install


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", action="store_true", help="Run only the 48-search performance check")
    parser.add_argument("--scale", action="store_true", help="Run the isolated concurrent search experiment only")
    args = parser.parse_args()
    install()
    env = dict(os.environ, PYTHON_DOTENV_DISABLED="1", EXPO_NO_DOTENV="1",
               RATE_LIMITING="0", BOOKING_OTP_RESEND_COOLDOWN_SECONDS="0", PYTHONUTF8="1")
    for key in tuple(env):
        if key.startswith(("SUPABASE_", "RAZORPAY_", "GEMINI_", "GROQ_", "SARVAM_")) or key in (
                "JWT_SECRET", "BANK_ENCRYPTION_KEY", "DATABASE_URL", "COVERAGE_FILE"):
            del env[key]
    checks = {}

    def check(label, command, cwd=BACKEND):
        print(f"\n--- {label} ---", flush=True)
        checks[label] = subprocess.run(command, cwd=cwd, env=env).returncode

    # Separate pytest invocations keep the benchmark dataset independent of other fixtures.
    pytest = ["-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"]
    if args.scale:
        check("Search scale", [PYTHON, *pytest, "-s", "tests/scale_search.py"])
        return checks["Search scale"]
    check("Search benchmark", [PYTHON, *pytest, "-s", "tests/benchmark_search.py"])
    if not args.benchmark:
        check("Backend tests", [PYTHON, "-m", "coverage", "run", "--branch", "--source=.",
                                "--omit=*/.venv/*,*/tests/*,*/migrations/*", *pytest, "tests"])
        check("Backend coverage", [PYTHON, "-m", "coverage", "report", "--precision=2", "--fail-under=60"])
        check("Frontend tests", ["node", "node_modules/jest/bin/jest", "--runInBand", "--silent",
                                 "--testTimeout=30000", "--coverage", "--coverageReporters=json-summary",
                                 "--coverageReporters=text-summary",
                                 *[f"--collectCoverageFrom={d}/**/*.{{ts,tsx}}" for d in ("app","components","lib")]], ROOT)
        check("TypeScript", ["node", "node_modules/typescript/bin/tsc", "--noEmit"], ROOT)
    for name, code in checks.items():
        print(f"{name}: {'PASS' if code == 0 else 'FAIL'} ({code})")
    return int(any(checks.values()))


if __name__ == "__main__":
    sys.exit(main())

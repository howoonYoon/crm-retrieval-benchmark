"""Run the same Locust stages against an isolated Docker backend."""

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from urllib.request import urlopen


def docker_stats(containers):
    result = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", *containers],
        capture_output=True, text=True, timeout=12, check=True,
    )
    return [json.loads(line) for line in result.stdout.splitlines() if line]


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def run_stage(args, users):
    prefix = args.output / f"users_{users}"
    started = datetime.now(timezone.utc)
    command = [
        sys.executable, "-m", "locust", "-f", str(Path(__file__).with_name("locustfile.py")),
        "--headless", "--only-summary", "--exit-code-on-error", "0", "--host", args.host,
        "-u", str(users), "-r", str(users), "--run-time", f"{args.seconds}s",
        "--stop-timeout", "25", "--csv", str(prefix),
    ]
    samples = []
    with prefix.with_suffix(".log").open("w", encoding="utf-8") as output:
        with subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT) as process:
            start = monotonic()
            while process.poll() is None:
                seconds = round(monotonic() - start, 1)
                try:
                    samples.append({"elapsed_s": seconds, "containers": docker_stats(args.containers)})
                except (subprocess.SubprocessError, OSError, ValueError) as exc:
                    samples.append({"elapsed_s": seconds, "error": type(exc).__name__})
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    pass
            if process.returncode:
                raise RuntimeError(f"Locust exited with {process.returncode}. See {prefix}.log.")

    aggregate = next(row for row in read_csv(Path(f"{prefix}_stats.csv")) if row["Name"] == "Aggregated")
    failures = read_csv(Path(f"{prefix}_failures.csv"))
    requests = int(aggregate["Request Count"])
    errors = int(aggregate["Failure Count"])
    rate_limits = sum(int(row["Occurrences"]) for row in failures if "HTTP 429" in row["Error"])
    return {
        "users": users, "start_utc": started.isoformat(), "end_utc": datetime.now(timezone.utc).isoformat(),
        "requests": requests, "p50_ms": float(aggregate["50%"]), "p95_ms": float(aggregate["95%"]),
        "requests_per_second": float(aggregate["Requests/s"]),
        "failures": errors, "error_rate": errors / requests if requests else None,
        "http_429": rate_limits, "docker_samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--containers", nargs="+", required=True)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--users", type=int, nargs="+", default=(1, 5, 10, 20))
    args = parser.parse_args()
    if args.seconds < 1 or any(users < 1 for users in args.users):
        parser.error("Stage duration and user counts must be positive.")
    args.output.mkdir(parents=True, exist_ok=True)
    with urlopen(f"{args.host}/openapi.json", timeout=10) as response:
        if response.status != 200:
            raise RuntimeError("Chat backend is not ready.")
    stages = []
    for users in args.users:
        stage = run_stage(args, users)
        stages.append(stage)
        (args.output / "summary.json").write_text(
            json.dumps({"seconds_per_stage": args.seconds, "stages": stages}, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"{users} users: {stage['requests']} requests, P95 {stage['p95_ms']:.0f} ms, "
              f"{stage['failures']} errors ({stage['http_429']} rate limited)", flush=True)


if __name__ == "__main__":
    main()

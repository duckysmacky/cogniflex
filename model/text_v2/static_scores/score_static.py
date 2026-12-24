"""Scores benchmark rows with the backend static rules, for fitting the learned fusion.

Run from this directory after building the classpath (see model/README.md):
    python score_static.py --bench bench.parquet --classpath cp.txt --out static_scores.parquet
"""

import argparse
import struct
import subprocess
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
GROUPS = ["core_human", "core_ai", "edit", "control_human"]
COLUMNS = ["aiProbability", "evidence_count", "rule_ids", "categories", "locale", "reason"]


def score(texts: list[str], classpath: str) -> list[list[str]]:
    subprocess.run(["javac", "-cp", classpath, "-d", str(HERE), str(HERE / "StaticBench.java")], check=True)
    cmd = ["java", "-Xmx768m", "-XX:ActiveProcessorCount=2", f"-Dlogback.configurationFile={HERE / 'quiet.xml'}",
           "-cp", f"{HERE}:{classpath}", "StaticBench"]
    rows = []

    # one JVM for all rows: length-prefixed UTF-8 in, one tab-separated line out per text
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            for i, text in enumerate(texts, 1):
                data = text.encode()
                proc.stdin.write(struct.pack(">i", len(data)) + data)
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"JVM stopped at row {i}")
                fields = line.decode().rstrip("\n").split("\t")
                assert len(fields) == len(COLUMNS)
                rows.append(fields)
            proc.stdin.write(struct.pack(">i", -1))
            proc.stdin.close()
            assert proc.wait() == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", type=Path, required=True)
    parser.add_argument("--classpath", type=Path, required=True, help="file written by the benchClasspath task")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    bench = pd.read_parquet(args.bench, columns=["row_id", "text"], filters=[("group", "in", GROUPS)])
    assert bench.row_id.is_unique and bench.text.notna().all()

    scores = pd.DataFrame(score(bench.text.tolist(), args.classpath.read_text().strip()), columns=COLUMNS)
    scores.insert(0, "row_id", bench.row_id.to_numpy())
    scores["aiProbability"] = pd.to_numeric(scores.aiProbability)
    scores["evidence_count"] = pd.to_numeric(scores.evidence_count).astype("Int64")
    scores["reason"] = scores.reason.replace("", None)
    assert scores.aiProbability.between(0, 1).equals(scores.reason.isna())

    scores.to_parquet(args.out, index=False)
    print("rows", len(scores), "failures", scores.reason.value_counts().to_dict())


if __name__ == "__main__":
    main()

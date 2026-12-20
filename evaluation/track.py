# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["mlflow-skinny==3.18.2", "sqlalchemy>=2,<3", "alembic>=1,<2"]
# ///
"""Import benchmark reports into a local MLflow store in SQLite.

    uv run evaluation/track.py evaluation/results/benchmark-*.json

This is a uv script with its own dependencies, so MLflow stays out of the
application. It needs no tracking server. A report that was already imported
is skipped. To browse the runs:

    uvx --from mlflow==3.18.2 mlflow ui --port 5050 \\
        --backend-store-uri sqlite:///.praxis/tracking/mlflow.db
"""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path

EXPERIMENT = "praxis-benchmark"


def aggregate(report: dict) -> tuple[dict, dict]:
    """The parameters and numeric scores of one benchmark report."""
    params = {
        "dataset": report["dataset"],
        "seed": report["seed"],
        "model": report["model"],
        "commit": report.get("code", {}).get("commit", ""),
        **{f"option_{name}": value for name, value in report["options"].items()},
    }
    metrics = {
        name: float(value)
        for name, value in report["summary"].items()
        if value is not None
    }
    for name, value in report.get("extraction", {}).items():
        if isinstance(value, int | float):
            metrics[f"extraction_{name}"] = float(value)
    return params, metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--store", type=Path, default=Path(".praxis/tracking"))
    args = parser.parse_args()
    os.environ["MLFLOW_ENABLE_TELEMETRY"] = "false"
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    from mlflow import MlflowClient

    root = args.store.resolve()
    root.mkdir(exist_ok=True, parents=True)
    client = MlflowClient(tracking_uri=f"sqlite:///{root / 'mlflow.db'}")
    experiment = client.get_experiment_by_name(EXPERIMENT)
    experiment_id = (
        experiment.experiment_id
        if experiment
        else client.create_experiment(
            EXPERIMENT, artifact_location=(root / "artifacts").as_uri()
        )
    )

    for path in args.reports:
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        params, metrics = aggregate(json.loads(data))
        already = client.search_runs(
            [experiment_id],
            filter_string=(
                f"tags.report_hash = '{digest}' AND attributes.status = 'FINISHED'"
            ),
        )
        if already:
            print(f"Already tracked: {path.name}")
            continue
        run_id = client.create_run(
            experiment_id, run_name=path.stem, tags={"report_hash": digest}
        ).info.run_id
        try:
            for name, value in params.items():
                client.log_param(run_id, name, value)
            for name, value in metrics.items():
                client.log_metric(run_id, name, value)
            # Read the run back, so a silent write failure cannot pass.
            if client.get_run(run_id).data.metrics != metrics:
                raise RuntimeError("Stored metrics differ from the report.")
        except Exception:
            client.set_terminated(run_id, status="FAILED")
            raise
        client.set_terminated(run_id)
        print(f"Tracked {path.name}: task success {metrics['task_success_rate']:.0%}")


if __name__ == "__main__":
    main()

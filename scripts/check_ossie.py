"""Run with task check:ossie inside a temporary archive of the pinned server."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

import duckdb
import psycopg
import yaml
from alembic import command, config

FIXTURES = Path(__file__).resolve().parents[1] / "config"


def catalog_export(payload):
    """Import into one empty catalog, then export before removing its container."""
    engine = os.environ["CONTAINER_ENGINE"]
    cid = subprocess.check_output(
        [
            engine,
            "run",
            "-d",
            "--tmpfs",
            "/var/lib/postgresql/data:rw,size=512m",
            "-p",
            "127.0.0.1::5432",
            "-e",
            "POSTGRES_USER",
            "-e",
            "POSTGRES_PASSWORD",
            "docker.io/pgvector/pgvector:pg17",
        ],
        text=True,
    ).strip()
    try:
        address = subprocess.check_output([engine, "port", cid, "5432/tcp"], text=True)
        host, port = address.strip().rsplit(":", 1)
        if host != "127.0.0.1" or not port.isdecimal():
            raise RuntimeError(f"Unexpected pgvector binding: {address}")
        os.environ["POSTGRES_PORT"] = port
        from auto_ontology.dal import session
        from auto_ontology.server.model_interchange import schemas, service

        for attempt in range(100):
            try:
                with psycopg.connect(service.get_postgres_connection_string(), connect_timeout=2):
                    break
            except psycopg.OperationalError:
                if attempt == 99:
                    raise
                time.sleep(0.2)
        try:
            command.upgrade(config.Config("alembic.ini"), "head")
            service.import_model(payload, replace=False, embed=False)
            return service.export_model(schemas.ExportRequest(format="ossie"))
        finally:
            session.dispose_engine()
    finally:
        subprocess.run([engine, "rm", "-f", "-v", cid], check=True, stdout=subprocess.DEVNULL)


def duckdb_model(export):
    """Adapt the single-table Ossie envelope for DuckDB without rewriting SQL."""
    raw = yaml.safe_load(export)
    if raw["version"] != "0.3.0.dev0" or raw.get("relationships"):
        raise ValueError("Expected the pinned single-table Ossie export")
    model = {key: raw[key] for key in ("name", "datasets", "metrics")}
    (dataset,) = model["datasets"]
    for item in dataset["fields"] + model["metrics"]:
        item.pop("nonportable_extensions", None)
        expr = item["expression"]
        expr["dialects"] = expr.pop("nonportable_dialects")
    return {"version": "0.2.0.dev0", "semantic_model": [model]}


def check_export(db, export, stage, two_columns):
    path = Path(f"{stage}.json")
    path.write_text(json.dumps(duckdb_model(export)))
    db.execute("CALL ossie_load(?, validate_sources => true)", [str(path.resolve())])
    rows = db.execute("""
        SELECT * REPLACE (round(attainment_pct, 2) AS attainment_pct)
        FROM ossie_query(['departures', 'attainment_pct'],
            ['station_sla_summary.station_code', 'station_sla_summary.departure_attainment_pct'], [])
        ORDER BY 1
    """).fetchall()
    expected = db.execute("""
        SELECT station_code, actual_departures, round(100.0 * actual_departures / target_departures, 2)
        FROM station_sla_summary ORDER BY 1
    """).fetchall()
    if len(rows) != 5:
        raise ValueError(f"{stage}: expected five stations, got {rows}")
    for (code, field, count, pct), (station, actual, ratio) in zip(rows, expected, strict=True):
        if (code, count, pct) != (station, actual, ratio) or field != (station if two_columns else ratio):
            raise ValueError(f"{stage}: unexpected result for {station}: {rows}")
        print(f"{stage} {code} field={field} departures={count} attainment={pct:.2f}%")
    total = db.execute("FROM ossie_query(['departures', 'attainment_pct'])").fetchall()
    if len(total) != 1 or total[0][0] != 96510 or round(total[0][1], 2) != 96.99:
        raise ValueError(f"{stage}: incorrect combined metrics: {total}")
    print(f"{stage} all stations: departures={total[0][0]} attainment={total[0][1]:.2f}%")


def main():
    sys.path.insert(0, str(Path.cwd()))
    os.environ.update(
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_DATABASE="postgres",
        POSTGRES_USER="railway_proof",
        POSTGRES_PASSWORD=os.environ.pop("OSSIE_DB_PASSWORD"),
        PYTHON_DOTENV_DISABLED="1",
    )
    if duckdb.__version__ != os.environ["DUCKDB_VERSION"]:
        raise RuntimeError(f"Unexpected Auto Ontology DuckDB version: {duckdb.__version__}")
    with duckdb.connect(config={"extension_directory": str(Path.cwd() / "extensions")}) as db:
        db.execute("INSTALL ossie FROM community; LOAD ossie")
        version = db.execute(
            "SELECT extension_version FROM duckdb_extensions() WHERE extension_name='ossie'"
        ).fetchone()[0]
        print(f"DuckDB {duckdb.__version__}, ossie {version}")
    model = (FIXTURES / "ao/march-model.yaml").read_text()
    for two_columns in (True, False):
        print("Two expressions (negative control)" if two_columns else "One expression")
        payload = yaml.safe_load(model)
        if two_columns:
            attr = payload["semantic_layer"]["sql_attributes"]["manual"][0]
            attr["sql"] = attr["sql"].replace("SELECT ", "SELECT station_code, ", 1)
            attr["sql_column_is"].insert(0, "station_code")
        document = yaml.safe_dump(payload, sort_keys=False)
        for stage in ("source", "destination"):
            document = catalog_export(document)
            # Never let a model loaded in the previous stage answer for the next export.
            with duckdb.connect(config={"extension_directory": str(Path.cwd() / "extensions")}) as db:
                db.execute("LOAD ossie")
                db.execute(
                    "CREATE TABLE station_sla_summary AS FROM read_csv(?, types={'target_departures':'INTEGER'})",
                    [str(FIXTURES / "march-summary.csv")],
                )
                check_export(db, document, stage, two_columns)
    print("OSSIE_ROUND_TRIP_PASSED")


if __name__ == "__main__":
    main()

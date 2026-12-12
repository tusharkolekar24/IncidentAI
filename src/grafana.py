"""
Grafana Cloud Prometheus diagnostics exporter.
Install: pip install requests python-dotenv

Create .env beside this script:
GRAFANA_SERVICE_ACCOUNT_TOKEN=YOUR_NEW_GRAFANA_TOKEN
GRAFANA_URL=https://eagermamba3318.grafana.net
GRAFANA_PROMETHEUS_DATASOURCE_UID=grafanacloud-prom

Edit START_TIME and END_TIME below. Both must include a timezone offset.
"""
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from flask import config
import requests
import logging
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry



# ------------------------------ HELPERS -------------------------------
def parse_timestamp(value: str) -> datetime:
    try:
        result = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"Invalid timestamp {value!r}. Use ISO-8601, for example "
            "'2026-12-07T00:00:00+05:30'."
        ) from exc
    if result.tzinfo is None:
        raise ValueError(f"Timestamp {value!r} must include a timezone offset.")
    return result.astimezone(timezone.utc)


def epoch(value: datetime) -> int:
    return int(value.timestamp())


def write_json(path: str, payload: Any) -> None:
    with open(path, "w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, ensure_ascii=False)


def create_session(token: str, retry_count: int) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    })
    retries = Retry(
        total=int(retry_count),
        connect=int(retry_count),
        read=int(retry_count),
        status=int(retry_count),
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def get_json(
    url: str,
    session: requests.Session,
    request_timeout: int,
    params: Optional[dict] = None,
) -> Dict[str, Any]:
    try:
        response = session.get(url, params=params, timeout=int(request_timeout))
    except requests.RequestException as exc:
        raise RuntimeError(f"Request failed: {exc}") from exc

    if not response.ok:
        raise RuntimeError(
            f"HTTP {response.status_code} for {url}\\n{response.text[:2000]}"
        )
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Non-JSON response from {url}: {response.text[:1000]}"
        ) from exc


# ---------------------------- GRAFANA API -----------------------------
def discover_datasource(
    grafana_url: str,
    prometheus_datasource_uid: str,
    session: requests.Session,
    request_timeout: int,
) -> Dict[str, Any]:
    payload = get_json(
        f"{grafana_url.rstrip('/')}/api/datasources",
        session,
        request_timeout,
    )
    if not isinstance(payload, list):
        raise RuntimeError("Unexpected /api/datasources response; expected a list.")

    for ds in payload:
        if ds.get("uid") == prometheus_datasource_uid:
            if ds.get("type") != "prometheus":
                raise RuntimeError(
                    f"Datasource {prometheus_datasource_uid} is type "
                    f"{ds.get('type')!r}, not Prometheus."
                )
            return {
                "uid": ds.get("uid"),
                "name": ds.get("name"),
                "type": ds.get("type"),
                "url": ds.get("url"),
                "isDefault": ds.get("isDefault", False),
            }

    available = [
        {"uid": ds.get("uid"), "name": ds.get("name"), "type": ds.get("type")}
        for ds in payload
    ]
    raise RuntimeError(
        f"Datasource UID {prometheus_datasource_uid!r} not found. "
        f"Available datasources: {json.dumps(available)}"
    )


def prometheus_query_range(
    query: str,
    grafana_url: str,
    prometheus_datasource_uid: str,
    session: requests.Session,
    request_timeout: int,
    start_dt: datetime,
    end_dt: datetime,
    query_step: str,
) -> Dict[str, Any]:
    """Run Prometheus query_range using BOTH start and end timestamps."""
    url = (
        f"{grafana_url.rstrip('/')}/api/datasources/proxy/uid/"
        f"{prometheus_datasource_uid}/api/v1/query_range"
    )
    params = {
        "query": query,
        "start": str(epoch(start_dt)),
        "end": str(epoch(end_dt)),
        "step": query_step,
    }
    payload = get_json(url, session, request_timeout, params=params)
    if payload.get("status") != "success":
        raise RuntimeError(
            f"Prometheus query failed: {json.dumps(payload)[:3000]}"
        )
    return payload


# -------------------------- DIAGNOSTIC EXPORT -------------------------
def extract_metric_names(series_list: list) -> list:
    return sorted({
        series.get("metric", {}).get("__name__")
        for series in series_list
        if series.get("metric", {}).get("__name__")
    })


def total_samples(series_list: list) -> int:
    return sum(len(series.get("values", [])) for series in series_list)


def run_diagnostics(
    start_dt: datetime,
    end_dt: datetime,
    grafana_url: str,
    prometheus_datasource_uid: str,
    diagnostic_queries: Dict[str, str],
    metadata_dir: str,
    session: requests.Session,
    request_timeout: int,
    query_step: str,
    max_sample_series: int,
    logger: logging.Logger,
    FileName: str
) -> Dict[str, Any]:
    report = {
        "start_time_utc": start_dt.isoformat(),
        "end_time_utc": end_dt.isoformat(),
        "datasource_uid": prometheus_datasource_uid,
        "query_type": "query_range",
        "query_step": query_step,
        "time_filter_applied": True,
        "diagnostics": {},
    }

    for name, query in diagnostic_queries.items():
        print(f"[INFO] Running {name}...")
        logger.info(f"[INFO] Running {name}...")
        try:
            payload = prometheus_query_range(
                query=query,
                grafana_url=grafana_url,
                prometheus_datasource_uid=prometheus_datasource_uid,
                session=session,
                request_timeout=request_timeout,
                start_dt=start_dt,
                end_dt=end_dt,
                query_step=query_step,
            )
            data = payload.get("data", {})
            result = data.get("result", [])
            samples = total_samples(result)
            names = extract_metric_names(result)

            report["diagnostics"][name] = {
                "query": query,
                "status": payload.get("status"),
                "result_type": data.get("resultType"),
                "series_count": len(result),
                "total_samples": samples,
                "metric_names": names,
                "sample_series": result[:max_sample_series],
                "error": None,
            }
            print(
                f"[OK] {name}: {len(result)} series, {samples} samples, "
                f"{len(names)} metric names"
            )
            logger.info(f"[OK] {name}: {len(result)} series, {samples} samples, {len(names)} metric names")
        except Exception as exc:
            report["diagnostics"][name] = {
                "query": query,
                "status": "error",
                "result_type": None,
                "series_count": 0,
                "total_samples": 0,
                "metric_names": [],
                "sample_series": [],
                "error": str(exc),
            }
            print(f"[ERROR] {name}: {exc}")
            logger.error(f"[ERROR] {name}: {exc}")

    filename = (
        "grafana_data_"
        # + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        + FileName
        + ".json"
    )
    #"prometheus_diagnostic_results.json"
    diagnostic_file = os.path.join(
        metadata_dir, filename
    )
    write_json(diagnostic_file, report)
    print(f"[SAVED] {diagnostic_file}")
    logger.info(f"[SAVED] {diagnostic_file}")
    
    # all_names = set()
    # for item in report["diagnostics"].values():
    #     all_names.update(item.get("metric_names", []))

    # inventory = {
    #     "start_time_utc": start_dt.isoformat(),
    #     "end_time_utc": end_dt.isoformat(),
    #     "datasource_uid": prometheus_datasource_uid,
    #     "metric_count": len(all_names),
    #     "metric_names": sorted(all_names),
    #     "note": (
    #         "Only metrics with returned samples during the selected time range "
    #         "are included."
    #     ),
    # }
    # inventory_file = os.path.join(metadata_dir, "metric_name_inventory.json")
    # write_json(inventory_file, inventory)
    # print(f"[SAVED] {inventory_file}")
    return report, diagnostic_file

def load_grafana_data(env_config,parameters,START_TIME,END_TIME,DIAGNOSTIC_QUERIES,FileName) -> None:
    
    grafana_url     = env_config.get("GRAFANA_URL", "https://eagermamba3318.grafana.net").strip().rstrip("/")
    datasource_uid  = env_config.get("GRAFANA_PROMETHEUS_DATASOURCE_UID", "grafanacloud-prom").strip()
    token           = env_config.get("GRAFANA_SERVICE_ACCOUNT_TOKEN", "").strip()
    OUTPUT_DIR      = os.path.join("artifacts")
    QUERY_STEP      = parameters.get("QUERY_STEP", "60s").strip()
    RETRY_COUNT     = parameters.get("RETRY_COUNT", 3)
    REQUEST_TIMEOUT = parameters.get("REQUEST_TIMEOUT", 30)
    MAX_SAMPLE_SERIES = parameters.get("MAX_SAMPLE_SERIES", 5)
    METADATA_DIR_NAME = "grafana"


    # ============================================================
    # 2. LOGGING
    # ============================================================

    Grafana_LOG_FILE = os.path.join("logs", "prometheus_exporter.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(Grafana_LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(sys.stdout)
        ]
    )

    logger = logging.getLogger("grafana_exporter")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s"
        )
        file_handler = logging.FileHandler(
            Grafana_LOG_FILE,
            encoding="utf-8"
        )
        stream_handler = logging.StreamHandler(sys.stdout)
        file_handler.setFormatter(formatter)
        stream_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        logger.addHandler(stream_handler)


    if not token:
        raise RuntimeError(
            "GRAFANA_SERVICE_ACCOUNT_TOKEN is missing. Add it to .env."
        )
    if not grafana_url or not datasource_uid:
        raise RuntimeError("GRAFANA_URL and datasource UID must not be empty.")

    start_dt = parse_timestamp(START_TIME)
    end_dt = parse_timestamp(END_TIME)
    if start_dt >= end_dt:
        raise ValueError("START_TIME must be earlier than END_TIME.")

    metadata_dir = os.path.join(OUTPUT_DIR, METADATA_DIR_NAME)
    os.makedirs(metadata_dir, exist_ok=True)

    logger.info("=" * 68)
    logger.info("Grafana Cloud Prometheus Diagnostics Exporter")
    logger.info("=" * 68)
    logger.info(f"Grafana URL:      {grafana_url}") 
    logger.info(f"Datasource UID:   {datasource_uid}")
    logger.info(f"Start time UTC:   {start_dt.isoformat()}")
    logger.info(f"End time UTC:     {end_dt.isoformat()}")
    logger.info(f"Query step:       {QUERY_STEP}")
    logger.info(f"Output directory: {OUTPUT_DIR}")
    logger.info("=" * 68)


    print("=" * 68)
    print("Grafana Cloud Prometheus Diagnostics Exporter")
    print("=" * 68)
    print(f"Grafana URL:      {grafana_url}")
    print(f"Datasource UID:   {datasource_uid}")
    print(f"Start time UTC:   {start_dt.isoformat()}")
    print(f"End time UTC:     {end_dt.isoformat()}")
    print(f"Query step:       {QUERY_STEP}")
    print(f"Output directory: {OUTPUT_DIR}")
    print("=" * 68)

    session = create_session(token, RETRY_COUNT)
    try:
        print("[INFO] Checking datasource...")
        logger.info("[INFO] Checking datasource...")
        datasource = discover_datasource(
            grafana_url, datasource_uid, session, REQUEST_TIMEOUT
        )
        # write_json(
        #     os.path.join(metadata_dir, "prometheus_datasource.json"),
        #     datasource,
        # )
        print(
            f"[OK] Datasource: {datasource.get('name')} "
            f"({datasource.get('uid')})"
        )
        logger.info(
            f"[OK] Datasource: {datasource.get('name')} "
            f"({datasource.get('uid')})"
        )

        logger.info("=" * 68)
        logger.info("[INFO] Running diagnostics...")
        grafana_records, grafana_file = run_diagnostics(
            start_dt=start_dt,
            end_dt=end_dt,
            grafana_url=grafana_url,
            prometheus_datasource_uid=datasource_uid,
            diagnostic_queries=DIAGNOSTIC_QUERIES,
            metadata_dir=metadata_dir,
            session=session,
            request_timeout=REQUEST_TIMEOUT,
            query_step=QUERY_STEP,
            max_sample_series=MAX_SAMPLE_SERIES,
            logger = logger,
            FileName = FileName
        )
        print(f"\\n[DONE] Export completed. Output: {OUTPUT_DIR}")
        logger.info(f"[DONE] Export completed. Output: {OUTPUT_DIR}")
    finally:
        session.close()

    return grafana_records, grafana_file
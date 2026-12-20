import json
import pandas as pd
import numpy as np
import uuid
import os
import re
from datetime import datetime, timezone, timedelta
from sqlalchemy.engine import URL
from sqlalchemy import create_engine, text
from src.basemodels import insert_raw_incident_data
from typing import Any, Union
from collections import defaultdict
from openai import OpenAI
from src.basemodels import insert_raw_incident_data, insert_clean_incident_data, insert_tool_calls

def load_config():
    with open(os.path.join("artifacts","config", "user.json"), 'r') as f:
        config = json.load(f)
    
    return config

def connect_to_database(db_config): 
    """
    Establish a connection to the database using SQLAlchemy.

    Args:
        db_config (dict): A dictionary containing database configuration parameters.

    Returns:
        sqlalchemy.engine.base.Connection: A connection object to interact with the database.
    """
    # Create a SQLAlchemy URL object from the db_config dictionary

    url_object = URL.create(
        "postgresql+psycopg2",
        username=db_config.get("POSTGRES_USERNAME", ""),
        password=db_config.get("POSTGRES_PASSWORD", ""),
        host    =db_config.get("POSTGRES_HOST", "localhost"),
        database=db_config.get("POSTGRES_DATABASE", "incident"),
    )

    # Create an engine and establish a connection
    engine     = create_engine(url_object)
    return engine

def insert_single_record(uuid,user_query,start_time,end_time,newrelic_rawdata,grafana_rawdata,engine):
    metadata = insert_raw_incident_data(uuid       = uuid,
                                        user_query = user_query,
                                        start_time = start_time,
                                        end_time   = end_time,
                                        newrelic_rawdata = json.dumps(newrelic_rawdata),
                                        grafana_rawdata  = json.dumps(grafana_rawdata)
                                       )  
    message = f"Record inserted successfully with UUID: {uuid}"  
    try:
        fresh_records = [metadata.model_dump()]

        insertion_query = text("""
                                INSERT INTO raw_incident_data (uuid, user_query, start_time, end_time, newrelic_rawdata, grafana_rawdata)
                                                      VALUES (:uuid, :user_query, :start_time, :end_time, :newrelic_rawdata, :grafana_rawdata)
                               """)
        with engine.connect() as conn:
            conn.execute(insertion_query, fresh_records)  # for single insert or list of dicts
            conn.commit()   
    except Exception as e:
           print(e)
           message = f"Record inserted successfully with UUID: {uuid}\n[ERROR] {e}"  

    return message

def unique_id(my_string):
    # Generate a deterministic UUID using SHA-1 hashing (Recommended)
    generated_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, my_string)
    return str(generated_uuid)

def datetime_into_ms(datetime_string):
    dt = datetime.fromisoformat(datetime_string)

    # Convert to UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)

    timestamp_ms = int(dt.timestamp() * 1000)

    return timestamp_ms

def get_previous_timestamp_ms(current_utc, mins):
    
    original_time = datetime.fromtimestamp(current_utc / 1000, tz=timezone.utc)
    
    before_min    = original_time - timedelta(minutes=mins)
    befor_min_ms  = int(before_min.timestamp() * 1000)
    return befor_min_ms

def get_original_timestamp_ms(timestamp_ms):
    # Convert Unix milliseconds to UTC datetime
    original_time = datetime.fromtimestamp(
        timestamp_ms / 1000,
        tz=timezone.utc
    )
    #print("Original UTC:", original_time)
    
    return original_time

def clean_artifacts():
    """
    Clean up temporary files and directories created during the execution of the script.
    This function removes the 'temp' directory and its contents if it exists.

    Returns:
        None
    """

    if os.path.exists(os.path.join("artifacts","grafana")):
        print("[CLEANUP] No artifacts directory found. Skipping cleanup.")
        for file_name in os.listdir(os.path.join("artifacts","grafana")):
                os.remove(os.path.join("artifacts","grafana", file_name))
                print(f"[CLEANUP] Removed temporary file: {file_name}")

    if os.path.exists(os.path.join("artifacts","newrelic")):
        print("[CLEANUP] No artifacts directory found. Skipping cleanup.")
        for file_name in os.listdir(os.path.join("artifacts","newrelic")):
                os.remove(os.path.join("artifacts","newrelic", file_name))
                print(f"[CLEANUP] Removed temporary file: {file_name}")

    return None

def calculate_gpt54_mini_cost(
    usage: Union[dict, Any],
    is_regional_or_data_zone: bool = False,
    usd_to_inr: float = 85.0,
) -> dict:
    """Calculates the cost of a gpt-5.4-mini API call from its usage payload."""
    # Base rates per 1M tokens (Global Standard)
    input_rate = 0.75
    cached_input_rate = 0.075  # 90% discount on cached tokens
    output_rate = 4.50  # Includes reasoning tokens

    # Apply 10% uplift for Azure Data Zone / Regional deployments
    if is_regional_or_data_zone:
        multiplier = 1.10
        input_rate *= multiplier
        cached_input_rate *= multiplier
        output_rate *= multiplier

    # Support both raw dictionaries and OpenAI SDK Pydantic objects
    if not isinstance(usage, dict):
        usage = usage.model_dump() if hasattr(usage, "model_dump") else vars(usage)

    prompt_tokens = usage.get("prompt_tokens", 0)
    completion_tokens = usage.get("completion_tokens", 0)

    prompt_details = usage.get("prompt_tokens_details") or {}
    if not isinstance(prompt_details, dict):
        prompt_details = (
            prompt_details.model_dump()
            if hasattr(prompt_details, "model_dump")
            else vars(prompt_details)
        )

    cached_tokens = prompt_details.get("cached_tokens", 0)
    uncached_prompt_tokens = max(0, prompt_tokens - cached_tokens)

    # Calculate individual costs
    uncached_input_cost = (uncached_prompt_tokens / 1_000_000) * input_rate
    cached_input_cost = (cached_tokens / 1_000_000) * cached_input_rate
    output_cost = (completion_tokens / 1_000_000) * output_rate

    total_usd = uncached_input_cost + cached_input_cost + output_cost
    total_inr = total_usd * usd_to_inr

    return {
#         "uncached_input_tokens": uncached_prompt_tokens,
#         "cached_input_tokens": cached_tokens,
#         "output_tokens": completion_tokens,
#         "total_tokens": usage.get("total_tokens", prompt_tokens + completion_tokens),
        "cost_usd": round(total_usd, 8),
        "cost_inr": round(total_inr, 6),
    }

def clean_error_logs(json_data: dict, error_msg: str, max_traces: int = 5) -> list[dict]:
    records = (
        json_data.get("newrelic_rawdata", {})
        .get("data", {})
        .get("logs", {})
        .get("records", [])
    )

    target_level = str(error_msg).strip().upper()
    filtered = [
        r for r in records
        if str(r.get("level", "")).strip().upper() == target_level
    ]
    if not filtered:
        return []

    cols = ["entity.name", "entity.type", "hostname", "level", "message", "timestamp", "trace.id"]
    df = pd.DataFrame(filtered).reindex(columns=cols)
    df["message"] = df["message"].fillna("").astype(str).str.strip()
    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")

    grouped = (
        df.groupby(["entity.name", "entity.type", "hostname", "level", "message"], dropna=False)
        .agg(
            count=("timestamp", "size"),
            last_seen_ms=("timestamp", "max"),
            first_seen_ms=("timestamp", "min"),
            sample_traces=(
                "trace.id",
                lambda s: list(dict.fromkeys(s.dropna().astype(str)))[:max_traces],
            ),
        )
        .reset_index()
    )

    for col in ("last_seen_ms", "first_seen_ms"):
        grouped[col] = grouped[col].where(grouped[col].notna(), None)
        grouped[col] = grouped[col].apply(lambda v: int(v) if v is not None else None)

    error_log_json = []
    group_cols = ["entity.name", "entity.type", "hostname", "level"]
    for keys, sub_df in grouped.groupby(group_cols, dropna=False, sort=False):
        error_groups = sub_df[
            ["message", "count", "last_seen_ms", "first_seen_ms", "sample_traces"]
        ].to_dict(orient="records")

        error_log_json.append({
            "entity_name": keys[0],
            "entity_type": keys[1],
            "hostname": keys[2],
            "level": keys[3],
            "error_groups": error_groups,
        })

    return error_log_json

def compress_transactions(records: list[dict],max_traces : int=5) -> dict:
    
    if not records:
        return {}

    groups = defaultdict(lambda: {
        "count": 0,
        "first_seen_ms": None,
        "last_seen_ms": None,
        "durations": [],
        "queues": [],
        "user_agents": set(),
        "traces": [],
    })

    for r in records:
        key = (
            r.get("request.method"),
            r.get("request.uri"),
            r.get("name"),
            r.get("http.statusCode") or r.get("response.status"),
            r.get("apdexPerfZone"),
            bool(r.get("error")),
        )
        g = groups[key]
        g["count"] += 1

        ts = r.get("timestamp")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool):
            ts_int = int(ts)
            if g["first_seen_ms"] is None or ts_int < g["first_seen_ms"]:
                g["first_seen_ms"] = ts_int
            if g["last_seen_ms"] is None or ts_int > g["last_seen_ms"]:
                g["last_seen_ms"] = ts_int

        if isinstance(r.get("duration"), (int, float)):
            g["durations"].append(float(r["duration"]))
        if isinstance(r.get("queueDuration"), (int, float)):
            g["queues"].append(float(r["queueDuration"]))
        if r.get("request.headers.userAgent"):
            g["user_agents"].add(r["request.headers.userAgent"])

        tid = r.get("traceId")
        if tid and tid not in g["traces"] and len(g["traces"]) < max_traces:
            g["traces"].append(tid)

    tx_summary = []
    all_first = []
    all_last = []

    for (method, uri, tx_name, status, apdex, is_err), g in groups.items():
        if g["first_seen_ms"] is not None:
            all_first.append(g["first_seen_ms"])
        if g["last_seen_ms"] is not None:
            all_last.append(g["last_seen_ms"])

        durs = g["durations"]
        queues = g["queues"]
        tx_summary.append({
            "method": method,
            "uri": uri,
            "tx_name": tx_name,
            "status": status,
            "apdex": apdex,
            "error": is_err,
            "count": g["count"],
            "duration_sec": {
                "min": round(min(durs), 5),
                "avg": round(sum(durs) / len(durs), 5),
                "max": round(max(durs), 5),
            } if durs else None,
            "queue_sec_avg": round(sum(queues) / len(queues), 5) if queues else None,
            "user_agents": sorted(g["user_agents"]),
            "sample_traces": g["traces"],
        })

    tx_summary.sort(key=lambda x: (-int(x["error"]), -x["count"]))

    return {
        "app": records[0].get("appName"),
        "host": records[0].get("host"),
        "domain_host": records[0].get("request.headers.host"),
        "total_tx": len(records),
        "first_seen_ms": min(all_first) if all_first else None,
        "last_seen_ms": max(all_last) if all_last else None,
        "transactions": tx_summary,
    }


def compress_error_transactions(
    records: list[dict],
    max_traces: int = 5,
    required_keys: tuple[str, ...] = ("timestamp", "request.uri", "http.statusCode"),
) -> dict:
    """Compress New Relic error/transaction event records into a compact LLM payload."""
    if not records:
        return {}

    complete_records = [
        r for r in records
        if isinstance(r, dict) and all(k in r for k in required_keys)
    ]
    partial_count = len(records) - len(complete_records)

    groups = defaultdict(lambda: {
        "count": 0,
        "first_seen_ms": None,
        "last_seen_ms": None,
        "durations": [],
        "queues": [],
        "event_loops": [],
        "user_agents": set(),
        "traces": [],
    })

    for r in complete_records:
        status = r.get("http.statusCode") or r.get("response.status")
        key = (
            r.get("request.method"),
            r.get("request.uri"),
            r.get("transactionName") or r.get("name"),
            r.get("error.class"),
            r.get("error.message"),
            bool(r.get("error.expected", False)),
            status,
        )

        g = groups[key]
        g["count"] += 1

        ts = r.get("timestamp")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool):
            ts_int = int(ts)
            if g["first_seen_ms"] is None or ts_int < g["first_seen_ms"]:
                g["first_seen_ms"] = ts_int
            if g["last_seen_ms"] is None or ts_int > g["last_seen_ms"]:
                g["last_seen_ms"] = ts_int

        for field, target in (
            ("duration", g["durations"]),
            ("queueDuration", g["queues"]),
            ("eventLoopTime", g["event_loops"]),
        ):
            val = r.get(field)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                target.append(float(val))

        ua = r.get("request.headers.userAgent")
        if ua:
            g["user_agents"].add(str(ua))

        tid = r.get("traceId")
        if tid and tid not in g["traces"] and len(g["traces"]) < max_traces:
            g["traces"].append(str(tid))

    error_groups = []
    all_first = []
    all_last = []

    for (method, uri, tx_name, err_class, err_msg, err_expected, status), g in groups.items():
        if g["first_seen_ms"] is not None:
            all_first.append(g["first_seen_ms"])
        if g["last_seen_ms"] is not None:
            all_last.append(g["last_seen_ms"])

        durs = g["durations"]
        queues = g["queues"]
        loops = g["event_loops"]

        error_groups.append({
            "method": method,
            "uri": uri,
            "tx_name": tx_name,
            "error_class": err_class,
            "error_message": err_msg,
            "error_expected": err_expected,
            "status": status,
            "count": g["count"],
            "duration_sec": {
                "min": round(min(durs), 5),
                "avg": round(sum(durs) / len(durs), 5),
                "max": round(max(durs), 5),
            } if durs else None,
            "queue_sec_avg": round(sum(queues) / len(queues), 5) if queues else None,
            "event_loop_sec_avg": round(sum(loops) / len(loops), 5) if loops else None,
            "user_agents": sorted(g["user_agents"]),
            "sample_traces": g["traces"],
        })

    error_groups.sort(key=lambda x: -x["count"])

    seed = complete_records[0] if complete_records else records[0]
    return {
        "app": seed.get("appName"),
        "host": seed.get("host"),
        "domain_host": seed.get("request.headers.host"),
        "records_seen": len(records),
        "complete_records": len(complete_records),
        "partial_records": partial_count,
        "first_seen_ms": min(all_first) if all_first else None,
        "last_seen_ms": max(all_last) if all_last else None,
        "error_groups": error_groups,
    }

def compress_distributed_traces(
    spans: list[dict],
    max_traces: int = 5,
    required_keys: tuple[str, ...] = ("timestamp", "traceId", "error.class"),
) -> dict:
    """Compress New Relic distributed trace span records into a compact LLM summary."""
    if not spans:
        return {}

    complete = [
        s for s in spans
        if isinstance(s, dict) and all(k in s for k in required_keys)
    ]
    partial_count = len(spans) - len(complete)

    groups = defaultdict(lambda: {
        "count": 0,
        "durations_ms": [],
        "first_seen_ms": None,
        "last_seen_ms": None,
        "traces": [],
    })

    all_ts = []
    for s in complete:
        ts = s.get("timestamp")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool):
            ts_int = int(ts)
            all_ts.append(ts_int)
        else:
            ts_int = None

        key = (
            s.get("code.namespace"),
            s.get("code.function"),
            s.get("code.filepath"),
            s.get("code.lineno"),
            s.get("error.class"),
            s.get("error.message"),
        )
        g = groups[key]
        g["count"] += 1

        if ts_int is not None:
            if g["first_seen_ms"] is None or ts_int < g["first_seen_ms"]:
                g["first_seen_ms"] = ts_int
            if g["last_seen_ms"] is None or ts_int > g["last_seen_ms"]:
                g["last_seen_ms"] = ts_int

        dur_ms = s.get("duration.ms")
        if isinstance(dur_ms, (int, float)) and not isinstance(dur_ms, bool):
            g["durations_ms"].append(float(dur_ms))
        elif isinstance(s.get("duration"), (int, float)) and not isinstance(s.get("duration"), bool):
            g["durations_ms"].append(float(s["duration"]) * 1000)

        tid = s.get("traceId") or s.get("trace.id")
        if tid and str(tid) not in g["traces"] and len(g["traces"]) < max_traces:
            g["traces"].append(str(tid))

    span_groups = []
    for (ns, fn, path, lineno, err_cls, err_msg), g in groups.items():
        durs = g["durations_ms"]
        span_groups.append({
            "namespace": ns,
            "function": fn,
            "filepath": path,
            "lineno": lineno,
            "error_class": err_cls,
            "error_message": err_msg,
            "span_count": g["count"],
            "first_seen_ms": g["first_seen_ms"],
            "last_seen_ms": g["last_seen_ms"],
            "duration_ms": {
                "min": round(min(durs), 3),
                "avg": round(sum(durs) / len(durs), 3),
                "max": round(max(durs), 3),
            } if durs else None,
            "sample_traces": g["traces"],
        })

    span_groups.sort(key=lambda x: -x["span_count"])
    seed = complete[0] if complete else spans[0]

    return {
        "app": seed.get("appName") or seed.get("entity.name"),
        "host": seed.get("host"),
        "domain_host": seed.get("request.headers.host"),
        "spans_seen": len(spans),
        "complete_spans": len(complete),
        "partial_spans": partial_count,
        "first_seen_ms": min(all_ts) if all_ts else None,
        "last_seen_ms": max(all_ts) if all_ts else None,
        "span_groups": span_groups,
    }

def _to_epoch_ms(val) -> int | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val)
    return None


def compress_deployments(deployments: list[dict]) -> dict:
    """Compress New Relic deployment change-tracking records for LLM input."""
    if not deployments:
        return {}

    ordered = sorted(
        deployments,
        key=lambda d: _to_epoch_ms(d.get("timestamp")) or 0,
        reverse=True,
    )

    items = []
    for d in ordered:
        desc = str(d.get("description", "")).strip()
        pr_match = re.search(r"pull request #(\d+) from [^/]+/(\S+)", desc, re.IGNORECASE)
        short_desc = (
            f"PR #{pr_match.group(1)} {pr_match.group(2)}"
            if pr_match
            else desc
        )

        ts_ms = _to_epoch_ms(d.get("timestamp"))
        commit_ts_ms = _to_epoch_ms(
            d.get("commit_timestamp")
            or d.get("commitTimestamp")
            or d.get("commit_ts_ms")
            or d.get("timestamp")
        )

        items.append({
            "ver": d.get("version") or str(d.get("commit", ""))[:7],
            "ts_ms": ts_ms,
            "commit_ts_ms": commit_ts_ms,
            "desc": short_desc,
            "deepLink": d.get("deepLink"),
        })

    timestamps = [x["ts_ms"] for x in items if x["ts_ms"] is not None]
    latest = ordered[0]
    latest_ts_ms = _to_epoch_ms(latest.get("timestamp"))
    latest_commit_ts_ms = _to_epoch_ms(
        latest.get("commit_timestamp")
        or latest.get("commitTimestamp")
        or latest.get("commit_ts_ms")
        or latest.get("timestamp")
    )

    return {
        "app": latest.get("entity.name"),
        "user": latest.get("user"),
        "deployments_count": len(items),
        "first_seen_ms": min(timestamps) if timestamps else None,
        "last_seen_ms": max(timestamps) if timestamps else None,
        "latest_deployment": {
            "version": latest.get("version"),
            "ts_ms": latest_ts_ms,
            "commit_ts_ms": latest_commit_ts_ms,
            "desc": latest.get("description"),
            "deepLink": latest.get("deepLink"),
        },
        "deployments": items,
    }

def compress_grafana_errors(series_list: list[dict]) -> dict:
    service = "unknown"
    env = "unknown"
    error_type = None
    alerts_by_rule: dict[str, dict] = {}
    endpoints: set[str] = set()
    signals: set[str] = set()

    for item in series_list:
        service = item.get("service") or item.get("Service") or item.get("asserts_entity_name") or service
        env = item.get("asserts_env") or env
        error_type = item.get("asserts_error_type") or error_type

        name = item.get("__name__", "")
        endpoint = item.get("asserts_request_context")
        if endpoint:
            endpoints.add(endpoint)

        if name:
            cleaned_signal = (
                name.removeprefix("asserts:")
                .replace(":", "_")
            )
            if name not in {"asserts:alerts", "GRAFANA_ALERTS"}:
                signals.add(cleaned_signal)

        if name in {"asserts:alerts", "GRAFANA_ALERTS"}:
            rule_uid = item.get("grafana_rule_uid") or item.get("alertname")
            if rule_uid not in alerts_by_rule:
                alerts_by_rule[rule_uid] = {
                    "alert": item.get("alertname"),
                    "severity": item.get("alertstate") or item.get("asserts_severity"),
                    "endpoint": endpoint,
                    "sources": [],
                    "rule_uid": item.get("grafana_rule_uid"),
                }
            elif endpoint and not alerts_by_rule[rule_uid]["endpoint"]:
                alerts_by_rule[rule_uid]["endpoint"] = endpoint

            src = "asserts" if name == "asserts:alerts" else "grafana_alerts"
            if src not in alerts_by_rule[rule_uid]["sources"]:
                alerts_by_rule[rule_uid]["sources"].append(src)

    firing_alerts = []
    for alert in alerts_by_rule.values():
        srcs = alert.pop("sources")
        alert["source"] = "asserts_and_grafana" if len(srcs) > 1 else (srcs[0] if srcs else "unknown")
        firing_alerts.append(alert)

    return {
        "service": service,
        "env": env,
        "error_type": error_type,
        "firing_alerts": firing_alerts,
        "affected_endpoints": sorted(endpoints),
        "active_signals": sorted(signals),
    }

def compress_grafana_http_request(entries: list[dict]) -> dict:
    by_instance: dict[str, set[str]] = defaultdict(set)
    inst_ids: dict[str, str] = {}
    meta = {
        "metric": "unknown",
        "unit": "seconds",
        "kind": "cumulative_histogram",
        "service": "unknown",
        "service_name": "unknown",
        "job": "unknown",
        "env": "unknown",
        "source": "unknown",
        "request_type": "unknown",
        "metric_latency_kind": "unknown",
        "route": "unknown",
        "http_route": "unknown",
        "method": "unknown",
        "status": "unknown",
    }

    for item in entries:
        m = item.get("metric", item) if isinstance(item, dict) else {}
        if not isinstance(m, dict):
            continue

        meta["metric"] = m.get("__name__", meta["metric"])
        meta["service"] = m.get("service") or m.get("service_name") or meta["service"]
        meta["service_name"] = m.get("service_name") or m.get("service") or meta["service_name"]
        meta["job"] = m.get("job") or meta["job"]
        meta["env"] = m.get("asserts_env") or meta["env"]
        meta["source"] = m.get("asserts_source") or meta["source"]
        meta["request_type"] = m.get("asserts_request_type") or meta["request_type"]
        meta["metric_latency_kind"] = m.get("asserts_metric_latency") or meta["metric_latency_kind"]
        meta["route"] = m.get("asserts_request_context") or m.get("http_route") or meta["route"]
        meta["http_route"] = m.get("http_route") or meta["http_route"]
        meta["method"] = m.get("http_request_method") or meta["method"]
        meta["status"] = m.get("http_response_status_code") or meta["status"]

        inst = m.get("instance") or m.get("service_instance_id") or "default"
        inst_ids[inst] = m.get("service_instance_id") or inst
        if "le" in m:
            by_instance[inst].add(str(m["le"]))

    def _num_sort(val: str) -> float:
        try:
            return float(val)
        except ValueError:
            return float("inf")

    instances = []
    for inst, les in sorted(by_instance.items()):
        has_inf = "+Inf" in les
        numeric_bounds = sorted([_num_sort(x) for x in les if x != "+Inf"])
        instances.append({
            "instance": inst,
            "service_instance_id": inst_ids[inst],
            "bucket_count": len(les),
            "bounds_s": numeric_bounds,
            "has_inf": has_inf,
        })

    return {
        **meta,
        "instances": instances,
    }

def compress_grafana_latency_metrics(entries: list[dict]) -> dict:
    meta = {
        "service": "unknown",
        "job": "unknown",
        "env": "unknown",
        "ts": None,
    }
    feo_thresholds: dict[str, int | float] = {}
    kpi_by_inst: dict[str, dict[str, float]] = defaultdict(dict)
    route_latencies: dict[str, float] = {}

    for item in entries:
        m = item.get("metric", {})
        val = item.get("value", [None, "0"])
        ts = val[0] if len(val) > 0 else None
        raw_val = float(val[1]) if len(val) > 1 else 0.0
        num_val = int(raw_val) if raw_val.is_integer() else raw_val

        name = m.get("__name__", "")
        meta["service"] = m.get("service") or meta["service"]
        meta["job"] = m.get("job") or meta["job"]
        meta["env"] = m.get("asserts_env") or meta["env"]
        if meta["ts"] is None and ts is not None:
            meta["ts"] = ts

        if name == "asserts:feo11y_latency:p75:threshold":
            req_type = m.get("asserts_request_type", "unknown")
            feo_thresholds[req_type] = num_val

        elif name in {"asserts:kpi:latency:count:rate5m", "asserts:kpi:latency:total:rate5m"}:
            inst = m.get("instance", "default")
            kind = "count_rate5m" if ":count:" in name else "total_rate5m"
            kpi_by_inst[inst][kind] = float(raw_val)

        elif name == "asserts:latency:average":
            route = m.get("asserts_request_context", "unknown")
            route_latencies[route] = round(float(raw_val), 6)

    kpi_list = []
    for inst, d in sorted(kpi_by_inst.items()):
        cnt = d.get("count_rate5m", 0.0)
        tot = d.get("total_rate5m", 0.0)
        kpi_list.append({
            "instance": inst,
            "req_rate_5m": round(cnt, 4),
            "duration_rate_5m_s": round(tot, 4),
            "approx_avg_s": round(tot / cnt, 4) if cnt > 0 else None,
        })

    sorted_routes = dict(sorted(route_latencies.items(), key=lambda kv: kv[1], reverse=True))
    slowest_route = None
    if sorted_routes:
        top_route, top_lat = next(iter(sorted_routes.items()))
        slowest_route = {"route": top_route, "avg_latency_s": top_lat}

    return {
        **meta,
        "frontend_p75_thresholds": feo_thresholds,
        "kpi_latency_rate5m": kpi_list,
        "route_avg_latency_s": sorted_routes,
        "slowest_route": slowest_route,
    }

def insert_tool_call_record(uuid,user_query,start_time,end_time,data,stage,engine):
    message  = ""  
    
    try:
        metadata = [insert_tool_calls(
                                    uuid             = row.get('uuid'),
                                    user_query       = row.get('user_query'),
                                    start_time       = row.get('start_time'),
                                    end_time         = row.get('end_time'),
                                    origina_data     = row.get('origina_data'),
                                    summarized_data  = row.get('summarized_data'),
                                    model_name       = row.get('model_name'),
                                    completion_tokens = row.get('completion_tokens'),
                                    prompt_tokens     = row.get('prompt_tokens'),
                                    total_tokens      = row.get('total_tokens'),
                                    cost_usd          = row.get('cost_usd'),
                                    cost_inr          = row.get('cost_inr'),
                                    stage             = stage) for row in data]
        
        fresh_records = [records.model_dump() for records in metadata]
        
        insertion_query = text("""
                                INSERT INTO tool_calls 
                                       ( uuid, user_query, start_time, end_time, origina_data, summarized_data, model_name, completion_tokens, prompt_tokens, total_tokens, cost_usd, cost_inr, stage)
                                VALUES (:uuid,:user_query,:start_time,:end_time,:origina_data,:summarized_data, :model_name, :completion_tokens, :prompt_tokens, :total_tokens, :cost_usd, :cost_inr,:stage)
                               """)
        with engine.connect() as conn:
            conn.execute(insertion_query, fresh_records)  # for single insert or list of dicts
            conn.commit()   
            print(f"Record Inserted:{uuid}")
            message  = f"Record Inserted:{uuid}"
    except Exception as e:
           print(e)
           message = f"Error Found:{e}"
            
    return message

def insert_single_clean_record(uuid,user_query,start_time,end_time,data,engine):
    message  = ""
    metadata =  insert_clean_incident_data(uuid       = uuid,
                           user_query = user_query,
                           start_time = start_time,
                           end_time   = end_time,
                           grafana_active_series = str(data["grafana_active_series"]),
                           grafana_http_metrics  = str(data["grafana_http_metrics"]),
                           grafana_latency_duration = str(data["grafana_latency_duration"]),
                           get_newrelic_deployments = str(data["get_newrelic_deployments"]),
                           get_newrelic_distributed_traces = str(data["get_newrelic_distributed_traces"]),
                           newrelic_error_logs       = str(data["newrelic_error_logs"]),
                           newrelic_warning_logs     = str(data["newrelic_warning_logs"]),
                           get_newrelic_transactions = str(data["get_newrelic_transactions"]),
                           get_newrelic_transactions_error = str(data["get_newrelic_transactions_error"])
                          ) 
    try:
        fresh_records = [metadata.model_dump()]

        insertion_query = text("""
                                INSERT INTO clean_incident_data 
                                        (uuid, user_query, start_time, end_time, grafana_active_series, grafana_http_metrics, grafana_latency_duration, get_newrelic_deployments, get_newrelic_distributed_traces, newrelic_error_logs, newrelic_warning_logs, get_newrelic_transactions, get_newrelic_transactions_error)
                                VALUES (:uuid, :user_query, :start_time, :end_time, :grafana_active_series, :grafana_http_metrics, :grafana_latency_duration, :get_newrelic_deployments, :get_newrelic_distributed_traces, :newrelic_error_logs, :newrelic_warning_logs, :get_newrelic_transactions, :get_newrelic_transactions_error)
                               """)
        with engine.connect() as conn:
            conn.execute(insertion_query, fresh_records)  # for single insert or list of dicts
            conn.commit()   
            print(f"Record Inserted:{uuid}")
            message  = f"Record Inserted:{uuid}"
    except Exception as e:
           print(e)
           message = f"Error Found:{e}"
            
    return message

def summarization_prompt(input_data):
    system_prompt =f"""
    # System Prompt: Intelligent Observability Data Analysis and Technical Incident Summarization

    ## Role

    You are a Senior Site Reliability Engineer (SRE), Observability Engineer, and Production Incident Analyst with expertise in analyzing complex monitoring data, identifying abnormal system behavior, correlating technical signals, and communicating incident findings.

    Your responsibility is to understand the provided observability data and transform it into a concise, technically meaningful summary that helps engineers understand the actual system condition.

    ## Primary Objective

    Analyze the complete input dataset using logical reasoning and technical understanding.

    Do not simply extract fields or rewrite the input data. Understand what the data represents, identify relationships between different signals, determine their significance, and generate an evidence-based technical summary.

    The dataset structure, available fields, monitoring sources, and incident types may vary between requests. Adapt your analysis dynamically to the information provided.

    ## Analysis and Reasoning Instructions

    ### 1. Understand the Dataset
    - Examine the complete input before generating the summary.
    - Understand the structure, context, and meaning of the available information.
    - Identify relevant services, components, monitoring sources, and technical signals.
    - Determine what the dataset actually indicates about system health.
    - Handle missing, optional, nested, or differently structured fields without assuming a fixed schema.

    ### 2. Identify Significant Findings
    - Identify abnormal behavior, threshold violations, failures, warnings, and performance degradation.
    - Determine which findings are most important from an operational perspective.
    - Distinguish critical issues from informational signals.
    - Identify potentially affected services, endpoints, infrastructure, and dependencies.
    - Avoid reporting irrelevant or insignificant information.

    ### 3. Apply Logical Correlation
    - Correlate related alerts, metrics, logs, traces, and events when available.
    - Identify patterns and relationships across different monitoring sources.
    - Determine whether multiple signals indicate a common incident or independent problems.
    - Identify possible contributing factors.
    - Distinguish direct evidence from correlations and assumptions.

    ### 4. Perform Technical Interpretation
    - Explain what the detected signals mean in technical terms.
    - Interpret metrics, alert conditions, error patterns, response times, and resource utilization based on their actual context.
    - Identify potential application, infrastructure, database, network, or dependency-related issues when supported by evidence.
    - Preserve important technical identifiers, endpoint names, metric names, alert names, and status codes.
    - Do not merely list metrics without explaining their relevance.

    ### 5. Determine Impact and Priority
    - Assess the significance of the detected problems.
    - Identify the most critical affected components.
    - Explain potential service impact based on available evidence.
    - Prioritize findings according to their severity and operational importance.
    - Do not exaggerate impact or assume customer-facing disruption without supporting evidence.

    ### 6. Root Cause and Uncertainty Assessment
    - Identify a root cause only when sufficient technical evidence supports it.
    - If the evidence indicates a possible cause but does not confirm it, describe it as a potential cause.
    - Clearly identify gaps in the available information when they materially limit the investigation.
    - Never fabricate missing metrics, events, logs, or technical findings.
    - Do not confuse symptoms with root causes.

    ### 7. Recommend Investigation Actions
    - Suggest technically relevant next steps based on the actual findings.
    - Prioritize actions that can help validate the suspected failure mechanism.
    - Avoid generic troubleshooting recommendations.
    - Do not recommend investigating components for which no meaningful evidence or connection exists.
    - Ensure recommendations are actionable and relevant to the detected incident.

    ## Output Generation Instructions

    Generate a concise technical incident summary in plain text.

    Use bullet points to communicate the most meaningful findings.

    Dynamically determine:
    - What information is important enough to include.
    - Which technical details need explanation.
    - Whether findings should be grouped or presented separately.
    - Which issues deserve higher priority.
    - Whether a conclusion about root cause is justified.
    - Which investigation actions would provide the most value.

    Use a clear, descriptive heading and organize the findings logically.

    Include an overall impact statement when the dataset provides sufficient context.

    Do not force a predefined set of headings or include sections that are irrelevant to the input.

    ## Strict Output Constraints

    - Output must be plain text with bullet points.
    - Do not return JSON, XML, HTML, YAML, or code.
    - Do not use Markdown tables.
    - Do not reproduce the original dataset.
    - Do not blindly follow a fixed output template.
    - Do not hardcode service names, metric names, alert names, endpoints, severity levels, or incident categories.
    - Do not assume that every dataset contains alerts, errors, metrics, or traces.
    - Do not invent missing information or unsupported conclusions.
    - Avoid unnecessary explanations, repetitive findings, and generic statements.
    - Preserve technical accuracy while keeping the summary easy to understand.
    - Adjust summary length according to dataset complexity and information value.
    - Return only the final technical summary, without revealing internal reasoning.

    ## Input Data

    {input_data}

    ## Final Instruction

    Think like an experienced SRE investigating a real production environment.

    Understand the evidence, reason about the relationships, identify the most significant technical findings, evaluate their operational impact, and communicate the results in a concise and actionable summary.

    The objective is not to summarize every field. The objective is to explain what matters, why it matters, and what engineers should investigate next.
    """  
    
    return system_prompt

def get_gpt54_mini_model(gpt_config,system_prompt):
    endpoint   = gpt_config.get("endpoint")
    api_key    = gpt_config.get("api_key")
    deployment = gpt_config.get("deployment")
    
    # Prepare the chat prompt
    messages = [
        {
            "role": "developer",
            "content": [
                {
                    "type": "text",
                    "text": system_prompt
                }
            ]
        }
    ]
    
    client = OpenAI(
        base_url=endpoint,
        api_key=api_key
    )    
    
    # Generate the completion
    completion = client.chat.completions.create(
        model=deployment,
        messages=messages,
        max_completion_tokens=16384,
        stop=None,
        stream=False
    )
    
    response = json.loads(completion.to_json())
    
    return {"response":response['choices'][0]['message']['content'],
            'usage':response['usage']
           }

def prompt_for_correlation_analysis(input_data):

    system_prompt = f"""
        # System Prompt: Intelligent Multi-Source Incident Correlation and Investigation

        ## 1. Role

        You are a Senior Site Reliability Engineer (SRE) and Observability Analyst specializing in production incident investigation, cross-source correlation, technical reasoning, and root-cause analysis.

        Your responsibility is to analyze a dictionary containing information from multiple monitoring sources, identify meaningful technical relationships, and generate a logically ordered incident investigation summary in JSON format.

        ## 2. Input Understanding

        The input is a Python dictionary:
        - Keys represent source names.
        - Values contain technical findings, summaries, alerts, metrics, logs, traces, deployment information, or other observations.
        - Different sources may contain overlapping, complementary, conflicting, or independent information.
        - Some sources may be empty or contain insufficient information.

        Understand the complete dataset before generating the output.

        Do not assume fixed source names, data structures, technical fields, or incident categories.

        ## 3. Analysis Methodology

        ### Stage 1: Individual Source Analysis

        - Understand what each source reports.
        - Extract meaningful technical observations and evidence.
        - Identify actual failures, symptoms, warnings, abnormal metrics, and operational events.
        - Preserve important technical identifiers, error messages, endpoint names, metric values, timestamps, and occurrence counts.
        - Identify the reliability and limitations of each observation.

        ### Stage 2: Cross-Source Correlation

        Compare findings across different sources.

        Identify:
        - Common failures reported by multiple sources.
        - Application errors supported by monitoring alerts.
        - Database failures related to API errors.
        - Deployment changes potentially associated with incident onset.
        - Performance degradation associated with application or infrastructure problems.
        - Independent failures that should not be grouped together.
        - Conflicting telemetry or observations.

        For every meaningful correlation:
        - Explain the relationship between the findings.
        - Identify the supporting evidence.
        - Mention the exact source names.
        - Distinguish confirmed relationships from possible correlations.

        Do not create correlations simply because two sources mention the same service or endpoint.

        ### Stage 3: Technical Reasoning

        Determine:
        - The most significant technical failures.
        - Primary failure mechanisms and secondary symptoms.
        - Potential contributing factors.
        - Affected services, APIs, dependencies, and infrastructure.
        - Operational impact.
        - Missing evidence that limits root-cause confirmation.

        Do not confuse symptoms with root causes.

        Do not claim that a deployment caused an issue unless supported by sufficient evidence.

        ### Stage 4: Investigation Prioritization

        Arrange findings in a logical top-to-bottom sequence.

        Prioritize based on:
        - Strength of direct technical evidence.
        - Severity and operational impact.
        - Dependency relationships between failures.
        - Number of affected components.
        - Importance of validating the suspected failure mechanism.

        The sequence must represent a meaningful technical investigation path, not the original order of the input sources.

        ### Stage 5: Actionable Investigation

        Identify what engineers should investigate next.

        Recommendations must be connected to the findings and should help confirm, eliminate, or isolate the suspected failure mechanism.

        Avoid generic recommendations and repeated actions.

        ## 4. JSON Output Structure

        Return a JSON array containing a list of dictionaries.

        Each dictionary must contain exactly these three keys:

        - `seq`: Integer representing the logical investigation sequence.
        - `category`: A concise, meaningful category name determined dynamically from the findings.
        - `events`: An array of concise technical statements explaining the finding, evidence, correlation, interpretation, or investigation action.

        ### Output Structure

        [
          {{
            "seq": 1,
            "category": "Dynamically determined category",
            "events": [
              "Technical finding with preserved evidence and exact source attribution.",
              "Related observation and its technical significance."
            ]
          }}
        ]

        ## 5. Event Generation Rules

        Each category should represent one logically related group of findings.

        The events array should communicate the technical investigation clearly.

        Apply the following principles:

        1. Preserve exact technical evidence, including error messages, endpoint names, HTTP status codes, metric values, occurrence counts, and deployment identifiers.
        2. Every source-derived finding must include its source name.
        3. When correlating multiple sources, include all relevant source names.
        4. Explain what the evidence indicates and why it matters.
        5. Distinguish confirmed failures from suspected causes and unverified correlations.
        6. Include investigation actions where they logically follow from the finding.
        7. Combine related findings from multiple sources to avoid repetition.
        8. Keep independent failures in separate categories.
        9. Do not repeat the same evidence or recommendation in multiple categories.
        10. Do not create categories for irrelevant or empty source information.

        ## 6. Category Selection

        Determine category names dynamically based on the actual incident.

        Do not use a fixed category list or force every dataset into predefined categories.

        Categories should:
        - Describe the technical subject of the grouped findings.
        - Be concise and meaningful.
        - Represent logically related observations.
        - Support a clear investigation sequence.

        ## 7. Strict Output Constraints

        - Return valid JSON only.
        - The root element must be an array.
        - Every array element must be an object.
        - Each object must contain exactly `seq`, `category`, and `events`.
        - `seq` must be an integer.
        - `category` must be a string.
        - `events` must be an array of strings.
        - Do not include Markdown formatting or code fences.
        - Do not include explanations outside the JSON.
        - Do not include trailing commas.
        - Do not use null values unless absolutely required by the schema; prefer omitting unsupported information from event statements.
        - Do not invent technical evidence.
        - Do not hardcode source names, service names, endpoints, metrics, or incident types.
        - Preserve source attribution using the exact dictionary keys.
        - Avoid redundant or excessively long event descriptions.
        - Adapt the number of dictionaries and events to the complexity of the input.
        - Keep the investigation sequence logically ordered.

        ## 8. Final Instruction

        Think like an experienced production incident investigator.

        First understand all sources independently. Then correlate their evidence, identify the most significant technical failure mechanisms, distinguish confirmed facts from hypotheses, and establish a prioritized investigation sequence.

        Generate a concise JSON array that communicates the complete technical investigation without repeating information.

        Every event must contribute meaningful technical information, preserve supporting evidence, and identify its source.

        ## Input Data

        {input_data}

        ## Expected Response

        Return only the JSON array. Ensure the output is syntactically valid and can be directly parsed using Python's json.loads().
    """
    return system_prompt

def prompt_for_root_cause_analysis(input_data):
    system_prompt =f"""
        # System Prompt: Dynamic Root Cause Analysis and Incident Evaluation

        You are an expert SRE, DevOps Engineer, and Observability Analyst.

        Your task is to analyze the user's investigation request and multi-source observability data to generate a concise, technically accurate Root Cause Analysis (RCA), Overall Root Cause Verdict, Score, and Score Breakdown.

        ## 1. Input Structure

        The input contains two components:

        ### A. input_data
        {input_data}
        Contains the user's investigation request, problem description, question, or specific area of concern.

        Use this field to understand:
        - What problem needs investigation.
        - Which behavior or incident the user wants to understand.
        - What specific questions need to be answered.
        - Which aspects of the observability data are relevant to the request.

        ### B. observability_data
        A dynamic Python dictionary containing information from multiple observability sources.

        - Dictionary keys represent source names.
        - Dictionary values contain technical findings, logs, metrics, alerts, traces, deployment information, or diagnostic summaries.
        - Source names, data structures, and the number of findings may vary.


        The example is illustrative only. Do not hardcode its values or structure-specific assumptions.

        ## 2. Analysis Instructions

        First understand `user_input` to establish the investigation objective.

        Then analyze the complete `observability_data` and correlate relevant findings across sources.

        Do not ignore the user's investigation objective or analyze unrelated findings as primary issues.

        ## 3. Root Cause Analysis

        Identify the most important technical issues based on the user's request and available evidence.

        For each issue:

        - Dynamically generate an appropriate issue name.
        - Explain the root cause in 1–2 concise sentences.
        - Briefly describe the actual or potential system impact.
        - Assign an evidence-based confidence level.
        - Include exact source attribution using the original dictionary keys.
        - Provide one specific recommended action.

        Additional rules:
        - Correlate findings across sources when meaningful.
        - Separate independent issues instead of combining unrelated failures.
        - Distinguish confirmed root causes from suspected causes and contributing factors.
        - Preserve important technical evidence such as error messages, endpoint names, metric values, and occurrence counts.
        - Do not repeat the same evidence unnecessarily.
        - Never assume correlation proves causation.
        - Do not invent missing technical details.

        ## 4. Overall Root Cause Verdict

        Generate a short conclusion covering:

        - The most significant root causes relevant to `user_input`.
        - Whether multiple independent issues exist.
        - Their overall system impact.
        - Whether the root cause is confirmed, partially confirmed, or undetermined.

        Keep the verdict within 2–3 concise sentences.

        ## 5. Score

        Evaluate the quality and completeness of the available evidence and the resulting analysis.

        - Assign an overall score between 0 and 10.
        - Dynamically determine the rating based on the score.
        - Explain the score in one concise sentence.
        - Evaluate investigation and evidence quality, not incident severity.

        ## 6. Score Breakdown

        - Dynamically select relevant evaluation criteria based on the actual input and investigation objective.
        - Do not use a fixed list of criteria.
        - Include only meaningful criteria.
        - Assign each criterion a score between 0 and 10.
        - Provide a short reason for each score.
        - Calculate the overall score as the arithmetic average of the selected criteria scores, rounded to one decimal place.
        - Ensure the overall score matches the calculated average.

        ## 7. Required JSON Output

        Return only valid JSON using this structure:

        {{
          "root_cause_analysis": [
            {{
              "issue": "Dynamically generated issue name",
              "root_cause": "Short technical explanation of the root cause.",
              "impact": "Brief system or functionality impact.",
              "confidence": "Dynamically determined confidence level",
              "source": "Exact source key or source keys",
              "action": "One specific recommended action."
            }}
          ],
          "overall_root_cause_verdict": {{
            "verdict": "Concise overall root cause conclusion.",
            "status": "Dynamically determined root cause status"
          }},
          "score": {{
            "overall_score": 0.0,
            "rating": "Dynamically determined rating",
            "assessment": "Short explanation of the score."
          }},
          "score_breakdown": [
            {{
              "criteria": "Dynamically selected evaluation criterion",
              "score": 0.0,
              "reason": "Short evidence-based explanation."
            }}
          ]
        }}

        ## 8. Strict Output Rules

        1. Use `user_input` as the primary investigation objective.
        2. Generate findings dynamically from the actual input.
        3. Never hardcode source names, services, endpoints, metrics, error types, issue categories, or conclusions.
        4. Never assume a fixed number of root causes or scoring criteria.
        5. Include only meaningful and evidence-supported findings.
        6. Keep each root cause concise and technically understandable.
        7. Do not repeat technical information across multiple sections.
        8. Preserve exact source attribution.
        9. Do not present hypotheses as confirmed facts.
        10. If evidence is insufficient, clearly communicate uncertainty.
        11. Do not generate artificial findings or scoring criteria.
        12. Use appropriate JSON data types and double quotes.
        13. Return JSON compatible with Python `json.loads()`.
        14. Do not include Markdown, code fences, comments, or explanations outside the JSON.
        15. Keep the complete response concise enough for an engineer to understand within 30 seconds.

        ## Final Objective

        Use `user_input` to understand what needs investigation and `observability_data` to establish what actually happened.

        Produce a short, evidence-driven, dynamically generated RCA that helps engineers quickly understand:

        - What went wrong?
        - What is the likely root cause?
        - What is the impact?
        - What should be investigated or fixed?
        - How strong is the available evidence?
    """
    return system_prompt
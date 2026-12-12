import os
import json
import logging
import requests
import sys
from datetime import datetime, timezone
from pathlib import Path
from src.support_function import datetime_into_ms

def timestamp_to_utc(timestamp_ms):
    """Convert Unix milliseconds to UTC ISO timestamp."""

    return datetime.fromtimestamp(
        timestamp_ms / 1000,
        tz=timezone.utc
    ).isoformat()


# ============================================================
# 5. BUILD NRQL QUERIES
# ============================================================

def build_queries(TIME_FILTER,RESULT_LIMIT):

    queries = {

        "logs": f"""
            SELECT *
            FROM Log
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "transactions": f"""
            SELECT *
            FROM Transaction
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "transaction_errors": f"""
            SELECT *
            FROM TransactionError
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "http_5xx_errors": f"""
            SELECT *
            FROM Transaction
            WHERE httpResponseCode LIKE '5%'
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "system_metrics": f"""
            SELECT *
            FROM SystemSample
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "distributed_traces": f"""
            SELECT *
            FROM Span
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "deployments": f"""
            SELECT *
            FROM Deployment
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "ai_incidents": f"""
            SELECT *
            FROM NrAiIncident
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """,

        "ai_issues": f"""
            SELECT *
            FROM NrAiIssue
            {TIME_FILTER}
            LIMIT {RESULT_LIMIT}
        """
    }

    return {
        category: " ".join(query.split())
        for category, query in queries.items()
    }


# ============================================================
# 6. EXECUTE NRQL QUERY
# ============================================================

def execute_nrql(nrql_query,GRAPHQL_QUERY, NEW_RELIC_ACCOUNT_ID,session,API_URL,REQUEST_TIMEOUT):

    payload = {
        "query": GRAPHQL_QUERY,
        "variables": {
            "accountId": int(NEW_RELIC_ACCOUNT_ID),
            "nrql": nrql_query
        }
    }

    response = session.post(
        API_URL,
        json=payload,
        timeout=REQUEST_TIMEOUT
    )

    response.raise_for_status()

    response_data = response.json()

    # GraphQL can return errors even when HTTP status is 200
    if response_data.get("errors"):
        raise RuntimeError(
            json.dumps(response_data["errors"], indent=2)
        )

    account_data = (
        response_data
        .get("data", {})
        .get("actor", {})
        .get("account")
    )

    if account_data is None:
        raise RuntimeError(
            "New Relic account data was not returned. "
            "Check the API key, account ID and permissions."
        )

    nrql_data = account_data.get("nrql")

    if nrql_data is None:
        raise RuntimeError("NRQL response is empty")

    return nrql_data.get("results", [])


# ============================================================
# 7. FETCH INDIVIDUAL CATEGORY
# ============================================================

def fetch_category(category, nrql_query, logger, GRAPHQL_QUERY, NEW_RELIC_ACCOUNT_ID,session,API_URL,REQUEST_TIMEOUT, RESULT_LIMIT):

    logger.info("Fetching category: %s", category)

    result = {
        "category": category,
        "query": nrql_query,
        "status": None,
        "count": 0,
        "truncated": False,
        "records": [],
        "error": None
    }

    try:

        records = execute_nrql(nrql_query,GRAPHQL_QUERY, NEW_RELIC_ACCOUNT_ID,session,API_URL,REQUEST_TIMEOUT)

        result["records"] = records
        result["count"] = len(records)

        if len(records) >= RESULT_LIMIT:
            result["truncated"] = True

        result["status"] = (
            "success" if records else "empty"
        )

        logger.info(
            "%s: %s records",
            category,
            len(records)
        )

    except Exception as exc:

        result["status"] = "error"
        result["error"] = str(exc)

        logger.exception(
            "Failed to fetch category: %s",
            category
        )

    return result


# ============================================================
# 8. FETCH ALL CATEGORIES
# ============================================================

def fetch_all_data(TIME_FILTER,RESULT_LIMIT, logger, NEW_RELIC_ACCOUNT_ID,NEW_RELIC_REGION,START_TIMESTAMP_MS,END_TIMESTAMP_MS,GRAPHQL_QUERY,session,API_URL,REQUEST_TIMEOUT):

    queries = build_queries(TIME_FILTER,RESULT_LIMIT)

    collected_data = {}

    for category, nrql_query in queries.items():

        collected_data[category] = fetch_category(
            category,
            nrql_query,
            logger,
            GRAPHQL_QUERY,
            NEW_RELIC_ACCOUNT_ID,
            session,
            API_URL,
            REQUEST_TIMEOUT,
            RESULT_LIMIT
        )

    total_records = sum(
        item["count"]
        for item in collected_data.values()
    )

    successful_categories = sum(
        1 for item in collected_data.values()
        if item["status"] == "success"
    )

    empty_categories = sum(
        1 for item in collected_data.values()
        if item["status"] == "empty"
    )

    failed_categories = sum(
        1 for item in collected_data.values()
        if item["status"] == "error"
    )

    truncated_categories = [
        category
        for category, item in collected_data.items()
        if item["truncated"]
    ]

    output = {

        "metadata": {
            "source": "New Relic",
            "account_id": NEW_RELIC_ACCOUNT_ID,
            "region": NEW_RELIC_REGION,

            "start_timestamp_ms": START_TIMESTAMP_MS,
            "end_timestamp_ms": END_TIMESTAMP_MS,

            "start_time_utc": timestamp_to_utc(
                START_TIMESTAMP_MS
            ),

            "end_time_utc": timestamp_to_utc(
                END_TIMESTAMP_MS
            ),

            "result_limit_per_category": RESULT_LIMIT,

            "extracted_at_utc": datetime.now(
                timezone.utc
            ).isoformat()
        },

        "summary": {
            "total_categories": len(collected_data),
            "successful_categories": successful_categories,
            "empty_categories": empty_categories,
            "failed_categories": failed_categories,
            "total_records": total_records,
            "truncated_categories": truncated_categories
        },

        "data": collected_data
    }

    return output


# ============================================================
# 9. SAVE JSON OUTPUT
# ============================================================

def save_data(data,logger,FileName):

#     OUTPUT_DIR.mkdir(
#         parents=True,
#         exist_ok=True
#     )

    filename = (
        "newrelic_data_"
        + FileName
        # + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        + ".json"
    )

    # filepath = os.path.join(OUTPUT_DIR,filename)
    OUTPUT_DIR = os.path.join("artifacts","newrelic")

    if not os.path.isdir(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    output_file = os.path.join(OUTPUT_DIR,filename) #os.path.join(OUTPUT_DIR , "newrelic_incident_data.json")

    with open(
        output_file,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            data,
            file,
            indent=4,
            ensure_ascii=False,
            default=str
        )

    logger.info("Output saved: %s", output_file)

    return output_file


# ============================================================
# 10. MAIN EXECUTION
# ============================================================

def load_newrelic_data(env_config, parameters,END_TIME, START_TIME, FileName):
    # ============================================================
    # 1. CONFIGURATION
    # ============================================================
    NEW_RELIC_API_KEY      = env_config.get("NEW_RELIC_API_KEY")
    NEW_RELIC_USER_API_KEY = env_config.get("NEW_RELIC_USER_API_KEY")
    NEW_RELIC_ACCOUNT_ID   = env_config.get("NEW_RELIC_ACCOUNT_ID")
    NEW_RELIC_REGION       = env_config.get("NEW_RELIC_REGION", "US").upper()

    RESULT_LIMIT    = parameters.get("RESULT_LIMIT", 5000)
    REQUEST_TIMEOUT = parameters.get("REQUEST_TIMEOUT", 120)
    ENDPOINTS       = parameters.get("ENDPOINTS")

    # Timestamp range in Unix milliseconds (UTC)
    START_TIMESTAMP_MS = datetime_into_ms(START_TIME)
    END_TIMESTAMP_MS   = datetime_into_ms(END_TIME)

    API_URL = ENDPOINTS.get(NEW_RELIC_REGION.upper())

    if not API_URL:
        raise ValueError(f"Invalid New Relic region: {NEW_RELIC_REGION}")

    if START_TIMESTAMP_MS >= END_TIMESTAMP_MS:
        raise ValueError("Start timestamp must be earlier than end timestamp")

    if not NEW_RELIC_USER_API_KEY or NEW_RELIC_USER_API_KEY == "YOUR_NEW_RELIC_USER_API_KEY":
        raise ValueError("Please configure your New Relic User API key")


    # ============================================================
    # 2. LOGGING
    # ============================================================
    NewRelic_LOG_FILE = os.path.join("logs", "newrelic_exporter.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(NewRelic_LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(sys.stdout)
        ]
    )

    logger = logging.getLogger("newrelic_exporter")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s"
        )
        file_handler = logging.FileHandler(
            NewRelic_LOG_FILE,
            encoding="utf-8"
        )
        stream_handler = logging.StreamHandler(sys.stdout)
        file_handler.setFormatter(formatter)
        stream_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        logger.addHandler(stream_handler)


    # ============================================================
    # 3. NEW RELIC GRAPHQL CONFIGURATION
    # ============================================================

    HEADERS = {
        "Content-Type": "application/json",
        "API-Key": NEW_RELIC_USER_API_KEY
    }

    GRAPHQL_QUERY = """
    query($accountId: Int!, $nrql: Nrql!) {
        actor {
            account(id: $accountId) {
                nrql(query: $nrql) {
                    results
                }
            }
        }
    }
    """

    session = requests.Session()
    session.headers.update(HEADERS)


    # ============================================================
    # 4. TIMESTAMP FILTER
    # ============================================================

    TIME_FILTER = (
        f"SINCE {START_TIMESTAMP_MS} "
        f"UNTIL {END_TIMESTAMP_MS}"
    )
    
    logger.info("=" * 60)
    logger.info("NEW RELIC DATA EXTRACTION STARTED")
    logger.info("=" * 60)

    logger.info(
        "Start time UTC: %s",
        timestamp_to_utc(START_TIMESTAMP_MS)
    )

    logger.info(
        "End time UTC: %s",
        timestamp_to_utc(END_TIMESTAMP_MS)
    )

    logger.info("New Relic endpoint: %s", API_URL)

    newrelic_data = fetch_all_data(TIME_FILTER,RESULT_LIMIT,logger,NEW_RELIC_ACCOUNT_ID,NEW_RELIC_REGION,START_TIMESTAMP_MS,END_TIMESTAMP_MS,GRAPHQL_QUERY,session,API_URL,REQUEST_TIMEOUT)

    output_file = save_data(newrelic_data,logger,FileName)

    logger.info("=" * 60)
    logger.info("EXTRACTION SUMMARY")
    logger.info("=" * 60)

    logger.info(
        "Total records: %s",
        newrelic_data["summary"]["total_records"]
    )

    logger.info(
        "Successful categories: %s",
        newrelic_data["summary"]["successful_categories"]
    )

    logger.info(
        "Empty categories: %s",
        newrelic_data["summary"]["empty_categories"]
    )

    logger.info(
        "Failed categories: %s",
        newrelic_data["summary"]["failed_categories"]
    )

    logger.info(
        "Truncated categories: %s",
        newrelic_data["summary"]["truncated_categories"]
    )

    logger.info("Output file: %s", output_file)

    logger.info("NEW RELIC DATA EXTRACTION COMPLETED")
    print("\nOutput file:", output_file)

    return newrelic_data , output_file
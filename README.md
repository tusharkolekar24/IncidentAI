# IncidentAI -- LLM-Powered Incident Analysis & Observability

## 1. Project Overview

**IncidentAI** is an automated incident investigation and analysis
system that collects observability data from Grafana and New Relic,
processes the collected information, and uses Large Language Models
(LLMs) to summarize evidence, correlate events, and identify potential
root causes.

The workflow orchestrates data collection and analysis stages so that an
incident can be investigated through a single execution using a
`track_id`, user query, and time range.

The objective is to reduce manual effort during incident investigation
by bringing relevant metrics, logs, deployment events, traces, and
transaction information into one analysis pipeline.

## 2. Key Capabilities

-   Collect observability data from Grafana and New Relic.
-   Run independent data-collection tasks in parallel.
-   Consolidate and persist collected incident data.
-   Summarize available observability results using an LLM.
-   Correlate evidence across available data sources.
-   Perform root-cause analysis using the investigation context and
    collected evidence.
-   Store summarization, correlation, and root-cause results separately.
-   Track LLM usage, including prompt tokens, completion tokens, total
    tokens, and estimated cost.
-   Retrieve analysis records through FastAPI endpoints using a tracking
    ID and analysis stage.
-   Visualize the orchestrated workflow as a Mermaid PNG diagram.

## 3. High-Level Architecture

The workflow follows this execution pattern:

1.  Load the incident request and tracking information.
2.  Collect Grafana and New Relic data concurrently.
3.  Wait for the collection branches to complete.
4.  Upload the consolidated clean incident dataset.
5.  Summarize the available observability data.
6.  Run correlation analysis and persist its result.
7.  Run root-cause analysis and persist its result.
8.  Persist the summarization result.
9.  Complete the workflow.

### Workflow Diagram

The workflow diagram below represents the orchestration implemented in
the project.

<img width="1846" height="887" alt="workflow-IncidentAI" src="https://github.com/user-attachments/assets/63e04e63-15fe-4555-ba4b-2e7a1e4bdfaf" />


> Update the image path if you store the workflow diagram in a different
> location. The diagram can be regenerated from the workflow graph.

## 4. Workflow Execution Details

### Stage 1 -- Load Incident Data

**Node:** `load_data`

Initializes the investigation using the incident request and its
tracking information.

The workflow uses the incident context, including:

-   `track_id` / incident UUID
-   `user_query`
-   `start_time`
-   `end_time`

The tracking ID is used to associate collected data and subsequent
analysis results with the same investigation.

### Stage 2 -- Observability Data Collection

After loading the incident context, the workflow launches independent
collection tasks.

  -----------------------------------------------------------------------
  Workflow node                       Data collected
  ----------------------------------- -----------------------------------
  `grafana_active_series`             Active Prometheus/Grafana metric
                                      series and relevant metric
                                      information

  `grafana_http_metrics`              HTTP-related metrics

  `grafana_latency_duration`          Request-rate and latency/duration
                                      information

  `newrelic_deployments`              Deployment events and deployment
                                      context

  `newrelic_distributed_traces`       Distributed trace information

  `newrelic_logs`                     New Relic log records

  `newrelic_transactions`             Transaction information

  `newrelic_transactions_error`       Transaction error information
  -----------------------------------------------------------------------

These collection tasks are independent branches in the orchestration.
Their results are combined before the clean dataset is uploaded.

**Note:** Actual data availability depends on the incident time range,
configured integrations, and the telemetry returned by each source.

### Stage 3 -- Clean Dataset Persistence

**Node:** `upload_clean_dataset`

Consolidates the collected observability information and stores the
clean incident dataset.

The node uses the incident tracking information to associate the dataset
with the correct investigation.

The implementation also handles an existing record for the same tracking
ID before inserting the updated dataset.

### Stage 4 -- Data Summarization

**Node:** `data_summarization`

Processes the available observability source results and generates
concise LLM-based summaries.

The implementation checks which sources contain records:

-   Sources with records are submitted for summarization.
-   Sources without records receive an empty summary response.
-   Available source summaries are stored in the workflow state.

The summarization tasks can execute concurrently using Python's
`ThreadPoolExecutor`, with a configurable worker limit.

This stage converts raw telemetry into more manageable information for
subsequent analysis.

### Stage 5 -- Correlation Analysis

**Node:** `correlation_analysis`

Uses the summarized observability information and incident context to
identify relationships between findings.

The analysis can consider evidence such as:

-   Related errors across services or endpoints.
-   Metric anomalies and application errors.
-   Deployment events and changes in application behavior.
-   Similar or related failures across observability sources.
-   Timing relationships between observed events.

Correlation indicates a relationship between observations; it does not
automatically prove that one event caused another.

**Persistence node:** `insert_correlation_details`

Stores the correlation analysis result.

### Stage 6 -- Root-Cause Analysis

**Node:** `root_cause_analysis`

Uses the incident objective, summarized findings, and correlation
evidence to identify likely root causes.

The analysis should distinguish:

-   Directly observed errors.
-   Evidence-supported root causes.
-   Possible contributing factors.
-   Symptoms and downstream impact.
-   Hypotheses that still require verification.

**Persistence node:** `insert_root_cause_details`

Stores the root-cause analysis result.

### Stage 7 -- Summarization Persistence

**Node:** `insert_sumarization_details`

Stores the LLM-generated source summaries and associated processing
information.

The workflow diagram shows this persistence branch running after
`data_summarization`, independently of the correlation and root-cause
analysis branches.

### Stage 8 -- Workflow Completion

The workflow reaches its end node after the required analysis and
persistence branches have completed.

Each execution is associated with its tracking ID, allowing the results
of the investigation stages to be retrieved later.

## 5. Technology Stack

The following technologies are reflected in the current implementation
and workflow.

  -----------------------------------------------------------------------
  Technology                          Purpose
  ----------------------------------- -----------------------------------
  Python                              Main application and workflow
                                      implementation

  FastAPI                             REST API layer

  LangGraph                           Workflow orchestration and
                                      execution graph

  OpenAI GPT-5.4-mini                 LLM-based summarization and
                                      analysis, as configured in the
                                      current implementation

  Grafana / Prometheus                Metrics and observability data
                                      collection

  New Relic                           Logs, deployments, traces, and
                                      transaction data

  SQLAlchemy                          Database access and persistence

  PostgreSQL                          Relational storage for incident and
                                      analysis records

  ThreadPoolExecutor                  Concurrent execution of independent
                                      summarization requests
  -----------------------------------------------------------------------

## 6. Data Persistence

The project stores incident data and analysis outputs in database
tables.

The implementation discussed in this project includes the following data
areas:

  -----------------------------------------------------------------------
  Table                               Purpose
  ----------------------------------- -----------------------------------
  `raw_incident_data`                 Stores collected raw Grafana and
                                      New Relic data

  `clean_incident_data`               Stores consolidated/cleaned
                                      incident data

  `summarize_incident_data`           Stores LLM-generated summaries and
                                      token/cost information

  `tool_calls`                        Stores stage-specific LLM/tool
                                      execution records
  -----------------------------------------------------------------------

### LLM Usage and Cost Tracking

The summarization persistence model includes fields for:

-   `model_name`
-   `completion_tokens`
-   `prompt_tokens`
-   `total_tokens`
-   `cost_usd`
-   `cost_inr`
-   `created_at`

These fields support tracking model usage and estimated LLM costs for
each stored analysis record.

## 7. API

The FastAPI application provides an endpoint to retrieve records for a
tracking ID and a selected processing stage.

### Get Tool Call Details

**Endpoint:**

``` http
GET /get_tool_call_detail
```

**Authentication:** Basic authentication through the application's
authentication dependency.

**Query parameters:**

  Parameter    Required   Description
  ------------ ---------- ----------------------------
  `track_id`   Yes        Incident tracking UUID
  `stage`      Yes        Analysis stage to retrieve

**Supported stage values:**

-   `correlation_analysis`
-   `root_cause_analysis`
-   `summarize_incident_data`

**Example request:**

``` http
GET /get_tool_call_detail?track_id=<TRACK_ID>&stage=correlation_analysis
```

**Other examples:**

``` http
GET /get_tool_call_detail?track_id=<TRACK_ID>&stage=root_cause_analysis
```

``` http
GET /get_tool_call_detail?track_id=<TRACK_ID>&stage=summarize_incident_data
```

The endpoint queries the `tool_calls` table using both `uuid` and
`stage`, then returns the matching records.

### Example response shape

``` json
{
  "llm_call": [
    {
      "uuid": "<TRACK_ID>",
      "stage": "correlation_analysis"
    }
  ],
  "message": "Records fetched successfully."
}
```

The exact fields returned depend on the `insert_tool_calls` model and
the database record structure.

## 8. Workflow Execution and Logging

The workflow logs each node as it executes. A typical execution follows
this pattern:

``` text
load_data
    |
    +--> grafana_active_series
    +--> grafana_http_metrics
    +--> grafana_latency_duration
    +--> newrelic_deployments
    +--> newrelic_distributed_traces
    +--> newrelic_logs
    +--> newrelic_transactions
    +--> newrelic_transactions_error
    |
upload_clean_dataset
    |
data_summarization
    |
    +--> correlation_analysis
    |       |
    |       +--> insert_correlation_details
    |       |
    |       +--> root_cause_analysis
    |               |
    |               +--> insert_root_cause_details
    |
    +--> insert_sumarization_details
    |
END
```

Example execution log pattern:

``` text
-------- 1. load_grafana_data -------------
-------- 2. grafana_active_series -------------
-------- 3. grafana_http_metrics -------------
-------- 4. grafana_latency_duration -------------
-------- 5. get_newrelic_logs -------------
-------- 6. get_newrelic_transactions -------------
-------- 7. get_newrelic_transactions_error -------------
-------- 8. get_newrelic_distributed_traces -------------
-------- 9. get_newrelic_deployments -------------
-------- 10. upload_clean_dataset -------------
-------- 11. data_summarization -------------
-------- 13. correlation_analysis -------------
-------- 12. insert_sumarization_details -------------
-------- 14. insert_correlation_details -------------
-------- 15. root_cause_analysis -------------
-------- 16. insert_root_cause_details -------------
```

Because some branches run concurrently, log order can vary between
executions. Node numbers in log messages are labels and do not
necessarily represent strict execution order.

## 9. Project Setup

### Prerequisites

-   Python installed and available from the terminal.
-   PostgreSQL database.
-   Grafana/Prometheus access and credentials.
-   New Relic API access and credentials.
-   OpenAI API access and credentials.

### Install dependencies

Create and activate a virtual environment:

**Windows:**

``` bash
python -m venv venv
venv\Scripts\activate
```

Install the project dependencies:

``` bash
python -m pip install -r requirements.txt
```

If a dependency file is not available, create `requirements.txt` based
on the packages imported by the project.

### Configure environment variables

Configure the required credentials and connection settings using the
project's existing configuration mechanism (for example, environment
variables or a `.env` file).

Typical configuration categories include:

-   Database connection settings.
-   OpenAI API key and model configuration.
-   Grafana endpoint and authentication.
-   New Relic API key and region/endpoint settings.

Use the exact variable names expected by the project's configuration
code. Do not commit API keys, passwords, or other secrets to source
control.

### Run the application

Start the FastAPI application using the entry point configured in the
repository. For example, if the application object is named `app` in
`app.py`:

``` bash
uvicorn app:app --reload
```

Open the interactive API documentation at:

``` text
http://127.0.0.1:8000/docs
```

If the project uses a different entry point, module name, host, or port,
adjust the command accordingly.

## 10. Generate the Workflow Diagram

The workflow can be exported as a PNG using the graph visualization API:

``` python
import os

os.makedirs("artifacts", exist_ok=True)

image_data = llm_workflow_call.get_graph().draw_mermaid_png()

image_path = os.path.join(
    "artifacts",
    "llm_workflow.png"
)

with open(image_path, "wb") as file:
    file.write(image_data)

print(f"Workflow diagram saved: {image_path}")
```

The graph rendering may require the additional dependencies used by the
Mermaid rendering integration.

## 11. Error Handling and Operational Considerations

-   Handle unavailable telemetry sources without assuming that missing
    data means an incident is healthy.
-   Preserve source attribution when summarizing and correlating
    evidence.
-   Distinguish confirmed errors from hypotheses and correlation-only
    observations.
-   Handle individual LLM request failures so one source failure does
    not unnecessarily stop all other summaries.
-   Keep concurrent API requests within the configured provider rate
    limits.
-   Use parameterized SQL queries instead of constructing SQL with
    string interpolation.
-   Use database transactions when multiple related writes must succeed
    or fail together.
-   Avoid logging API keys, credentials, or sensitive incident data.
-   Monitor token usage, model cost, API latency, and workflow execution
    time.
-   Validate that all persistence branches complete successfully before
    reporting the investigation as fully stored.

## 12. Current Workflow Scope and Future Enhancements

The current implementation covers observability collection, clean-data
persistence, LLM summarization, correlation analysis, root-cause
analysis, and stage-based result retrieval.

Potential future enhancements include:

-   Add retries and timeout policies for external observability and LLM
    requests.
-   Add workflow-level execution status and per-node duration tracking.
-   Add structured error and failure status for each collection source.
-   Add an API endpoint to retrieve the complete incident investigation
    in one request.
-   Add evidence references to each root-cause finding.
-   Add configurable concurrency and rate-limit controls.
-   Add automated tests for workflow nodes and database operations.
-   Add dashboards for incident-analysis history, execution duration,
    and LLM cost.
-   Add human review/approval before treating an LLM-generated root
    cause as confirmed.

## 13. Project Summary

IncidentAI automates a multi-stage incident investigation workflow by
combining Grafana and New Relic observability data with LLM-based
analysis.

It collects telemetry, consolidates the evidence, generates source
summaries, identifies relationships between observations, and produces
root-cause analysis results. The outputs are persisted in PostgreSQL and
can be retrieved through authenticated FastAPI endpoints using an
incident tracking ID and analysis stage.

**The intended outcome is a consistent, traceable, and faster incident
investigation process that helps engineers understand what happened,
what evidence supports the findings, and what should be investigated or
resolved next.**

------------------------------------------------------------------------

## Notes for Repository Customization

Before publishing this README, verify and update:

1.  The actual repository directory structure and application entry
    point.
2.  The exact environment-variable names used by the configuration code.
3.  The actual database table schemas and column names.
4.  The exact response model returned by the API.
5.  The workflow diagram image location. This README currently
    references `docs/images/workflow-IncidentAI.webp`.
6.  Whether the project uses GPT-5.4-mini in every analysis node or only
    in selected LLM calls.

from pydantic import BaseModel, ConfigDict
from typing import Optional

class insert_raw_incident_data(BaseModel):
    uuid             : Optional[str]
    user_query       : Optional[str]
    start_time       : Optional[str]
    end_time         : Optional[str]
    newrelic_rawdata : Optional[str]
    grafana_rawdata  : Optional[str]

# class LoadIncidentRelatedData(BaseModel):
#     user_query       : Optional[str]
#     start_time       : Optional[str]
#     end_time         : Optional[str]

class LoadIncidentRelatedData(BaseModel):
    user_query: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "user_query": "Why did latency spike on the payment service?",
                    "start_time": "2026-11-28 18:30:00+00:00",
                    "end_time": "2026-11-28 20:50:00+00:00"
                }
            ]
        }
    )

class insert_clean_incident_data(BaseModel):
    uuid             : Optional[str]
    user_query       : Optional[str]
    start_time       : Optional[str]
    end_time         : Optional[str]
    grafana_active_series : Optional[str]
    grafana_http_metrics  : Optional[str]
    grafana_latency_duration : Optional[str]
    get_newrelic_deployments : Optional[str]
    get_newrelic_distributed_traces : Optional[str]
    newrelic_error_logs : Optional[str]
    newrelic_warning_logs : Optional[str]
    get_newrelic_transactions : Optional[str]
    get_newrelic_transactions_error : Optional[str]
        
class insert_tool_calls(BaseModel):
    uuid             : Optional[str]
    user_query       : Optional[str]
    start_time       : Optional[str]
    end_time         : Optional[str]
    origina_data     : Optional[str]
    summarized_data  : Optional[str]
    model_name       : Optional[str]
    completion_tokens : Optional[int]
    prompt_tokens     : Optional[int]
    total_tokens      : Optional[int]
    cost_usd          : Optional[float]
    cost_inr          : Optional[float]
    stage             : Optional[str]
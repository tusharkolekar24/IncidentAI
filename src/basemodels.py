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
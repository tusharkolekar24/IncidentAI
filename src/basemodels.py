from pydantic import BaseModel
from typing import Optional

class insert_raw_incident_data(BaseModel):
    uuid             : Optional[str]
    user_query       : Optional[str]
    start_time       : Optional[str]
    end_time         : Optional[str]
    newrelic_rawdata : Optional[str]
    grafana_rawdata  : Optional[str]
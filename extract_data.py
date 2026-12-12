import sys
import os
import json
from src.utility import DIAGNOSTIC_QUERIES, env_config_grafana, parameters_grafana, env_config_newrelic, parameters_newrelic, db_config
from src.grafana import load_grafana_data
from src.newrelic import load_newrelic_data
from src.support_function import unique_id, connect_to_database, insert_single_record, clean_artifacts
from datetime import datetime, timezone

user_input       = "Grafana and New Relic Data Extraction"

query            = user_input + " - " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
unique_id_info   = unique_id(query)
db_connection    = connect_to_database(db_config = db_config) 


# Contextual information for the data extraction
start_time       = "2026-11-28 18:30:00+00:00"
end_time         = "2026-11-28 20:50:00+00:00"
uuid_info        = unique_id_info  # Unique identifier for this extraction session

grafana_dataset, grafana_file = load_grafana_data(env_config = env_config_grafana, 
                            parameters = parameters_grafana, 
                            START_TIME=start_time, 
                            END_TIME=end_time, 
                            DIAGNOSTIC_QUERIES=DIAGNOSTIC_QUERIES, 
                            FileName=unique_id_info)

newrelic_dataset, newrelic_file = load_newrelic_data(env_config = env_config_newrelic,
                                      parameters = parameters_newrelic,
                                      END_TIME=end_time,
                                      START_TIME=start_time,
                                      FileName=unique_id_info
                            )

message = insert_single_record(uuid=uuid_info,
                               user_query=user_input, 
                               start_time=start_time,
                               end_time=end_time,
                               newrelic_rawdata=newrelic_dataset,
                               grafana_rawdata=grafana_dataset,
                               engine = db_connection)

print(f"message:\n{message}") 
clean_artifacts()                            
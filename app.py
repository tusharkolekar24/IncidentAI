import secrets
import os
import sys
import json
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from src.support_function import load_config


from src.utility import DIAGNOSTIC_QUERIES, env_config_grafana, parameters_grafana, env_config_newrelic, parameters_newrelic, db_config
from src.grafana import load_grafana_data
from src.newrelic import load_newrelic_data
from src.support_function import unique_id, connect_to_database, insert_single_record, clean_artifacts
from datetime import datetime, timezone
from src.basemodels import LoadIncidentRelatedData
from sqlalchemy import create_engine, text

app = FastAPI(title="Incident API", 
              description="API for managing incidents", 
              version="1.0.0")

security = HTTPBasic()

db_connection    = connect_to_database(db_config = db_config)

# Credentials (use environment variables in production)
get_config = load_config()

USERNAME = get_config.get("username", "")
PASSWORD = get_config.get("password", "")

def authenticate(credentials: HTTPBasicCredentials = Depends(security)):

    correct_username = secrets.compare_digest(
        credentials.username.encode("utf-8"),
        USERNAME.encode("utf-8")
    )

    correct_password = secrets.compare_digest(
        credentials.password.encode("utf-8"),
        PASSWORD.encode("utf-8")
    )

    if not (correct_username and correct_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Basic"}
        )

    return credentials.username

@app.post(
    "/gether_incident_records",
    tags=["Incident Management"],
    summary="Collect Relevant Records related to the Incident",
    description="This endpoint collects relevant records related to the incident from Grafana and New Relic based on the provided user query and time range. It requires basic authentication.",
    response_description="A message indicating the success of the record insertion.",
)
def gether_incident_records (json_data: LoadIncidentRelatedData, user: str = Depends(authenticate)):
    
    message = "Incident records collected and inserted successfully."
    
    json_data_dict   = json_data.model_dump()
    user_input       = json_data_dict.get("user_query", "")
    query            = user_input + " - " + datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    unique_id_info   = unique_id(query)
    db_connection    = connect_to_database(db_config = db_config)

    # Contextual information for the data extraction
    start_time       = json_data_dict.get("start_time")
    end_time         = json_data_dict.get("end_time")
    uuid_info        = unique_id_info  # Unique identifier for this extraction session

    output = {"message":message,
              "uuid": unique_id_info,
              "user_query": query,
              "start_time": start_time,
              "end_time": end_time}
    try:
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
    except Exception as e:
        message = f"An error occurred: {str(e)}"
        output["message"]= message
        db_connection    = connect_to_database(db_config = db_config)
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}") 

    return output     

@app.get("/get_relevant_records", 
         tags=["Incident Management"],
         summary="Collect Relevant Records related to the Incident",
         description="This endpoint collects relevant records related to the incident from Grafana and New Relic based on the provided user query and time range. It requires basic authentication.",
         response_description="A message indicating the success of the record insertion.",
)                  
def get_relevant_records (track_id: str, user: str = Depends(authenticate)):
    output = {"message": "Record Does not exist for the provided track_id."}
    try:
        db_connection    = connect_to_database(db_config = db_config)
        # Fetch the record from the database based on the provided track_id
        search_query = text(f"SELECT * FROM raw_incident_data WHERE uuid = '{track_id}'")
        print(f"Fetching record for track_id: {track_id}")
        with db_connection.connect() as conn:
            result = conn.execute(search_query)

            records = result.fetchall()
            # print(f"Records fetched: {records}")
            # print(f"Number of records fetched: {len(records)}")
            # print(search_query)
            if not records:
                message = f"No records found for track_id: {track_id}"

            if records:
                record = records[0]  # Assuming track_id is unique, fetch the first record
                output = {
                    "uuid": record.uuid,
                    "user_query": record.user_query,
                    "start_time": record.start_time,
                    "end_time": record.end_time,
                    "newrelic_rawdata": json.loads(record.newrelic_rawdata),
                    "grafana_rawdata": json.loads(record.grafana_rawdata),
                    "message": "Record fetched successfully."
                }

    except Exception as e:
        message = f"An error occurred while fetching records: {str(e)}"
        output = {"message": message}
        db_connection    = connect_to_database(db_config = db_config)
        raise HTTPException(status_code=500, detail=f"An error occurred while fetching records: {str(e)}")

    return output


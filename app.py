import secrets
import os
import sys
import json
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from src.functions import load_config
from src.llm_workflow import llm_workflow_call

from src.utility import DIAGNOSTIC_QUERIES, env_config_grafana, parameters_grafana, env_config_newrelic, parameters_newrelic, db_config
from src.grafana import load_grafana_data
from src.newrelic import load_newrelic_data
from src.functions import unique_id, connect_to_database, insert_single_record, clean_artifacts
from datetime import datetime, timezone
from src.basemodels import LoadIncidentRelatedData, insert_tool_calls
from sqlalchemy import create_engine, text
from typing import Literal
from fastapi import Query, Depends, HTTPException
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
        try:
            initial_state = {"graph_info":{"track_id":unique_id_info,"load_data":{}}}
            final_output  = llm_workflow_call.invoke(initial_state)
        except Exception as e:
            message = f"An error occurred: {str(e)}"
            print(message)  

    except Exception as e:
        message = f"An error occurred: {str(e)}"
        output["message"]= message
        db_connection    = connect_to_database(db_config = db_config)
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}") 

    return output     

@app.get(
    "/get_tool_call_detail",
    tags=["Incident Management"],
    summary="Collect Relevant Records related to the Incident",
    description="Fetch records based on track_id and stage.",
    response_description="Incident records for the requested stage."
)
def get_tool_call_detail(
    track_id: str,
    stage: Literal[
        "correlation_analysis",
        "root_cause_analysis",
        "summarize_incident_data"
    ] = Query(..., description="Select incident processing stage"),
    user: str = Depends(authenticate)
):
    try:
        db_connection = connect_to_database(db_config=db_config)

        search_query = text("""
            SELECT *
            FROM tool_calls
            WHERE uuid = :track_id
              AND stage = :stage
        """)

        print(f"Fetching record for track_id: {track_id}, stage: {stage}")

        with db_connection.connect() as conn:

            result = conn.execute(
                search_query,
                {
                    "track_id": track_id,
                    "stage": stage
                }
            )

            records = result.fetchall()

            # print("Records:", records)

            if not records:
                return {
                    "llm_call": [],
                    "message": f"No records found for track_id: {track_id} and stage: {stage}"
                }

            get_records = [
                insert_tool_calls(
                    uuid=row[1],
                    user_query=row[2],
                    start_time=row[3],
                    end_time=row[4],
                    origina_data=row[5],
                    summarized_data=row[6],
                    model_name=row[7],
                    completion_tokens=row[8],
                    prompt_tokens=row[9],
                    total_tokens=row[10],
                    cost_usd=row[11],
                    cost_inr=row[12],
                    stage=row[13]
                ).model_dump()
                for row in records
            ]

            return {
                "llm_call": get_records,
                "message": f"{len(get_records)} Records fetched successfully."
            }

    except Exception as e:
        print(f"get_tool_call_detail error: {e}")

        raise HTTPException(
            status_code=500,
            detail=f"An error occurred while fetching records: {str(e)}"
        )
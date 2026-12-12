import json
import pandas as pd
import numpy as np
import uuid
import os
from datetime import datetime, timezone, timedelta
from sqlalchemy.engine import URL
from sqlalchemy import create_engine, text
from src.basemodels import insert_raw_incident_data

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
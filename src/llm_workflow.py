from langgraph.graph import StateGraph, START, END
from IPython.display import Image, display
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import as_completed
from typing import Annotated, Dict, Literal
from typing_extensions import TypedDict
from src.utility import db_config, gpt_config
from src.functions import *

# Define a Reducer to merge dictionary update
def merge_info(left:Dict, right:Dict) -> Dict:
    # The combine update from parallel nodes into one dictionary
    return {**left,**right}


# ---------------------- 1. Setup Data and State ----------------------
class State(TypedDict):
    # Annoted tell LangGraph to use merge_info insted of overwriting
    graph_info : Annotated[Dict, merge_info]
        
# ---------------------- 2. Node Function (Your Original Functions) ----------------------
def load_data(state:State):
    print("-------- 1. load_grafana_data -------------")
    info     = state["graph_info"].copy()
    track_id = info['track_id']
    output   = dict()
    try:
        db_connection    = connect_to_database(db_config = db_config)

        # Fetch the record from the database based on the provided track_id
        search_query = text(f"SELECT * FROM raw_incident_data WHERE uuid = '{track_id}'")

        print(f"Fetching record for track_id: {track_id}")  
        
        with db_connection.connect() as conn:

            result = conn.execute(search_query)

            records = result.fetchall()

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
        print(f"Error Message: {e}")
            
    info["load_data"] = output

    return {"graph_info":info}

def grafana_active_series(state:State):
    print("-------- 2. grafana_active_series -------------")
    info = state["graph_info"].copy()
    try:
        sample_series_info              = [rows['metric'] for rows in info["load_data"]['grafana_rawdata']['diagnostics']['all_active_series']['sample_series']]
        info["grafana_active_series"]   = compress_grafana_errors(sample_series_info)
        
    except Exception as e:
           info["grafana_active_series"]= []
           print(e)
    return {"graph_info":info}

def grafana_http_metrics(state:State):
    print("-------- 3. grafana_http_metrics -------------")
    info = state["graph_info"].copy()
    try:
        diagnose = info["load_data"]['grafana_rawdata']['diagnostics']['http_metrics']['sample_series']
        info["grafana_http_metrics"]   = compress_grafana_http_request(diagnose)
    except Exception as e:
           info["grafana_http_metrics"]= []
           print(e)
    return {"graph_info":info}

def grafana_latency_duration(state:State):
    print("-------- 4. grafana_latency_duration -------------")
    info = state["graph_info"].copy()
    try:
        latency_info                     = info["load_data"]['grafana_rawdata']['diagnostics']['latency_duration_metrics']['sample_series']
        info["grafana_latency_duration"] = compress_grafana_latency_metrics(latency_info)
    except Exception as e:
           info["grafana_latency_duration"]= []
           print(e)
    return {"graph_info":info}

def newrelic_logs(state:State):
    print("-------- 5. get_newrelic_logs -------------")
    info = state["graph_info"].copy()
    try:
        info["newrelic_error_logs"]   = clean_error_logs(info["load_data"],'ERROR')
        info["newrelic_warning_logs"] = clean_error_logs(info["load_data"],'WARNING')
    except Exception as e:
           info["newrelic_error_logs"]= []
           info["newrelic_warning_logs"]= []
           print(e)
    return {"graph_info":info}


def newrelic_transactions(state:State):
    print("-------- 6. get_newrelic_transactions -------------")
    info = state["graph_info"].copy()
    try:
        new_relic_transactions            = [record for record in info["load_data"]['newrelic_rawdata']['data']['transactions']['records'] if 'error' in record]

        info["get_newrelic_transactions"] = compress_transactions(new_relic_transactions)
    
    except Exception as e:
           info["grafana_latency_duration"]= []
           print(e)
    return {"graph_info":info}

def newrelic_transactions_error(state:State):
    print("-------- 7. get_newrelic_transactions_error -------------")
    info = state["graph_info"].copy()
    try:
        transactions_error = info["load_data"]['newrelic_rawdata']['data']['transaction_errors']['records']
        info["get_newrelic_transactions_error"]  = compress_error_transactions(transactions_error)
    except Exception as e:
           info["get_newrelic_transactions_error"]= []
           print(e)
    return {"graph_info":info}

def newrelic_distributed_traces(state:State):
    print("-------- 8. get_newrelic_distributed_traces -------------")
    info = state["graph_info"].copy()
    try:
        distributed_traces                       = [record for record in info["load_data"]['newrelic_rawdata']['data']['distributed_traces']['records'] if "error.message" in record]
        info["get_newrelic_distributed_traces"]  = compress_distributed_traces(distributed_traces)
    except Exception as e:
           info["get_newrelic_distributed_traces"]= []
           print(e)
    return {"graph_info":info}

def newrelic_deployments(state:State):
    print("-------- 9. get_newrelic_deployments -------------")
    info = state["graph_info"].copy()
    try:
        deployments_logs                   = [record for record in info["load_data"]['newrelic_rawdata']['data']['deployments']['records']]
        info["get_newrelic_deployments"]   = compress_deployments(deployments_logs)
    except Exception as e:
           info["get_newrelic_deployments"]= []
           print(e)
    return {"graph_info":info}

def upload_clean_dataset(state: State):
    print("-------- 10. upload_clean_dataset -------------")

    info = state["graph_info"].copy()
    track_id = info["track_id"]

    try:
        db_connection = connect_to_database(db_config=db_config)

        # Delete existing record and insert the updated record
        delete_query = text("""
            DELETE FROM clean_incident_data
            WHERE uuid = :track_id
        """)

        with db_connection.begin() as conn:
            conn.execute(
                delete_query,
                {"track_id": track_id}
            )

        print(f"Fetching record for track_id: {track_id}")

        error_message = insert_single_clean_record(
            uuid=info["load_data"]["uuid"],
            user_query=info["load_data"]["user_query"],
            start_time=info["load_data"]["start_time"],
            end_time=info["load_data"]["end_time"],
            data=info,
            engine=db_connection
        )

        info["clean_record_message"] = error_message

    except Exception as e:
        info["clean_record_message"] = f"Error: {str(e)}"
        print(f"upload_clean_dataset error: {e}")

    return {"graph_info": info}


def data_summarization(state: State):
    print("-------- 11. data_summarization -------------")

    info = state["graph_info"].copy()

    filter_columns = [
        'grafana_active_series',
        'grafana_http_metrics',
        'grafana_latency_duration',
        'get_newrelic_deployments',
        'get_newrelic_distributed_traces',
        'newrelic_error_logs',
        'newrelic_warning_logs',
        'get_newrelic_transactions',
        'get_newrelic_transactions_error'
    ]

    worthy_columns = []
    non_worthy_columns = []

    # Identify sources containing records
    for column in filter_columns:
        get_records = info.get(column) or []

        if len(get_records) >= 1:
            worthy_columns.append(column)
        else:
            non_worthy_columns.append(column)

    summary = {}
    no_worker = min(4, len(worthy_columns))
    
    # Process a single source
    def summarize_source(column):
        try:
            system_prompt_info = summarization_prompt(info[column])

            output = get_gpt54_mini_model(
                gpt_config,
                system_prompt_info
            )

            return column, output

        except Exception as e:
            print(f"Error summarizing {column}: {e}")

            return column, {
                "response": f"Error: {str(e)}",
                "usage": []
            }

    # Process sources concurrently
    with ThreadPoolExecutor(max_workers=no_worker) as executor:

        futures = {
            executor.submit(summarize_source, column): column
            for column in worthy_columns
        }

        for future in as_completed(futures):
            column, output = future.result()
            summary[column] = output

    # Add empty responses for sources without records

    for column in non_worthy_columns:
        summary[column] = {
            "response": "",
            "usage": {'completion_tokens': 0,
                     'prompt_tokens': 0,
                     'total_tokens': 0,
                     'completion_tokens_details': {'accepted_prediction_tokens': 0,
                      'audio_tokens': 0,
                      'reasoning_tokens': 0,
                      'rejected_prediction_tokens': 0},
                      'prompt_tokens_details': {'audio_tokens': 0, 'cached_tokens': 0}}
                    }

    # Preserve original source ordering
    info["data_summarization"] = {
        column: summary[column]
        for column in filter_columns
    }

    return {"graph_info": info}

def insert_sumarization_details(state: State):
    print("-------- 12. insert_sumarization_details -------------")
    info = state["graph_info"].copy()

    filter_columns = [
        'grafana_active_series',
        'grafana_http_metrics',
        'grafana_latency_duration',
        'get_newrelic_deployments',
        'get_newrelic_distributed_traces',
        'newrelic_error_logs',
        'newrelic_warning_logs',
        'get_newrelic_transactions',
        'get_newrelic_transactions_error'
    ]
   
    uuid         = info["load_data"]["uuid"]
    user_query   = info["load_data"]["user_query"]
    start_time   = info["load_data"]["start_time"]
    end_time     = info["load_data"]["end_time"]
    
    
    json_info = []
    for cols in filter_columns:
        common_info = dict()
        common_info['uuid'] = info["load_data"]["uuid"]
        common_info['user_query'] = info["load_data"]["user_query"]
        common_info['start_time'] = info["load_data"]["start_time"]
        common_info['end_time']   = info["load_data"]["end_time"]
        common_info['origina_data'] = str(info[cols])
        common_info['summarized_data'] = str(info["data_summarization"][cols]['response'])
        common_info['model_name'] = "gpt-5.4-mini"
        common_info['completion_tokens'] = info["data_summarization"][cols]['usage']['completion_tokens']
        common_info['prompt_tokens'] = info["data_summarization"][cols]['usage']['prompt_tokens']
        common_info['total_tokens'] = info["data_summarization"][cols]['usage']['total_tokens']
        cost_info    = calculate_gpt54_mini_cost(info["data_summarization"][cols]['usage'])
        
        common_info['cost_usd'] = cost_info['cost_usd']
        common_info['cost_inr'] = cost_info['cost_inr']
        
        json_info.append(common_info)
          
    info     = state["graph_info"].copy()
    track_id = info["track_id"]

    try:
        db_connection = connect_to_database(db_config=db_config)

        # Delete existing record and insert the updated record
        delete_query = text("""
            DELETE FROM tool_calls
            WHERE uuid = :track_id 
              AND stage = :stage
        """)

        with db_connection.begin() as conn:
            conn.execute(
                delete_query,
                {"track_id": track_id,
                 "stage":"summarize_incident_data"}
            )

        print(f"Fetching record for track_id: {track_id}")

        error_message = insert_tool_call_record(
            uuid=info["load_data"]["uuid"],
            user_query=info["load_data"]["user_query"],
            start_time=info["load_data"]["start_time"],
            end_time=info["load_data"]["end_time"],
            data=json_info,
            stage= "summarize_incident_data",
            engine=db_connection
        )

        info["clean_record_message"] = error_message

    except Exception as e:
        info["clean_record_message"] = f"Error: {str(e)}"
        print(f"clean_record_message error: {e}")

    return {"graph_info": info}

def correlation_analysis(state: State):
    print("-------- 13. correlation_analysis -------------")
    info = state["graph_info"].copy()
    
    clean_response = {row:info["data_summarization"].get(row).get('response') for row in info["data_summarization"]}
    
    correlation_prompt = prompt_for_correlation_analysis(clean_response)
    
    correlation_output = get_gpt54_mini_model(gpt_config,correlation_prompt)
    
    info["correlation_analysis"]     = correlation_output
    info["clean_data_summarization"] = clean_response
    
    return {"graph_info": info}

def insert_correlation_details(state: State):
    print("-------- 14. insert_correlation_details -------------")
    info = state["graph_info"].copy()
    uuid         = info["load_data"]["uuid"]
    user_query   = info["load_data"]["user_query"]
    start_time   = info["load_data"]["start_time"]
    end_time     = info["load_data"]["end_time"]
    
    
    json_info = []
    for cols in range(0,1):
        common_info = dict()
        common_info['uuid'] = info["load_data"]["uuid"]
        common_info['user_query'] = info["load_data"]["user_query"]
        common_info['start_time'] = info["load_data"]["start_time"]
        common_info['end_time']   = info["load_data"]["end_time"]
        common_info['origina_data'] = str(info["clean_data_summarization"])
        common_info['summarized_data'] = str(info["correlation_analysis"]['response'])
        common_info['model_name'] = "gpt-5.4-mini"
        common_info['completion_tokens'] = info["correlation_analysis"]['usage']['completion_tokens']
        common_info['prompt_tokens'] = info["correlation_analysis"]['usage']['prompt_tokens']
        common_info['total_tokens'] = info["correlation_analysis"]['usage']['total_tokens']
        cost_info    = calculate_gpt54_mini_cost(info["correlation_analysis"]['usage'])
        
        common_info['cost_usd'] = cost_info['cost_usd']
        common_info['cost_inr'] = cost_info['cost_inr']
        
        json_info.append(common_info)
          
    info     = state["graph_info"].copy()
    track_id = info["track_id"]

    try:
        db_connection = connect_to_database(db_config=db_config)

        # Delete existing record and insert the updated record
        delete_query = text("""
            DELETE FROM tool_calls
            WHERE uuid = :track_id 
              AND stage = :stage
        """)

        with db_connection.begin() as conn:
            conn.execute(
                delete_query,
                {"track_id": track_id,
                 "stage":"correlation_analysis"}
            )

        print(f"Fetching record for track_id: {track_id}")

        error_message = insert_tool_call_record(
            uuid=info["load_data"]["uuid"],
            user_query=info["load_data"]["user_query"],
            start_time=info["load_data"]["start_time"],
            end_time=info["load_data"]["end_time"],
            data=json_info,
            stage= "correlation_analysis",
            engine=db_connection
        )

        info["clean_record_message"] = error_message

    except Exception as e:
        info["clean_record_message"] = f"Error: {str(e)}"
        print(f"clean_record_message error: {e}")

    return {"graph_info": info}

def root_cause_analysis(state: State):
    print("-------- 15. root_cause_analysis -------------")
    info = state["graph_info"].copy()
    
    clean_response   = info["correlation_analysis"]
    
    root_cause_prompt = prompt_for_root_cause_analysis(clean_response)
    
    root_cause_output = get_gpt54_mini_model(gpt_config,root_cause_prompt)
    
    info["root_cause_analysis"] = root_cause_output
    
    return {"graph_info": info}
    


def insert_root_cause_details(state: State):
    print("-------- 16. root_cause_analysis -------------")
    info = state["graph_info"].copy()
    uuid         = info["load_data"]["uuid"]
    user_query   = info["load_data"]["user_query"]
    start_time   = info["load_data"]["start_time"]
    end_time     = info["load_data"]["end_time"]
    
    
    json_info = []
    for cols in range(0,1):
        common_info = dict()
        common_info['uuid'] = info["load_data"]["uuid"]
        common_info['user_query'] = info["load_data"]["user_query"]
        common_info['start_time'] = info["load_data"]["start_time"]
        common_info['end_time']   = info["load_data"]["end_time"]
        common_info['origina_data'] = str(info["correlation_analysis"])
        common_info['summarized_data'] = str(info["root_cause_analysis"]['response'])
        common_info['model_name'] = "gpt-5.4-mini"
        common_info['completion_tokens'] = info["root_cause_analysis"]['usage']['completion_tokens']
        common_info['prompt_tokens'] = info["root_cause_analysis"]['usage']['prompt_tokens']
        common_info['total_tokens'] = info["root_cause_analysis"]['usage']['total_tokens']
        cost_info    = calculate_gpt54_mini_cost(info["root_cause_analysis"]['usage'])
        
        common_info['cost_usd'] = cost_info['cost_usd']
        common_info['cost_inr'] = cost_info['cost_inr']
        
        json_info.append(common_info)
          
    info     = state["graph_info"].copy()
    track_id = info["track_id"]

    try:
        db_connection = connect_to_database(db_config=db_config)

        # Delete existing record and insert the updated record
        delete_query = text("""
            DELETE FROM tool_calls
            WHERE uuid = :track_id 
              AND stage = :stage
        """)

        with db_connection.begin() as conn:
            conn.execute(
                delete_query,
                {"track_id": track_id,
                 "stage":"root_cause_analysis"}
            )

        print(f"Fetching record for track_id: {track_id}")

        error_message = insert_tool_call_record(
            uuid=info["load_data"]["uuid"],
            user_query=info["load_data"]["user_query"],
            start_time=info["load_data"]["start_time"],
            end_time=info["load_data"]["end_time"],
            data=json_info,
            stage= "root_cause_analysis",
            engine=db_connection
        )

        info["clean_record_message"] = error_message

    except Exception as e:
        info["clean_record_message"] = f"Error: {str(e)}"
        print(f"clean_record_message error: {e}")

    return {"graph_info": info}

    
# ---------------------- 3.Build the Graph -------------------------------------
builder = StateGraph(State)

builder.add_node("load_data",load_data)
builder.add_node("grafana_active_series",grafana_active_series)
builder.add_node("grafana_http_metrics",grafana_http_metrics)
builder.add_node("grafana_latency_duration",grafana_latency_duration)
builder.add_node("newrelic_logs",newrelic_logs)
builder.add_node("newrelic_transactions",newrelic_transactions)
builder.add_node("newrelic_transactions_error",newrelic_transactions_error)
builder.add_node("newrelic_distributed_traces",newrelic_distributed_traces)
builder.add_node("newrelic_deployments",newrelic_deployments)
builder.add_node('upload_clean_dataset',upload_clean_dataset)
builder.add_node('data_summarization',data_summarization)
builder.add_node('insert_sumarization_details',insert_sumarization_details)
builder.add_node('correlation_analysis',correlation_analysis)
builder.add_node('root_cause_analysis',root_cause_analysis)
builder.add_node('insert_root_cause_details',insert_root_cause_details)
builder.add_node('insert_correlation_details',insert_correlation_details)

# connect edges
builder.add_edge(START,"load_data")
builder.add_edge("load_data","grafana_active_series")
builder.add_edge("load_data","grafana_http_metrics")
builder.add_edge("load_data","grafana_latency_duration")
builder.add_edge("load_data","newrelic_logs")
builder.add_edge("load_data","newrelic_transactions")
builder.add_edge("load_data","newrelic_transactions_error")
builder.add_edge("load_data","newrelic_distributed_traces")
builder.add_edge("load_data","newrelic_deployments")

builder.add_edge("grafana_active_series","upload_clean_dataset")
builder.add_edge("grafana_http_metrics","upload_clean_dataset")
builder.add_edge("grafana_latency_duration","upload_clean_dataset")
builder.add_edge("newrelic_logs","upload_clean_dataset")
builder.add_edge("newrelic_transactions","upload_clean_dataset")
builder.add_edge("newrelic_transactions_error","upload_clean_dataset")
builder.add_edge("newrelic_distributed_traces","upload_clean_dataset")
builder.add_edge("newrelic_deployments","upload_clean_dataset")
builder.add_edge("upload_clean_dataset","data_summarization")
builder.add_edge('data_summarization','insert_sumarization_details')
builder.add_edge('data_summarization','correlation_analysis')
builder.add_edge('correlation_analysis','insert_correlation_details')
builder.add_edge('correlation_analysis','root_cause_analysis')
builder.add_edge('root_cause_analysis','insert_root_cause_details')
builder.add_edge('insert_root_cause_details',END)

# Compile
llm_workflow_call = builder.compile()


# try:
#     # Create artifacts folder
#     os.makedirs("artifacts", exist_ok=True)

#     # Generate workflow visualization
#     image_data = llm_workflow_call.get_graph().draw_mermaid_png()

#     # Save PNG image
#     image_path = os.path.join(
#         "artifacts",
#         "llm_workflow.png"
#     )

#     with open(image_path, "wb") as f:
#         f.write(image_data)

#     print(f"Workflow visualization saved at: {image_path}")

#     # Display image
#     display(Image(filename=image_path))

# except Exception as e:
#     print(f"Visualization requires additional dependencies: {e}")
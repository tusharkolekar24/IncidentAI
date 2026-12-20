from src.llm_workflow import llm_workflow_call

initial_state = {"graph_info":{"track_id":"3aa23909-cf73-52ae-a3f0-63dfe360f163","load_data":{}}}

final_output  = llm_workflow_call.invoke(initial_state)
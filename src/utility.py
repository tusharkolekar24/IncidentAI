import os
from dotenv import load_dotenv
load_dotenv()

DIAGNOSTIC_QUERIES = {
    "all_active_series": '{__name__=~".+"}',
    "cpu_metrics": '{__name__=~".*cpu.*"}',
    "memory_metrics": '{__name__=~".*memory.*"}',
    "kubernetes_metrics": '{__name__=~".*kube.*"}',
    "container_metrics": '{__name__=~".*container.*"}',
    "http_metrics": '{__name__=~".*http.*"}',
    "latency_duration_metrics": '{__name__=~".*latency.*|.*duration.*"}',
    "network_metrics": '{__name__=~".*network.*|.*transmit.*|.*receive.*"}',
    "node_metrics": '{__name__=~".*node.*"}',
}

env_config_grafana = {"GRAFANA_URL": os.environ.get('GRAFANA_URL'),
                      "GRAFANA_PROMETHEUS_DATASOURCE_UID": os.environ.get('GRAFANA_PROMETHEUS_DATASOURCE_UID'),
                      "GRAFANA_SERVICE_ACCOUNT_TOKEN": os.environ.get('GRAFANA_SERVICE_ACCOUNT_TOKEN')}

parameters_grafana ={
    "QUERY_STEP": "300s",   # e.g. 60s, 300s, 600s
    "RETRY_COUNT": 3,
    "REQUEST_TIMEOUT": 120,
    "MAX_SAMPLE_SERIES": 20
}

env_config_newrelic = {"NEW_RELIC_API_KEY": os.environ.get('NEW_RELIC_API_KEY'),
                       "NEW_RELIC_USER_API_KEY": os.environ.get('NEW_RELIC_USER_API_KEY'),
                       "NEW_RELIC_ACCOUNT_ID": os.environ.get('NEW_RELIC_ACCOUNT_ID')
                       }

parameters_newrelic = {
    "ENDPOINTS": {
                    "US": "https://api.newrelic.com/graphql",
                    "EU": "https://api.eu.newrelic.com/graphql",
                    "JP": "https://api.jp.newrelic.com/graphql"
                },
    "RESULT_LIMIT" : 5000,
    "REQUEST_TIMEOUT" : 120
    }


db_config = {
    "POSTGRES_USERNAME": os.environ.get('POSTGRES_USERNAME'),
     "POSTGRES_PASSWORD": os.environ.get('POSTGRES_PASSWORD'),
     "POSTGRES_HOST": os.environ.get('POSTGRES_HOST'),
     "POSTGRES_DATABASE": os.environ.get('POSTGRES_DATABASE')
    }

gpt_config = {"endpoint": os.environ.get('endpoint'),
              "deployment":os.environ.get('deployment'),
              "api_key": os.environ.get('api_key')}
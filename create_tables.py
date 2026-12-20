from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy import create_engine, Table, MetaData, Column, Integer, String, Column, String, DateTime, Float,func
from src.functions import connect_to_database
from src.utility import db_config

engine = connect_to_database(db_config = db_config)

Base = declarative_base()
class raw_incident_data(Base):
    __tablename__    = 'raw_incident_data'
    uuid             = Column(String, primary_key=True)
    user_query       = Column(String)
    start_time       = Column(String)
    end_time         = Column(String)
    newrelic_rawdata = Column(String)
    grafana_rawdata  = Column(String)
    created_at       = Column(DateTime(timezone=True), server_default=func.now())


class tool_calls(Base):
    __tablename__    = 'tool_calls'
    id                = Column(Integer, primary_key=True, autoincrement=True)
    uuid             = Column(String)
    user_query       = Column(String)
    start_time       = Column(String)
    end_time         = Column(String)
    origina_data     = Column(String)
    summarized_data  = Column(String)
    model_name       = Column(String)
    completion_tokens = Column(Integer)
    prompt_tokens     = Column(Integer)
    total_tokens      = Column(Integer)
    cost_usd          = Column(Float)
    cost_inr          = Column(Float)
    stage             = Column(String)
    created_at        = Column(DateTime(timezone=True), server_default=func.now())

# create the users table 
Base.metadata.create_all(engine)
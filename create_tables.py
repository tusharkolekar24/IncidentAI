from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy import create_engine, Table, MetaData, Column, Integer, String, Column, String, DateTime, func
from src.support_function import connect_to_database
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

# create the users table 
Base.metadata.create_all(engine)
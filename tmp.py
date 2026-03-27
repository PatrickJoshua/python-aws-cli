#!venv/bin/python
import os
import databricks.sql
from mfa_utils import generate_mfa_token

def get_connection():
    token = generate_mfa_token()
    if not token:
        raise Exception("Failed to get MFA token")

    return databricks.sql.connect(
        server_hostname="dbc-ac1b59ff-50ac.cloud.databricks.com",
        http_path="/sql/1.0/warehouses/ad93c899cb1d102f",
        access_token=token
    )

tables_to_drop = [
    "prd_db_dc.core_raw.com_globe_dh_ds_customertypedataset",
    "prd_db_dc.core_raw.com_globe_dh_ds_languagedataset",
    "prd_db_dc.core_raw.com_globe_dh_shared_mutables_massrequest_massrequestmutable"
]

print("Getting connection")
with get_connection() as connection:
    print("Connection acquired")
    with connection.cursor() as cursor:
        for table in tables_to_drop:
            print(f"Dropping table: {table}")
            cursor.execute(f"DROP TABLE IF EXISTS {table}")
            print(f"Dropped {table}")
#!venv/bin/python
﻿import os
import databricks.sql
from mfa_utils import generate_mfa_token

table = "prd_db_dc.core_raw.com_globe_dh_ds_languagedataset"
print(f"Starting drop process for {table}...")
token = generate_mfa_token()
print("Token generated.")

with databricks.sql.connect(
    server_hostname="globe-eds-prd-workspace.cloud.databricks.com",
    http_path="/sql/1.0/warehouses/ad93c899cb1d102f",
    access_token=token
) as connection:
    with connection.cursor() as cursor:
        print(f"Executing: DROP TABLE IF EXISTS {table}")
        cursor.execute(f"DROP TABLE IF EXISTS {table}")
        print(f"Successfully dropped: {table}")

#!venv/bin/python
import boto3
import re
import os
import json
import time
from mfa_utils import generate_mfa_token

def get_mfa_session():
    # Use cache if available
    CACHE_FILE = "aws_creds_cache.json"
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, 'r') as f:
            cache = json.load(f)
            if cache['Expiration'] > time.time() + 300:
                print("Using cached credentials")
                return boto3.Session(
                    aws_access_key_id=cache['AccessKeyId'],
                    aws_secret_access_key=cache['SecretAccessKey'],
                    aws_session_token=cache['SessionToken']
                )
    
    mfa_token = generate_mfa_token()
    print(f"Generated automated MFA token: {mfa_token}")
    sts = boto3.client('sts')
    mfa_arn = "arn:aws:iam::994897438290:mfa/gauth"
    try:
        response = sts.get_session_token(SerialNumber=mfa_arn, TokenCode=mfa_token)
        creds = response['Credentials']
        # Save to cache
        cache_data = {
            'AccessKeyId': creds['AccessKeyId'],
            'SecretAccessKey': creds['SecretAccessKey'],
            'SessionToken': creds['SessionToken'],
            'Expiration': creds['Expiration'].timestamp()
        }
        with open(CACHE_FILE, 'w') as f:
            json.dump(cache_data, f)
        return boto3.Session(
            aws_access_key_id=creds['AccessKeyId'],
            aws_secret_access_key=creds['SecretAccessKey'],
            aws_session_token=creds['SessionToken']
        )
    except Exception as e:
        print(f"Error getting MFA session: {e}")
        return None

def list_all_objects(s3, bucket, prefix):
    print(f"Listing objects in s3://{bucket}/{prefix}...")
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket, Prefix=prefix)
    keys = set()
    try:
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    keys.add(obj['Key'])
    except Exception as e:
        print(f"Error listing objects: {e}")
    return keys

def natural_key(string_):
    return [int(s) if s.isdigit() else s.lower() for s in re.split('([0-9]+)', string_)]

def get_partitions_strictly_in_range(s3, bucket, base_prefix, current_prefix, start_part, end_part):
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket, Prefix=current_prefix, Delimiter='/')
    leaf_parts = []
    has_subfolders = False
    s_key = natural_key(start_part)
    e_key = natural_key(end_part)
    for page in pages:
        if 'CommonPrefixes' in page:
            has_subfolders = True
            for cp in page['CommonPrefixes']:
                sub_prefix = cp['Prefix']
                rel_sub = sub_prefix[len(base_prefix):].rstrip('/')
                curr_key = natural_key(rel_sub)
                
                # Compare at depth
                parts_rel = rel_sub.split('/')
                parts_start = start_part.split('/')
                parts_end = end_part.split('/')
                
                depth = len(parts_rel)
                start_at_depth = '/'.join(parts_start[:depth])
                end_at_depth = '/'.join(parts_end[:depth])
                
                if natural_key(start_at_depth) <= curr_key <= natural_key(end_at_depth):
                    leaf_parts.extend(get_partitions_strictly_in_range(s3, bucket, base_prefix, sub_prefix, start_part, end_part))
        
        if 'Contents' in page and not has_subfolders:
             rel_path = current_prefix[len(base_prefix):].rstrip('/')
             if s_key <= natural_key(rel_path) <= e_key:
                 if rel_path not in leaf_parts:
                     leaf_parts.append(rel_path)
    return sorted(list(set(leaf_parts)), key=natural_key)

def copy_if_missing(s3, src_bucket, src_prefix, target_bucket, target_prefix, existing_keys):
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=src_bucket, Prefix=src_prefix)
    for page in pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                src_key = obj['Key']
                rel_path = src_key[len(src_prefix):]
                target_key = f"{target_prefix}{rel_path}"
                
                if target_key in existing_keys:
                    # Optional: could check size/etag for more rigor
                    continue
                
                print(f"    {src_key} -> {target_key}")
                try:
                    s3.copy_object(
                        CopySource={'Bucket': src_bucket, 'Key': src_key},
                        Bucket=target_bucket,
                        Key=target_key
                    )
                except Exception as e:
                    print(f"    FAILED: {e}")

if __name__ == "__main__":
    # Parameters from CSV and user request
    SRC_BUCKET = "s3-prd-edo-data-olyp"
    SRC_BASE = "s2/data/network_datamart/hourly_network_subscriber_cellsite_staging/"
    DEV_BUCKET = "s3-dev-databricks-storage"
    UAT_BUCKET = "s3-uat-databricks-storage"
    
    # Range from CSV
    FULL_START = "pxn_yr=2026/pxn_mo=1/pxn_dy=1"
    FULL_END = "pxn_yr=2026/pxn_mo=1/pxn_dy=7"
    
    # Resume Point (user said it cut off at dy=4)
    # We will check everything in the range to ensure completeness
    
    session = get_mfa_session()
    if session:
        s3 = session.client('s3', region_name='ap-southeast-1')
        
        print("Finding partitions in range...")
        parts = get_partitions_strictly_in_range(s3, SRC_BUCKET, SRC_BASE, SRC_BASE, FULL_START, FULL_END)
        print(f"Partitions to verify/copy: {parts}")
        
        for t_bucket in [DEV_BUCKET, UAT_BUCKET]:
            print(f"\n>>> Target Bucket: {t_bucket}")
            for p in parts:
                src_p_prefix = f"{SRC_BASE}{p}/"
                print(f"  Partition: {p}")
                
                # List existing files in this partition in destination
                existing = list_all_objects(s3, t_bucket, src_p_prefix)
                print(f"    Found {len(existing)} existing files.")
                
                copy_if_missing(s3, SRC_BUCKET, src_p_prefix, t_bucket, src_p_prefix, existing)

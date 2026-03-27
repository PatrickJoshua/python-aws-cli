#!venv/bin/python
import boto3
import json
import os
import time
from mfa_utils import generate_mfa_token

CACHE_FILE = "aws_creds_cache.json"

def get_mfa_session(mfa_token="AUTO", force_refresh=False):
    if not force_refresh and os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, 'r') as f:
            cache = json.load(f)
            if cache['Expiration'] > time.time() + 300: # 5 mins buffer
                print("Using cached credentials")
                return boto3.Session(
                    aws_access_key_id=cache['AccessKeyId'],
                    aws_secret_access_key=cache['SecretAccessKey'],
                    aws_session_token=cache['SessionToken']
                )

    if mfa_token == "AUTO":
        mfa_token = generate_mfa_token()
        print(f"Generated token: {mfa_token}")
        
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

def list_partitions(session, bucket, prefix):
    s3 = session.client('s3', region_name='ap-southeast-1')
    try:
        print(f"Listing common prefixes under s3://{bucket}/{prefix}")
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket, Prefix=prefix, Delimiter='/')
        
        found_prefixes = []
        for page in pages:
            if 'CommonPrefixes' in page:
                for cp in page['CommonPrefixes']:
                    found_prefixes.append(cp['Prefix'])
        
        for p in sorted(found_prefixes, reverse=True)[:20]: # Show latest 20
            print(f"  {p}")
            
        if not found_prefixes:
            print("No prefixes found.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    import sys
    prefix = sys.argv[1] if len(sys.argv) > 1 else "s1/data/ps_seq/gn/"
    bucket = "s3-prd-edo-data-olyp"
    
    session = get_mfa_session()
    if session:
        list_partitions(session, bucket, prefix)

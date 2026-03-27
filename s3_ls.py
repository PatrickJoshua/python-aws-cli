#!venv/bin/python
import boto3
import sys
import os
import time
import argparse
import json
from mfa_utils import generate_mfa_token
from urllib.parse import urlparse

CACHE_FILE = "aws_creds_cache.json"

def get_mfa_session(env="prod", force_refresh=False):
    """
    Get an MFA session with retries and caching.
    """
    if not force_refresh and os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r') as f:
                cache = json.load(f)
            # Check if cache is still valid (at least 5 mins remaining)
            if cache['Expiration'] > time.time() + 300:
                print("Using cached MFA credentials.")
                return boto3.Session(
                    aws_access_key_id=cache['AccessKeyId'],
                    aws_secret_access_key=cache['SecretAccessKey'],
                    aws_session_token=cache['SessionToken']
                )
            else:
                print("Cached credentials expired.")
        except Exception as e:
            print(f"Error reading cache: {e}")

    mfa_arn = "arn:aws:iam::994897438290:mfa/gauth"
    max_retries = 5
    for attempt in range(max_retries):
        mfa_token = generate_mfa_token(env)
        print(f"Attempt {attempt + 1}/{max_retries} to get MFA session (Token: {mfa_token})...")
        sts = boto3.client('sts')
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
            
            print("Successfully obtained MFA session.")
            return boto3.Session(
                aws_access_key_id=creds['AccessKeyId'],
                aws_secret_access_key=creds['SecretAccessKey'],
                aws_session_token=creds['SessionToken']
            )
        except Exception as e:
            print(f"Error getting MFA session: {e}. Retrying in 2 seconds...")
            time.sleep(2)
    
    print(f"Failed to get MFA session after {max_retries} attempts.")
    return None

def list_objects(session, s3_path, recursive=False):
    parsed = urlparse(s3_path)
    bucket = parsed.netloc
    prefix = parsed.path.lstrip('/')
    
    s3 = session.client('s3')
    try:
        paginator = s3.get_paginator('list_objects_v2')
        paginate_kwargs = {'Bucket': bucket, 'Prefix': prefix}
        if not recursive:
            paginate_kwargs['Delimiter'] = '/'
            
        pages = paginator.paginate(**paginate_kwargs)
        
        print(f"Listing {s3_path} {'(recursive)' if recursive else ''}:")
        
        found = False
        for page in pages:
            if 'CommonPrefixes' in page:
                for cp in page['CommonPrefixes']:
                    print(f" PRE {cp['Prefix']}")
                    found = True
            if 'Contents' in page:
                for obj in page['Contents']:
                    print(f"{obj['LastModified']} {obj['Size']:10} {obj['Key']}")
                    found = True
        
        if not found:
            print("No objects or prefixes found.")
        return True
            
    except Exception as e:
        print(f"Error listing objects: {e}")
        return False

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="List S3 objects with MFA support")
    parser.add_argument("s3_path", help="S3 path (e.g., s3://bucket/prefix/)")
    parser.add_argument("-r", "--recursive", action="store_true", help="Recursively list objects")
    parser.add_argument("--env", default="prod", choices=["prod", "dev"], help="Environment for MFA secret (default: prod)")
    args = parser.parse_args()
    
    session = get_mfa_session(args.env)
    if not session:
        sys.exit(1)
        
    if not list_objects(session, args.s3_path, recursive=args.recursive):
        sys.exit(1)

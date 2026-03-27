#!venv/bin/python
import boto3
import sys
import os
import time
import argparse
from mfa_utils import generate_mfa_token
from urllib.parse import urlparse
import json
import datetime

CACHE_FILE = "aws_creds_cache.json"

def get_mfa_session(env="prod", force_refresh=False):
    """
    Core function to get an MFA session with retries and caching.
    """
    # Check cache first
    if not force_refresh and os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r') as f:
                cache = json.load(f)

            # Check if cache is still valid (at least 5 mins remaining)
            expiration = datetime.datetime.fromtimestamp(cache['Expiration'], tz=datetime.timezone.utc)
            if expiration > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5):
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

def download_s3_path(session, s3_url, local_path, recursive=False):
    """
    Downloads a file or a prefix from S3 to a local path.
    """
    parsed = urlparse(s3_url)
    bucket = parsed.netloc
    prefix = parsed.path.lstrip('/')
    
    s3 = session.client('s3')
    
    if not recursive:
        if not local_path:
            local_path = os.path.basename(prefix) or "downloaded_file"
        
        # Ensure local directory exists
        local_dir = os.path.dirname(local_path)
        if local_dir and not os.path.exists(local_dir):
            os.makedirs(local_dir, exist_ok=True)
            
        try:
            print(f"Downloading s3://{bucket}/{prefix} to {local_path}...")
            s3.download_file(bucket, prefix, local_path)
            print("Download successful.")
            return True
        except Exception as e:
            print(f"Error downloading file: {e}")
            return False
    else:
        if not local_path:
            local_path = "."
            
        try:
            print(f"Recursively downloading s3://{bucket}/{prefix} to {local_path}...")
            paginator = s3.get_paginator('list_objects_v2')
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                if 'Contents' in page:
                    for obj in page['Contents']:
                        key = obj['Key']
                        # Calculate relative path from the prefix
                        rel_path = os.path.relpath(key, prefix) if prefix else key
                        dest_path = os.path.join(local_path, rel_path)
                        
                        # Ensure local directory exists
                        dest_dir = os.path.dirname(dest_path)
                        if dest_dir and not os.path.exists(dest_dir):
                            os.makedirs(dest_dir, exist_ok=True)
                        
                        if not key.endswith('/'): # Skip "folders"
                            print(f"  Downloading {key}...")
                            s3.download_file(bucket, key, dest_path)
            
            print("Recursive download complete.")
            return True
        except Exception as e:
            print(f"Error during recursive download: {e}")
            return False

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download files from S3 with MFA support")
    parser.add_argument("s3_url", help="S3 URL (e.g., s3://bucket/path/to/file or s3://bucket/prefix/)")
    parser.add_argument("local_path", nargs="?", default=None, help="Local destination path (optional)")
    parser.add_argument("-r", "--recursive", action="store_true", help="Recursively download a prefix")
    parser.add_argument("--env", default="prod", choices=["prod", "dev"], help="Environment for MFA secret (default: prod)")
    
    args = parser.parse_args()
    
    session = get_mfa_session(args.env)
    if not session:
        sys.exit(1)
        
    if not download_s3_path(session, args.s3_url, args.local_path, args.recursive):
        sys.exit(1)

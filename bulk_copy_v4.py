#!venv/bin/python
import boto3
import csv
import sys
import re
import argparse
import os
from mfa_utils import generate_mfa_token

def get_mfa_session(mfa_token=None):
    if mfa_token is None or mfa_token == "AUTO":
        mfa_token = generate_mfa_token()
        print(f"Generated automated MFA token: {mfa_token}")
        
    sts = boto3.client('sts')
    mfa_arn = "arn:aws:iam::994897438290:mfa/gauth"
    try:
        response = sts.get_session_token(SerialNumber=mfa_arn, TokenCode=mfa_token)
        creds = response['Credentials']
        return boto3.Session(
            aws_access_key_id=creds['AccessKeyId'],
            aws_secret_access_key=creds['SecretAccessKey'],
            aws_session_token=creds['SessionToken']
        )
    except Exception as e:
        print(f"Error getting MFA session: {e}")
        return None

def parse_s3_url(url):
    match = re.match(r's3://([^/]+)/(.*)', url)
    if match:
        return match.group(1), match.group(2)
    return None, None

def clean_partition(p):
    if not p: return ""
    return p.replace(", ", "/").replace(",", "/").strip()

def natural_key(string_):
    return [int(s) if s.isdigit() else s.lower() for s in re.split('([0-9]+)', string_)]

def get_partitions_strictly_in_range(s3, bucket, base_prefix, current_prefix, start_part, end_part):
    """Recursively find leaf partitions that strictly fall within the provided range using natural sorting."""
    print(f"    Checking: {current_prefix}")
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
                
                # Optimized pruning: compare at current depth
                depth = len(rel_sub.split('/'))
                start_at_depth = '/'.join(start_part.split('/')[:depth])
                end_at_depth = '/'.join(end_part.split('/')[:depth])
                
                if natural_key(start_at_depth) <= curr_key <= natural_key(end_at_depth):
                    leaf_parts.extend(get_partitions_strictly_in_range(s3, bucket, base_prefix, sub_prefix, start_part, end_part))
        
        if 'Contents' in page and not has_subfolders:
             rel_path = current_prefix[len(base_prefix):].rstrip('/')
             if s_key <= natural_key(rel_path) <= e_key:
                 if rel_path not in leaf_parts:
                     leaf_parts.append(rel_path)

    return sorted(list(set(leaf_parts)), key=natural_key)

def list_keys(s3, bucket, prefix):
    keys = set()
    paginator = s3.get_paginator('list_objects_v2')
    # delimiter='' means recursive
    pages = paginator.paginate(Bucket=bucket, Prefix=prefix)
    
    print(f"    Listing {bucket}/{prefix}...", end='', flush=True)
    count = 0
    for page in pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                # store relative path
                rel = obj['Key'][len(prefix):]
                keys.add(rel)
                count += 1
    print(f" {count} objects.")
    return keys

def sync_recursive(s3, src_bucket, src_prefix, target_bucket, target_prefix):
    # 1. List source
    src_keys = list_keys(s3, src_bucket, src_prefix)
    if not src_keys:
        print(f"    No objects found in source {src_bucket}/{src_prefix}")
        return

    # 2. List dest
    dest_keys = list_keys(s3, target_bucket, target_prefix)
    
    # 3. Diff
    to_copy = src_keys - dest_keys
    print(f"    Source: {len(src_keys)}, Dest: {len(dest_keys)}. To copy: {len(to_copy)}")
    
    # 4. Copy
    for i, rel_path in enumerate(sorted(to_copy)):
        src_key = src_prefix + rel_path
        target_key = target_prefix + rel_path
        
        print(f"    [{i+1}/{len(to_copy)}] Copying to {target_bucket}: {rel_path}")
        try:
            s3.copy_object(
                CopySource={'Bucket': src_bucket, 'Key': src_key},
                Bucket=target_bucket,
                Key=target_key
            )
        except Exception as e:
            print(f"    FAILED: {e}")

def run_bulk_copy(session, csv_path, keyword=None, start_at=None, only=None):
    s3 = session.client('s3', region_name='ap-southeast-1')
    
    with open(csv_path, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        started = False if start_at else True
        
        for row in reader:
            src_url = row['Source Bucket+Path']
            
            if only and only not in src_url:
                continue
            
            if start_at and not started:
                if start_at in src_url:
                    started = True
                else:
                    continue
            
            if keyword and keyword not in src_url:
                continue
                
            dev_url = row['Destination - DEV']
            uat_url = row['Destination - UAT']
            start_p = clean_partition(row['start_date'])
            end_p = clean_partition(row['end_date'])
            
            src_bucket, src_prefix = parse_s3_url(src_url)
            print(f"\nProcessing: {src_url} from {start_p} to {end_p}")
            
            if start_p == end_p:
                parts = [start_p]
            else:
                parts = get_partitions_strictly_in_range(s3, src_bucket, src_prefix, src_prefix, start_p, end_p)
            
            if not parts:
                print(f"  No partitions found in strict range. Fallback: looking for latest...")
                all_leaves = get_partitions_strictly_in_range(s3, src_bucket, src_prefix, src_prefix, "0", "z")
                if all_leaves:
                    latest_part = all_leaves[-1]
                    print(f"  Found latest partition as fallback: {latest_part}")
                    parts = [latest_part]
                else:
                    print(f"  No partitions found at all under {src_prefix}")
                    continue
            
            print(f"  Partitions to copy: {parts}")
            
            for target_url in [dev_url, uat_url]:
                t_bucket, t_prefix = parse_s3_url(target_url)
                if not t_bucket: continue
                
                print(f"  Target: {target_url}")
                for p in parts:
                    sync_recursive(s3, src_bucket, f"{src_prefix}{p}/", t_bucket, f"{t_prefix}{p}/")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mfa_token", help="MFA code or 'AUTO'")
    parser.add_argument("--only", help="Only process rows containing this keyword")
    parser.add_argument("--start-at", help="Start processing from the first row containing this keyword")
    args = parser.parse_args()

    csv_path = r"C:\Users\10017780\Downloads\Scratchpad - Data copy CT (1).csv"
    if not os.path.exists(csv_path):
        print(f"Error: CSV file not found at {csv_path}")
        sys.exit(1)
        
    session = get_mfa_session(args.mfa_token)
    if session:
        run_bulk_copy(session, csv_path, start_at=args.start_at, only=args.only)

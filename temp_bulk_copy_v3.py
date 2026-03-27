#!venv/bin/python
import boto3
import csv
import sys
import re
import argparse
import os
import signal
import time
import multiprocessing
from concurrent.futures import ThreadPoolExecutor, as_completed
from multiprocessing import Process, Queue, current_process
from mfa_utils import generate_mfa_token
import botocore

# Configuration for concurrency
MAX_PARALLEL_ROWS = 4        # Number of CSV rows to process in parallel
MAX_WORKERS_OBJECTS = 20      # Concurrent object copies within one process

def get_mfa_session_creds(mfa_token=None):
    if mfa_token is None or mfa_token == "AUTO":
        mfa_token = generate_mfa_token()
        print(f"Generated automated MFA token: {mfa_token}")
        
    sts = boto3.client('sts')
    mfa_arn = "arn:aws:iam::994897438290:mfa/gauth"
    try:
        response = sts.get_session_token(SerialNumber=mfa_arn, TokenCode=mfa_token)
        return response['Credentials']
    except Exception as e:
        print(f"Error getting MFA session: {e}")
        return None

def create_s3_client(creds):
    session = boto3.Session(
        aws_access_key_id=creds['AccessKeyId'],
        aws_secret_access_key=creds['SecretAccessKey'],
        aws_session_token=creds['SessionToken']
    )
    return session.client('s3', region_name='ap-southeast-1')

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
    """Recursively find leaf partitions that strictly fall within the provided range."""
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

def copy_single_object(creds, src_bucket, src_key, target_bucket, target_key):
    """Worker for copying a single object using the managed S3 copy method, checking existence first."""
    s3 = create_s3_client(creds)
    try:
        # Check if object exists at destination
        try:
            s3.head_object(Bucket=target_bucket, Key=target_key)
            print(f"    [PID {os.getpid()}] SKIPPING (Exists): {target_key}")
            return True # Already exists
        except botocore.exceptions.ClientError as e:
            if e.response['Error']['Code'] != "404":
                print(f"    [PID {os.getpid()}] HEAD FAILED: {target_key} | {e}")
                # return False # Proceed to copy might resolve transient issues? or fail. safe to retry copy.
    
        s3.copy(
            CopySource={'Bucket': src_bucket, 'Key': src_key},
            Bucket=target_bucket,
            Key=target_key
        )
        # print(f"    [PID {os.getpid()}] COPIED: {target_key}") 
        return True
    except Exception as e:
        print(f"    [PID {os.getpid()}] FAILED: {src_key} -> {target_key} | {e}")
        return False

def copy_recursive_parallel(creds, src_bucket, src_prefix, target_bucket, target_prefix):
    s3 = create_s3_client(creds)
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=src_bucket, Prefix=src_prefix)
    
    print(f"    [PID {os.getpid()}] Scanning {src_prefix} for objects...")
    
    copy_tasks = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS_OBJECTS) as executor:
        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    src_key = obj['Key']
                    rel_path = src_key[len(src_prefix):]
                    target_key = f"{target_prefix}{rel_path}"
                    copy_tasks.append(executor.submit(copy_single_object, creds, src_bucket, src_key, target_bucket, target_key))
        
        count = 0
        total = len(copy_tasks)
        if total == 0:
             print(f"    [PID {os.getpid()}] No objects found in {src_prefix}")
             return

        print(f"    [PID {os.getpid()}] Found {total} objects. Starting copy...")
        for future in as_completed(copy_tasks):
            count += 1
            if count % 100 == 0:
                print(f"    [PID {os.getpid()}] Progress: {count}/{total} objects processed for {target_bucket}")
    
    print(f"    [PID {os.getpid()}] Completed recursive copy to {target_bucket}/{target_prefix}")

def process_row_worker(creds, row, row_num):
    pid = os.getpid()
    src_url = row['Source Bucket+Path']
    dev_url = row['Destination - DEV']
    uat_url = row['Destination - UAT']
    start_p = clean_partition(row['start_date'])
    end_p = clean_partition(row['end_date'])
    
    print(f"\n>>> [PID {pid}] [Row {row_num}] STARTING: {src_url}")
    
    try:
        s3 = create_s3_client(creds)
        src_bucket, src_prefix = parse_s3_url(src_url)
        
        if start_p == end_p:
            parts = [start_p]
        else:
            parts = get_partitions_strictly_in_range(s3, src_bucket, src_prefix, src_prefix, start_p, end_p)
        
        if not parts:
            print(f"    [PID {pid}] No partitions found in range. Fallback to latest...")
            all_leaves = get_partitions_strictly_in_range(s3, src_bucket, src_prefix, src_prefix, "0", "z")
            if all_leaves:
                parts = [all_leaves[-1]]
            else:
                print(f"    [PID {pid}] No data found for {src_url}")
                return

        print(f"    [PID {pid}] Partitions identified: {parts}")
        
        # Parallelize DEV and UAT copies
        targets = []
        if dev_url: targets.append((dev_url, "DEV"))
        if uat_url: targets.append((uat_url, "UAT"))
        
        with ThreadPoolExecutor(max_workers=2) as executor:
            target_futures = []
            for t_url, t_label in targets:
                t_bucket, t_prefix = parse_s3_url(t_url)
                if not t_bucket: continue
                
                print(f"    [PID {pid}] Launching {t_label} copy...")
                for p in parts:
                    target_futures.append(executor.submit(
                        copy_recursive_parallel, creds, src_bucket, f"{src_prefix}{p}/", t_bucket, f"{t_prefix}{p}/"
                    ))
            
            for future in as_completed(target_futures):
                future.result()
                
        print(f"<<< [PID {pid}] [Row {row_num}] FINISHED: {src_url}")
        
    except Exception as e:
        print(f"!!! [PID {pid}] [Row {row_num}] CRITICAL ERROR: {e}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mfa_token", help="MFA code or 'AUTO'")
    parser.add_argument("--only", help="Only process rows containing this keyword")
    parser.add_argument("--start-at", help="Start processing from the first row containing this keyword")
    parser.add_argument("--csv", help="Path to CSV file", default=r"C:\Users\10017780\Downloads\Scratchpad - Data copy CT (1).csv")
    parser.add_argument("--workers", type=int, default=MAX_PARALLEL_ROWS, help="Number of rows to process in parallel")
    args = parser.parse_args()

    if not os.path.exists(args.csv):
        print(f"Error: CSV not found at {args.csv}")
        return

    creds = get_mfa_session_creds(args.mfa_token)
    if not creds:
        print("Failed to obtain MFA credentials.")
        return

    rows_to_process = []
    with open(args.csv, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        started = False if args.start_at else True
        
        for i, row in enumerate(reader):
            src_url = row['Source Bucket+Path']
            if args.only and args.only not in src_url: continue
            if args.start_at and not started:
                if args.start_at in src_url: started = True
                else: continue
            if not src_url: continue
            
            rows_to_process.append((row, i + 2)) # i+2 for CSV line number tracking

    print(f"Total rows to process: {len(rows_to_process)}")
    print(f"Parallel rows: {args.workers}")

    active_processes = []
    
    # Process rows in batches to respect the worker limit
    for i in range(0, len(rows_to_process), args.workers):
        batch = rows_to_process[i : i + args.workers]
        processes = []
        
        for row, row_num in batch:
            p = Process(target=process_row_worker, args=(creds, row, row_num))
            p.start()
            processes.append(p)
            print(f"Spawned PID {p.pid} for Row {row_num}")
        
        # Wait for this batch to complete
        for p in processes:
            p.join()

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

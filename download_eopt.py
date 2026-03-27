#!venv/bin/python
import boto3
import os
import sys
import argparse
from urllib.parse import urlparse
from s3_download import get_mfa_session

def download_eopt(s3_url):
    """
    Downloads files from S3, preserving the directory structure starting from 'eopt/'.
    """
    session = get_mfa_session("prod")
    if not session:
        print("Failed to get MFA session.")
        return

    s3 = session.client('s3')
    parsed = urlparse(s3_url)
    bucket = parsed.netloc
    full_prefix = parsed.path.lstrip('/')

    # Check if 'eopt/' exists in the S3 path
    if 'eopt/' not in full_prefix:
        print(f"Error: 'eopt/' not found in S3 path: {s3_url}")
        return

    print(f"Searching for objects in s3://{bucket}/{full_prefix}...")
    
    paginator = s3.get_paginator('list_objects_v2')
    download_count = 0
    
    try:
        for page in paginator.paginate(Bucket=bucket, Prefix=full_prefix):
            if 'Contents' in page:
                for obj in page['Contents']:
                    key = obj['Key']
                    if key.endswith('/'): # Skip directory markers
                        continue
                    
                    # Extract local path starting from 'eopt/'
                    # e.g., zzx/dft/e1/data/eopt/path/to/file -> eopt/path/to/file
                    eopt_index = key.find('eopt/')
                    if eopt_index == -1:
                        continue
                        
                    dest_path = key[eopt_index:]
                    
                    # Ensure local directory exists
                    dest_dir = os.path.dirname(dest_path)
                    if dest_dir and not os.path.exists(dest_dir):
                        os.makedirs(dest_dir, exist_ok=True)
                    
                    print(f"  Downloading {key} -> {dest_path}")
                    s3.download_file(bucket, key, dest_path)
                    download_count += 1
        
        if download_count == 0:
            print("No files found to download.")
        else:
            print(f"Successfully downloaded {download_count} files.")
            
    except Exception as e:
        print(f"An error occurred: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download EOPT files from S3 preserving 'eopt/' prefix structure.")
    parser.add_argument("s3_urls", nargs="+", help="One or more S3 URLs (e.g., s3://bucket/path/to/eopt/...)")
    
    args = parser.parse_args()
    for s3_url in args.s3_urls:
        print(f"\\nProcessing: {s3_url}")
        download_eopt(s3_url)

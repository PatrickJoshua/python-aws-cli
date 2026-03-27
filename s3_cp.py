#!venv/bin/python
import os
import sys
import argparse
import boto3
import re
from mfa_utils import generate_mfa_token

def get_mfa_session(mfa_token="AUTO"):
    if mfa_token == "AUTO":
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
    match = re.match(r's3://([^/]+)', url)
    if match:
        return match.group(1), ""
    return None, None

def list_s3_objects(s3, bucket, prefix):
    paginator = s3.get_paginator('list_objects_v2')
    pages = paginator.paginate(Bucket=bucket, Prefix=prefix)
    keys = []
    for page in pages:
        if 'Contents' in page:
            for obj in page['Contents']:
                keys.append(obj['Key'])
    return keys

def get_target_key(key, src_prefix, tgt_prefix):
    if key == src_prefix:
        if tgt_prefix.endswith('/'):
            return tgt_prefix + os.path.basename(key)
        else:
            return tgt_prefix
            
    base_prefix = src_prefix if src_prefix.endswith('/') else src_prefix + '/'
    if key.startswith(base_prefix):
        rel_path = key[len(base_prefix):]
    else:
        rel_path = key[len(src_prefix):]
        if rel_path.startswith('/'):
            rel_path = rel_path[1:]
            
    target_key = tgt_prefix if tgt_prefix.endswith('/') else tgt_prefix + '/'
    return target_key + rel_path

def sync_s3_to_s3(s3, src_bucket, src_prefix, target_bucket, target_prefix):
    keys = list_s3_objects(s3, src_bucket, src_prefix)
    if not keys:
        print(f"No objects found in s3://{src_bucket}/{src_prefix}")
        return
    for key in keys:
        target_key = get_target_key(key, src_prefix, target_prefix)
        print(f"Copying s3://{src_bucket}/{key} to s3://{target_bucket}/{target_key}")
        try:
            s3.copy_object(
                CopySource={'Bucket': src_bucket, 'Key': key},
                Bucket=target_bucket,
                Key=target_key
            )
        except Exception as e:
            print(f"Failed to copy {key}: {e}")

def sync_s3_to_local(s3, src_bucket, src_prefix, target_dir):
    keys = list_s3_objects(s3, src_bucket, src_prefix)
    if not keys:
        print(f"No objects found in s3://{src_bucket}/{src_prefix}")
        return

    for key in keys:
        if key == src_prefix:
            if target_dir.endswith('/') or os.path.isdir(target_dir):
                local_path = os.path.join(target_dir, os.path.basename(key))
            else:
                local_path = target_dir
        else:
            base_prefix = src_prefix if src_prefix.endswith('/') else src_prefix + '/'
            if key.startswith(base_prefix):
                rel_path = key[len(base_prefix):]
            else:
                rel_path = key[len(src_prefix):]
                if rel_path.startswith('/'): 
                    rel_path = rel_path[1:]
                
            local_base = target_dir if target_dir.endswith('/') else target_dir + os.sep
            local_path = os.path.join(local_base, rel_path)
            
        local_dir = os.path.dirname(local_path)
        if local_dir and not os.path.exists(local_dir):
            os.makedirs(local_dir)
            
        print(f"Downloading s3://{src_bucket}/{key} to {local_path}")
        try:
            s3.download_file(src_bucket, key, local_path)
        except Exception as e:
            print(f"Failed to download {key}: {e}")

def sync_local_to_s3(s3, src_path, target_bucket, target_prefix):
    if not os.path.isdir(src_path):
        target_key = target_prefix
        if target_key.endswith('/') or target_key == "":
            target_key += os.path.basename(src_path)
        print(f"Uploading {src_path} to s3://{target_bucket}/{target_key}")
        try:
            s3.upload_file(src_path, target_bucket, target_key)
        except Exception as e:
            print(f"Failed to upload {src_path}: {e}")
        return

    for root, dirs, files in os.walk(src_path):
        for file in files:
            local_path = os.path.join(root, file)
            rel_path = os.path.relpath(local_path, src_path)
            rel_path = rel_path.replace(os.sep, '/')
            
            target_key = target_prefix
            if target_key and not target_key.endswith('/'):
                target_key += '/'
            target_key += rel_path
            
            print(f"Uploading {local_path} to s3://{target_bucket}/{target_key}")
            try:
                s3.upload_file(local_path, target_bucket, target_key)
            except Exception as e:
                print(f"Failed to upload {local_path}: {e}")

def main():
    parser = argparse.ArgumentParser(description="Emulate aws s3 cp command (recursive by default)")
    parser.add_argument("source", help="Source path (s3://... or local path)")
    parser.add_argument("target", help="Target path (s3://... or local path)")
    parser.add_argument("--mfa-token", default="AUTO", help="MFA token or AUTO (default)")
    args = parser.parse_args()

    session = get_mfa_session(args.mfa_token)
    if not session:
        print("Failed to get AWS session.")
        sys.exit(1)
        
    s3 = session.client('s3', region_name='ap-southeast-1')
    
    src_is_s3 = args.source.startswith("s3://")
    tgt_is_s3 = args.target.startswith("s3://")
    
    if src_is_s3 and tgt_is_s3:
        src_bucket, src_prefix = parse_s3_url(args.source)
        tgt_bucket, tgt_prefix = parse_s3_url(args.target)
        sync_s3_to_s3(s3, src_bucket, src_prefix, tgt_bucket, tgt_prefix)
    elif src_is_s3 and not tgt_is_s3:
        src_bucket, src_prefix = parse_s3_url(args.source)
        sync_s3_to_local(s3, src_bucket, src_prefix, args.target)
    elif not src_is_s3 and tgt_is_s3:
        tgt_bucket, tgt_prefix = parse_s3_url(args.target)
        sync_local_to_s3(s3, args.source, tgt_bucket, tgt_prefix)
    else:
        print("Local to local copy is not supported by this script.")
        sys.exit(1)

if __name__ == "__main__":
    main()

#!venv/bin/python
import boto3
import sys
import argparse
from mfa_utils import generate_mfa_token

def get_mfa_session(mfa_token):
    if mfa_token == "AUTO":
        mfa_token = generate_mfa_token()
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

def list_partitions(session, bucket, prefix):
    s3 = session.client('s3', region_name='ap-southeast-1')
    try:
        print(f"Listing common prefixes under s3://{bucket}/{prefix}")
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket, Prefix=prefix, Delimiter='/')
        
        found_prefixes = []
        object_count = 0
        for page in pages:
            if 'CommonPrefixes' in page:
                for cp in page['CommonPrefixes']:
                    found_prefixes.append(cp['Prefix'])
            if 'Contents' in page:
                 object_count += len(page['Contents'])
        
        for p in found_prefixes:
            print(f"  CP: {p}")
            
        print(f"  Total objects found: {object_count}")
        
        if not found_prefixes and object_count == 0:
            print("No prefixes or objects found.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mfa_token", help="MFA code or 'AUTO'")
    parser.add_argument("--bucket", default="s3-prd-edo-data-olyp", help="S3 bucket name")
    parser.add_argument("--prefix", default="s2/data/rdb/dl_access/", help="S3 prefix")
    args = parser.parse_args()
    
    session = get_mfa_session(args.mfa_token)
    if session:
        list_partitions(session, args.bucket, args.prefix)

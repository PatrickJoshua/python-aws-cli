#!venv/bin/python
import boto3
import sys
import time
import argparse
from mfa_utils import generate_mfa_token
from urllib.parse import urlparse

def get_mfa_session():
    while True:
        mfa_token = generate_mfa_token("dev")
        sts = boto3.client('sts')
        mfa_arn = "arn:aws:iam::058264177579:mfa/authenticator@aws-edo-ipm7-dev"
        try:
            response = sts.get_session_token(SerialNumber=mfa_arn, TokenCode=mfa_token)
            creds = response['Credentials']
            return boto3.Session(
                aws_access_key_id=creds['AccessKeyId'],
                aws_secret_access_key=creds['SecretAccessKey'],
                aws_session_token=creds['SessionToken']
            )
        except Exception as e:
            print(f"Error getting MFA session: {e}. Retrying...")
            time.sleep(1)

def delete_objects(session, s3_path):
    parsed = urlparse(s3_path)
    bucket_name = parsed.netloc
    prefix = parsed.path.lstrip('/')
    
    s3 = session.resource('s3')
    bucket = s3.Bucket(bucket_name)
    
    print(f"Deleting objects in {s3_path}...")
    try:
        # Using bucket.objects.filter is efficient for large prefixes
        objects_to_delete = bucket.objects.filter(Prefix=prefix)
        
        count = 0
        # delete() on a collection handles pagination and 1000-object limits automatically
        for obj in objects_to_delete:
            obj.delete()
            count += 1
            if count % 100 == 0:
                print(f"Deleted {count} objects...")
        
        print(f"Successfully deleted {count} objects.")
        return True
    except Exception as e:
        print(f"Error deleting objects: {e}")
        return False

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Delete S3 objects with MFA support")
    parser.add_argument("s3_path", help="S3 path (e.g., s3://bucket/prefix/)")
    args = parser.parse_args()
    
    if not args.s3_path.startswith("s3://"):
        print("Error: s3_path must start with s3://")
        sys.exit(1)

    while True:
        session = get_mfa_session()
        if delete_objects(session, args.s3_path):
            break
        print("Deletion failed, retrying entire process...")
        time.sleep(1)

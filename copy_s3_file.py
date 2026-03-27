#!venv/bin/python
# copy_s3_file.py
import boto3
import sys
import argparse
import time
import pyotp

# --- Start of embedded mfa_utils logic ---
def generate_mfa_token_embedded():
    # Secret for prod environment - This is from the mfa_utils.py content
    secret = "ILTQSDWI3UUA3K6ONFIYRWUKNY2IZEOUPSEIIBMMONO5X76LVZVBZCPDERWW7HTG"
    totp = pyotp.TOTP(secret)
    # Adjusted for observed clock skew (approx 60s ahead)
    return totp.at(time.time() - 60)

def get_mfa_session_embedded(mfa_token_input):
    """
    Core function to get an MFA session.
    If mfa_token_input is "AUTO", it generates a new token.
    """
    if mfa_token_input == "AUTO":
        mfa_token = generate_mfa_token_embedded()
    else:
        mfa_token = mfa_token_input # Use provided token if not AUTO
    
    sts = boto3.client('sts')
    # ARN for MFA device - This is from the list_parts_mfa.py content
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
# --- End of embedded mfa_utils logic ---

def get_mfa_session_with_retries(mfa_input, bucket_name, retries=30, delay_seconds=5): # Increased retries to 30
    """
    Attempts to get an MFA session, retrying on failure.
    mfa_input: The token code or 'AUTO'.
    bucket_name: For logging purposes.
    retries: Number of attempts to make.
    delay_seconds: Time to wait between retries.
    """
    for attempt in range(retries):
        print(f"Attempt {attempt + 1}/{retries} to get MFA session for {bucket_name}...")
        # Call the core session getter. If mfa_input is AUTO, it will generate a new token for each call.
        session = get_mfa_session_embedded(mfa_input)
        if session:
            print(f"Successfully obtained MFA session for {bucket_name}.")
            return session
        else:
            print(f"MFA session failed for {bucket_name} on attempt {attempt + 1}.")
            if attempt < retries - 1:
                print(f"Retrying in {delay_seconds} seconds...")
                time.sleep(delay_seconds)
            else:
                print(f"MFA session failed for {bucket_name} after {retries} attempts.")
                return None
    return None # Should only be reached if retries are exhausted

def copy_s3_object(session_dev, session_uat, source_bucket, source_key, dest_bucket, dest_key):
    """
    Copies an S3 object from source to destination using provided sessions.
    """
    s3_dev = session_dev.client('s3', region_name='ap-southeast-1')
    s3_uat = session_uat.client('s3', region_name='ap-southeast-1')

    try:
        copy_source = {
            'Bucket': source_bucket,
            'Key': source_key
        }
        
        # Using f-string for this print statement
        print(f"Copying s3://{source_bucket}/{source_key} to s3://{dest_bucket}/{dest_key}...")
        
        # Use copy_object for S3 to S3 copy
        response = s3_uat.copy_object(
            Bucket=dest_bucket,
            Key=dest_key,
            CopySource=copy_source
        )
        print("Copy operation successful.")
        return True
    except Exception as e:
        print(f"Error during S3 copy operation: {e}")
        return False

if __name__ == "__main__":
    # Source and destination details
    source_bucket = "s3-dev-databricks-storage"
    dest_bucket = "s3-uat-databricks-storage"
    source_key = "s2/data/network_datamart/hourly_network_subscriber_cellsite_staging/pxn_yr=2026/pxn_mo=1/pxn_dy=6/part-00071-33a19926-24d2-4d2f-affd-1c6661854a88-c000.snappy.parquet"
    dest_key = source_key # Copy to the same path in the destination bucket

    # Using f-string for this print statement
    print(f"Attempting to copy file from {source_bucket} to {dest_bucket}...")

    # Get MFA session for DEV bucket
    print(f"Getting MFA session for source bucket: {source_bucket}...")
    dev_session = get_mfa_session_with_retries("AUTO", source_bucket)
    if not dev_session:
        print(f"Failed to get MFA session for source bucket '{source_bucket}' after retries. Exiting.")
        sys.exit(1)

    # Get MFA session for UAT bucket
    print(f"\nGetting MFA session for destination bucket: {dest_bucket}...")
    uat_session = get_mfa_session_with_retries("AUTO", dest_bucket)
    if not uat_session:
        print(f"Failed to get MFA session for destination bucket '{dest_bucket}' after retries. Exiting.")
        sys.exit(1)

    # Perform the copy operation
    success = copy_s3_object(dev_session, uat_session, source_bucket, source_key, dest_bucket, dest_key)

    if success:
        print("\nFile successfully copied.")
    else:
        print("\nFile copy failed.")
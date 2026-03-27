#!venv/bin/python
# compare_s3_buckets.py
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

def list_all_object_keys(session, bucket, prefix):
    """
    Lists all object keys under a given bucket and prefix.
    """
    s3 = session.client('s3', region_name='ap-southeast-1')
    object_keys = []
    try:
        paginator = s3.get_paginator('list_objects_v2')
        pages = paginator.paginate(Bucket=bucket, Prefix=prefix)

        for page in pages:
            if 'Contents' in page:
                for obj in page['Contents']:
                    object_keys.append(obj['Key'])
        return object_keys
    except Exception as e:
        print(f"Error listing objects in s3://{bucket}/{prefix}: {e}")
        return None

if __name__ == "__main__":
    uat_bucket = "s3-uat-databricks-storage"
    dev_bucket = "s3-dev-databricks-storage"
    # Prefix remains the same as the last turn
    prefix_path = "s2/data/network_datamart/hourly_network_subscriber_cellsite_staging/pxn_yr=2026/"

    print(f"Finding files in DEV bucket that are not in UAT bucket under prefix: {prefix_path}")

    # Get UAT session and list objects
    print(f"Getting MFA session for UAT bucket: {uat_bucket}...")
    uat_session = get_mfa_session_with_retries("AUTO", uat_bucket)
    if not uat_session:
        print(f"Failed to get MFA session for UAT bucket after retries. Exiting.")
        sys.exit(1)

    print(f"Listing objects for UAT bucket: s3://{uat_bucket}/{prefix_path}...")
    uat_object_keys = list_all_object_keys(uat_session, uat_bucket, prefix_path)
    if uat_object_keys is None:
        print(f"Failed to list objects for UAT bucket. Exiting.")
        sys.exit(1)
    print(f"Found {len(uat_object_keys)} objects in UAT bucket.")

    # Get DEV session and list objects
    print(f"\nGetting MFA session for DEV bucket: {dev_bucket}...")
    dev_session = get_mfa_session_with_retries("AUTO", dev_bucket)
    if not dev_session:
        print(f"Failed to get MFA session for DEV bucket after retries. Exiting.")
        sys.exit(1)

    print(f"Listing objects for DEV bucket: s3://{dev_bucket}/{prefix_path}...")
    dev_object_keys = list_all_object_keys(dev_session, dev_bucket, prefix_path)
    if dev_object_keys is None:
        print(f"Failed to list objects for DEV bucket. Exiting.")
        sys.exit(1)
    print(f"Found {len(dev_object_keys)} objects in DEV bucket.")

    # Compare the lists of object keys to find files in DEV but not in UAT
    uat_set = set(uat_object_keys)
    dev_set = set(dev_object_keys)
    
    files_only_in_dev = sorted(list(dev_set - uat_set))
    files_only_in_uat = sorted(list(uat_set - dev_set)) # This was checked last turn, should be empty

    print("\n--- RESULT ---")
    if not files_only_in_dev:
        print("No files found in DEV bucket that are not present in UAT bucket for the specified prefix.")
    else:
        print(f"Found {len(files_only_in_dev)} file(s) in DEV bucket that are not in UAT bucket for the prefix '{prefix_path}':")
        for file_key in files_only_in_dev:
            print(f"- {file_key}")

    # Re-state the UAT to DEV comparison for clarity
    if not files_only_in_uat:
        print("\nAs previously confirmed, all files in UAT bucket are also present in DEV bucket.")
    else:
        # This part is for completeness, but based on prior results, it should be empty.
        print(f"\nAlso found {len(files_only_in_uat)} file(s) in UAT bucket that are not in DEV bucket:")
        for file_key in files_only_in_uat:
            print(f"- {file_key}")
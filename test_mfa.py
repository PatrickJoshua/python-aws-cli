#!venv/bin/python
import boto3
import pyotp
import datetime

secret = "ILTQSDWI3UUA3K6ONFIYRWUKNY2IZEOUPSEIIBMMONO5X76LVZVBZCPDERWW7HTG"
totp = pyotp.TOTP(secret)
sts = boto3.client('sts')
mfa_arn = "arn:aws:iam::994897438290:mfa/gauth"

for offset in range(-2, 3):
    token = totp.at(datetime.datetime.now().timestamp() + offset * 30)
    print(f"Trying token {token} (offset {offset*30}s)...")
    try:
        response = sts.get_session_token(SerialNumber=mfa_arn, TokenCode=token)
        print("SUCCESS!")
        creds = response['Credentials']
        import json
        cache_data = {
            'AccessKeyId': creds['AccessKeyId'],
            'SecretAccessKey': creds['SecretAccessKey'],
            'SessionToken': creds['SessionToken'],
            'Expiration': creds['Expiration'].timestamp()
        }
        with open("aws_creds_cache.json", 'w') as f:
            json.dump(cache_data, f)
        print(f"AccessKeyId: {creds['AccessKeyId']}")
        # We stop at the first success
        break
    except Exception as e:
        print(f"Failed: {e}")

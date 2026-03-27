#!venv/bin/python
import pyotp
import time
import sys

def generate_mfa_token(env="prod"):
    # Secrets for different environments
    secrets = {
        "prod": "ILTQSDWI3UUA3K6ONFIYRWUKNY2IZEOUPSEIIBMMONO5X76LVZVBZCPDERWW7HTG",
        "dev": "ED23TYQFTTGXZABAUMYMVCB76TKKJU7EZ77FYNH6D3GINKWC22PBVV5BWBD4LZCD"
    }
    
    secret = secrets.get(env, secrets["prod"])
    totp = pyotp.TOTP(secret)
    # Adjusted for observed clock skew (approx 60s ahead)
    return totp.at(time.time() - 60)

if __name__ == "__main__":
    env = "prod"
    if len(sys.argv) > 1 and sys.argv[1] == "dev":
        env = "dev"
    print(generate_mfa_token(env))

#!venv/bin/python
import os
import io
import argparse
from urllib.parse import urlparse
import boto3
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
from s3_download import get_mfa_session

# If modifying these scopes, delete the file token.json.
SCOPES = ['https://www.googleapis.com/auth/drive.file']

def get_gdrive_service():
    creds = None
    # The file token.json stores the user's access and refresh tokens, and is
    # created automatically when the authorization flow completes for the first
    # time.
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    # If there are no (valid) credentials available, let the user log in.
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists('credentials.json'):
                print("Error: 'credentials.json' not found. Please provide it from GCP Console.")
                return None
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        # Save the credentials for the next run
        with open('token.json', 'w') as token:
            token.write(creds.to_json())

    return build('drive', 'v3', credentials=creds)

def get_or_create_folder(service, folder_name, parent_id=None):
    query = f"name = '{folder_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    if parent_id:
        query += f" and '{parent_id}' in parents"
    
    results = service.files().list(q=query, fields="files(id, name)").execute()
    items = results.get('files', [])

    if items:
        return items[0]['id']
    else:
        file_metadata = {
            'name': folder_name,
            'mimeType': 'application/vnd.google-apps.folder'
        }
        if parent_id:
            file_metadata['parents'] = [parent_id]
        
        folder = service.files().create(body=file_metadata, fields='id').execute()
        print(f"Created folder: {folder_name} (ID: {folder.get('id')})")
        return folder.get('id')

def ensure_gdrive_path(service, path_parts, root_folder_id):
    current_parent = root_folder_id
    for part in path_parts:
        if not part: continue
        current_parent = get_or_create_folder(service, part, current_parent)
    return current_parent

def transfer_s3_to_gdrive(s3_url, gdrive_folder_id):
    session = get_mfa_session("prod")
    if not session:
        print("Failed to get MFA session.")
        return

    gdrive_service = get_gdrive_service()
    if not gdrive_service:
        return

    s3 = session.client('s3')
    parsed = urlparse(s3_url)
    bucket = parsed.netloc
    full_prefix = parsed.path.lstrip('/')

    if 'eopt/' not in full_prefix:
        print(f"Error: 'eopt/' not found in S3 path: {s3_url}")
        return

    print(f"Searching for objects in s3://{bucket}/{full_prefix}...")
    paginator = s3.get_paginator('list_objects_v2')
    
    try:
        for page in paginator.paginate(Bucket=bucket, Prefix=full_prefix):
            if 'Contents' in page:
                for obj in page['Contents']:
                    key = obj['Key']
                    if key.endswith('/'): continue
                    
                    eopt_index = key.find('eopt/')
                    if eopt_index == -1: continue
                    
                    # relative_path includes the filename
                    relative_path = key[eopt_index:] 
                    path_parts = relative_path.split('/')
                    filename = path_parts[-1]
                    folders = path_parts[:-1] # Includes 'eopt' and subfolders

                    # Ensure folder structure exists in GDrive
                    target_folder_id = ensure_gdrive_path(gdrive_service, folders, gdrive_folder_id)

                    print(f"Transferring {key} -> GDrive:{relative_path}...")
                    
                    # Download from S3 to memory
                    file_obj = io.BytesIO()
                    s3.download_fileobj(bucket, key, file_obj)
                    file_obj.seek(0)

                    # Upload to GDrive
                    file_metadata = {
                        'name': filename,
                        'parents': [target_folder_id]
                    }
                    media = MediaIoBaseUpload(file_obj, mimetype='application/octet-stream', resumable=True)
                    gdrive_file = gdrive_service.files().create(body=file_metadata, media_body=media, fields='id').execute()
                    print(f"  Uploaded ID: {gdrive_file.get('id')}")

        print("Transfer complete.")
            
    except Exception as e:
        print(f"An error occurred: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Transfer EOPT files from S3 to Google Drive.")
    parser.add_argument("s3_url", help="S3 URL")
    parser.add_argument("--folder_id", default="1JJvGAlAjhUbCUJCzdskkG5WriywaYHYH", help="Target Google Drive Folder ID")
    
    args = parser.parse_args()
    transfer_s3_to_gdrive(args.s3_url, args.folder_id)

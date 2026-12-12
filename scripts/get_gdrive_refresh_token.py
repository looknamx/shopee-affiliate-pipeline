from google_auth_oauthlib.flow import InstalledAppFlow

# Download client_secrets.json (Desktop App OAuth Client) from Google Cloud Console
flow = InstalledAppFlow.from_client_secrets_file(
    "client_secrets.json",
    scopes=["https://www.googleapis.com/auth/drive"],
)
creds = flow.run_local_server(port=0)
print("GDRIVE_CLIENT_ID:", creds.client_id)
print("GDRIVE_CLIENT_SECRET:", creds.client_secret)
print("GDRIVE_REFRESH_TOKEN:", creds.refresh_token)

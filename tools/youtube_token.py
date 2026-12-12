"""Da eseguire UNA volta sul tuo PC: ottiene il refresh token YouTube.
Uso: pip install google-auth-oauthlib && python tools/youtube_token.py client_secret.json
(client_secret.json = credenziali OAuth «App desktop» scaricate da Google Cloud)"""
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], ["https://www.googleapis.com/auth/youtube"])
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
print("\nYT_CLIENT_ID     =", creds.client_id)
print("YT_CLIENT_SECRET =", creds.client_secret)
print("YT_REFRESH_TOKEN =", creds.refresh_token)

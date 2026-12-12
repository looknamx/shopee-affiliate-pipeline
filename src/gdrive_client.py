import io
import os
from pathlib import Path
from typing import Dict, List, Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

SCOPES = ["https://www.googleapis.com/auth/drive"]


class GoogleDriveClient:
    """Connect to Google Drive API via OAuth 2.0 Refresh Token for GitHub Actions."""

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        refresh_token: Optional[str] = None,
    ):
        self.client_id = client_id or os.environ["GDRIVE_CLIENT_ID"]
        self.client_secret = client_secret or os.environ["GDRIVE_CLIENT_SECRET"]
        self.refresh_token = refresh_token or os.environ["GDRIVE_REFRESH_TOKEN"]

        self.creds = Credentials(
            token=None,
            refresh_token=self.refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=self.client_id,
            client_secret=self.client_secret,
            scopes=SCOPES,
        )
        self.creds.refresh(Request())
        self.service = build("drive", "v3", credentials=self.creds, cache_discovery=False)
        self._folder_cache: Dict[str, str] = {}

    def ensure_folder(self, name: str, parent_id: str = "root") -> str:
        cache_key = f"{parent_id}/{name}"
        if cache_key in self._folder_cache:
            return self._folder_cache[cache_key]

        q = (
            f"name = '{name}' and '{parent_id}' in parents "
            "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        res = self.service.files().list(q=q, fields="files(id, name)", pageSize=1).execute()
        files = res.get("files", [])
        if files:
            folder_id = files[0]["id"]
        else:
            meta = {
                "name": name,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent_id],
            }
            created = self.service.files().create(body=meta, fields="id").execute()
            folder_id = created["id"]

        self._folder_cache[cache_key] = folder_id
        return folder_id

    def init_studio_folders(self) -> Dict[str, str]:
        root_id = self.ensure_folder("Shopee_Affiliate_Studio", "root")
        inputs_id = self.ensure_folder("01_Inputs", root_id)
        assets_id = self.ensure_folder("02_Assets_SFX_BGM_Fonts", root_id)
        temp_id = self.ensure_folder("03_Temp_Scenes", root_id)
        outputs_id = self.ensure_folder("04_Final_Outputs", root_id)

        return {
            "root": root_id,
            "inputs": inputs_id,
            "product_exports": self.ensure_folder("product_exports", inputs_id),
            "product_images": self.ensure_folder("product_images", inputs_id),
            "assets": assets_id,
            "sfx": self.ensure_folder("sfx", assets_id),
            "bgm": self.ensure_folder("bgm", assets_id),
            "fonts": self.ensure_folder("fonts", assets_id),
            "temp": temp_id,
            "outputs": outputs_id,
        }

    def list_files(self, folder_id: str) -> List[Dict[str, str]]:
        q = f"'{folder_id}' in parents and trashed = false"
        res = (
            self.service.files()
            .list(q=q, fields="files(id, name, mimeType, size)", pageSize=100)
            .execute()
        )
        return res.get("files", [])

    def download_file(self, file_id: str, dest_path: Path) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        request = self.service.files().get_media(fileId=file_id)
        with io.FileIO(dest_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        return dest_path

    def download_folder_contents(self, folder_id: str, local_dir: Path) -> List[Path]:
        local_dir.mkdir(parents=True, exist_ok=True)
        downloaded = []
        for f in self.list_files(folder_id):
            if f["mimeType"] == "application/vnd.google-apps.folder":
                continue
            target = local_dir / f["name"]
            if not target.exists():
                self.download_file(f["id"], target)
            downloaded.append(target)
        return downloaded

    def upload_file(
        self,
        local_path: Path,
        folder_id: str,
        make_public: bool = False,
    ) -> Dict[str, str]:
        q = f"name = '{local_path.name}' and '{folder_id}' in parents and trashed = false"
        existing = self.service.files().list(q=q, fields="files(id)", pageSize=1).execute().get("files", [])
        media = MediaFileUpload(str(local_path), resumable=True)

        if existing:
            file_id = existing[0]["id"]
            uploaded = (
                self.service.files()
                .update(fileId=file_id, media_body=media, fields="id, webViewLink, webContentLink")
                .execute()
            )
        else:
            meta = {"name": local_path.name, "parents": [folder_id]}
            uploaded = (
                self.service.files()
                .create(body=meta, media_body=media, fields="id, webViewLink, webContentLink")
                .execute()
            )

        if make_public:
            self.service.permissions().create(
                fileId=uploaded["id"],
                body={"type": "anyone", "role": "reader"},
            ).execute()
            uploaded = (
                self.service.files()
                .get(fileId=uploaded["id"], fields="id, webViewLink, webContentLink")
                .execute()
            )

        return uploaded

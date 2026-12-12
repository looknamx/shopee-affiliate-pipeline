# Shopee Affiliate Automated Video Pipeline

Automated 9:16 (1080x1920) product review video pipeline running on **GitHub Actions**, connected to **Google Drive API** (OAuth 2.0), and controlled via **Discord Bot** or **Web Action UI**.

## Setup Guide

### 1. Google Drive OAuth 2.0 Refresh Token
1. Create an **OAuth 2.0 Client ID (Desktop App)** in Google Cloud Console and enable **Google Drive API**.
2. Download the credentials JSON as `client_secrets.json` in this folder.
3. Run `python scripts/get_gdrive_refresh_token.py` once locally and copy the printed `GDRIVE_CLIENT_ID`, `GDRIVE_CLIENT_SECRET`, and `GDRIVE_REFRESH_TOKEN`.

### 2. GitHub Repository Secrets
Add these under **Settings -> Secrets and variables -> Actions**:
- `GEMINI_API_KEY` (required)
- `GDRIVE_CLIENT_ID`, `GDRIVE_CLIENT_SECRET`, `GDRIVE_REFRESH_TOKEN` (required)
- `DISCORD_BOT_TOKEN` (required for bot reply to channel)
- `DISCORD_WEBHOOK_URL` (optional, for Web Action UI notifications)
- `ELEVENLABS_API_KEY`, `MINIMAX_API_KEY` (optional, for Pro modes)

### 3. Run Discord Bot (`bot/bot.py`)
```bash
pip install -r bot/requirements-bot.txt
export DISCORD_BOT_TOKEN="..."
export GITHUB_TOKEN="github_pat_..."
export GITHUB_REPO="owner/shopee-affiliate-pipeline"
python bot/bot.py
```
In Discord, attach a product image and send:
`!review "พัดลมพกพา 100 ระดับ" --price "259 บาท" --url "https://shope.ee/xxx" --desc "ลมแรง แบตอึด"`

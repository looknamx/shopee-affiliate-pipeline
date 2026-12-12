import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass
class PipelineConfig:
    job_id: str
    product_name: str
    shopee_url: str
    description: str
    price: str
    image_url: str
    video_mode: str        # ken_burns | veo | minimax
    tts_mode: str          # edge_tts | elevenlabs
    duration_sec: int
    discord_channel_id: str

    gemini_api_key: str
    elevenlabs_api_key: str
    minimax_api_key: str
    discord_webhook_url: str
    discord_bot_token: str

    workdir: Path = Path("workdir")

    @property
    def assets_dir(self) -> Path:
        return self.workdir / "assets"

    @property
    def sfx_dir(self) -> Path:
        return self.assets_dir / "sfx"

    @property
    def bgm_dir(self) -> Path:
        return self.assets_dir / "bgm"

    @property
    def fonts_dir(self) -> Path:
        return self.assets_dir / "fonts"

    @property
    def job_dir(self) -> Path:
        return self.workdir / "temp" / self.job_id

    @property
    def output_dir(self) -> Path:
        return self.workdir / "output" / self.job_id

    def ensure_dirs(self) -> None:
        for p in [
            self.sfx_dir,
            self.bgm_dir,
            self.fonts_dir,
            self.job_dir / "images",
            self.job_dir / "clips",
            self.job_dir / "audio",
            self.output_dir,
        ]:
            p.mkdir(parents=True, exist_ok=True)


def load_config_from_env() -> PipelineConfig:
    job_id = os.environ.get("INPUT_JOB_ID", "").strip()
    if not job_id:
        job_id = f"job_{int(time.time())}_{uuid.uuid4().hex[:6]}"

    dur_raw = os.environ.get("INPUT_DURATION_SEC", "25").strip() or "25"
    duration_sec = max(15, min(45, int(dur_raw)))

    cfg = PipelineConfig(
        job_id=job_id,
        product_name=os.environ["INPUT_PRODUCT_NAME"].strip(),
        shopee_url=os.environ.get("INPUT_SHOPEE_URL", "").strip(),
        description=os.environ.get("INPUT_DESCRIPTION", "").strip(),
        price=os.environ.get("INPUT_PRICE", "").strip(),
        image_url=os.environ.get("INPUT_IMAGE_URL", "").strip(),
        video_mode=os.environ.get("INPUT_VIDEO_MODE", "ken_burns").strip() or "ken_burns",
        tts_mode=os.environ.get("INPUT_TTS_MODE", "edge_tts").strip() or "edge_tts",
        duration_sec=duration_sec,
        discord_channel_id=os.environ.get("INPUT_DISCORD_CHANNEL_ID", "").strip(),
        gemini_api_key=os.environ["GEMINI_API_KEY"].strip(),
        elevenlabs_api_key=os.environ.get("ELEVENLABS_API_KEY", "").strip(),
        minimax_api_key=os.environ.get("MINIMAX_API_KEY", "").strip(),
        discord_webhook_url=os.environ.get("DISCORD_WEBHOOK_URL", "").strip(),
        discord_bot_token=os.environ.get("DISCORD_BOT_TOKEN", "").strip(),
    )
    cfg.ensure_dirs()
    return cfg

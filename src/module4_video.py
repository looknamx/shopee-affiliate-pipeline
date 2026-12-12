import base64
import subprocess
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

import requests
from google import genai
from google.genai import types


def _run_ffmpeg(cmd: list) -> None:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg Error:\n{res.stderr[-800:]}")


class BaseVideoAdapter(ABC):
    @abstractmethod
    def render_scene(
        self,
        image_path: Path,
        prompt: str,
        motion: str,
        duration_sec: float,
        out_path: Path,
    ) -> Path:
        pass


class KenBurnsVideoAdapter(BaseVideoAdapter):
    """Mode C (Default on GitHub Actions CPU): FFmpeg zoompan 9:16 motion."""

    def render_scene(
        self,
        image_path: Path,
        prompt: str,
        motion: str,
        duration_sec: float,
        out_path: Path,
    ) -> Path:
        fps = 30
        frames = max(30, int(round(duration_sec * fps)))

        if motion == "zoom_in":
            zp = f"zoompan=z='min(zoom+0.0015,1.25)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
        elif motion == "zoom_out":
            zp = f"zoompan=z='if(lte(zoom,1.0),1.25,max(1.0,zoom-0.0015))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
        elif motion == "pan_left":
            zp = f"zoompan=z='1.15':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
        elif motion == "pan_right":
            zp = f"zoompan=z='1.15':x='(iw-iw/zoom)*(on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
        else:
            zp = f"zoompan=z='1.0':x='0':y='0':d={frames}:s=1080x1920:fps={fps}"

        vf = f"scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,{zp},format=yuv420p"
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", str(image_path),
            "-vf", vf,
            "-t", f"{duration_sec:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps),
            str(out_path),
        ]
        _run_ffmpeg(cmd)
        return out_path


class VeoVideoAdapter(BaseVideoAdapter):
    """Mode B: Gemini Veo API via google-genai SDK with polling."""

    def __init__(self, client: genai.Client, model: str = "veo-2.0-generate-001"):
        self.client = client
        self.model = model

    def render_scene(
        self,
        image_path: Path,
        prompt: str,
        motion: str,
        duration_sec: float,
        out_path: Path,
    ) -> Path:
        image_bytes = image_path.read_bytes()
        operation = self.client.models.generate_videos(
            model=self.model,
            prompt=f"Vertical 9:16 commercial video, {motion} camera motion: {prompt}",
            image=types.Image(image_bytes=image_bytes, mime_type="image/png"),
            config=types.GenerateVideosConfig(
                aspect_ratio="9:16",
                duration_seconds=max(5, min(8, int(round(duration_sec)))),
            ),
        )
        while not operation.done:
            time.sleep(10)
            operation = self.client.operations.get(operation)

        generated = operation.response.generated_videos[0]
        raw_path = out_path.with_suffix(".raw.mp4")
        self.client.files.download(file=generated.video)
        generated.video.save(str(raw_path))

        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(raw_path),
            "-t", f"{duration_sec:.2f}",
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-an",
            str(out_path),
        ]
        _run_ffmpeg(cmd)
        raw_path.unlink(missing_ok=True)
        return out_path


class MiniMaxVideoAdapter(BaseVideoAdapter):
    """Mode A: MiniMax Hailuo Video Generation API with polling."""

    def __init__(self, api_key: str, model: str = "MiniMax-Hailuo-02"):
        self.api_key = api_key
        self.model = model
        self.base_url = "https://api.minimax.io/v1"

    def render_scene(
        self,
        image_path: Path,
        prompt: str,
        motion: str,
        duration_sec: float,
        out_path: Path,
    ) -> Path:
        b64 = base64.b64encode(image_path.read_bytes()).decode("utf-8")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

        create_res = requests.post(
            f"{self.base_url}/video_generation",
            headers=headers,
            json={
                "model": self.model,
                "prompt": f"{prompt}, camera {motion}",
                "first_frame_image": f"data:image/png;base64,{b64}",
                "duration": 6,
                "resolution": "1080P",
            },
            timeout=30,
        )
        create_res.raise_for_status()
        task_id = create_res.json()["task_id"]

        file_id = None
        for _ in range(60):
            time.sleep(10)
            q_res = requests.get(
                f"{self.base_url}/query/video_generation?task_id={task_id}",
                headers=headers,
                timeout=30,
            )
            q_res.raise_for_status()
            data = q_res.json()
            if data.get("status") == "Success":
                file_id = data["file_id"]
                break
            if data.get("status") == "Fail":
                raise RuntimeError(f"MiniMax Task Failed: {data}")

        if not file_id:
            raise TimeoutError("MiniMax Video Generation Timeout")

        dl_meta = requests.get(
            f"{self.base_url}/files/retrieve?file_id={file_id}",
            headers=headers,
            timeout=30,
        ).json()
        video_url = dl_meta["file"]["download_url"]
        raw_path = out_path.with_suffix(".raw.mp4")
        raw_path.write_bytes(requests.get(video_url, timeout=120).content)

        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(raw_path),
            "-t", f"{duration_sec:.2f}",
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-an",
            str(out_path),
        ]
        _run_ffmpeg(cmd)
        raw_path.unlink(missing_ok=True)
        return out_path


def render_all_scenes(
    scenes: list,
    scene_images: dict,
    scene_durations: dict,
    clips_dir: Path,
    video_mode: str,
    gemini_client: Optional[genai.Client] = None,
    minimax_api_key: str = "",
) -> dict:
    """Render video clips per scene using Adapter Pattern with Ken Burns fallback."""
    fallback = KenBurnsVideoAdapter()
    if video_mode == "veo" and gemini_client is not None:
        primary: BaseVideoAdapter = VeoVideoAdapter(gemini_client)
    elif video_mode == "minimax" and minimax_api_key:
        primary = MiniMaxVideoAdapter(minimax_api_key)
    else:
        primary = fallback

    clips = {}
    for scene in scenes:
        sid = scene["scene_id"]
        out_path = clips_dir / f"scene_{sid:02d}.mp4"
        if out_path.exists():
            clips[sid] = out_path
            continue

        dur = scene_durations.get(sid, scene["duration_sec"])
        img = scene_images[sid]
        try:
            primary.render_scene(img, scene["visual_prompt"], scene["camera_motion"], dur, out_path)
        except Exception as e:
            print(f"Video Adapter ({video_mode}) scene {sid} failed ({e}) -> fallback to Ken Burns")
            fallback.render_scene(img, scene["visual_prompt"], scene["camera_motion"], dur, out_path)
        clips[sid] = out_path

    return clips

import asyncio
import random
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

import edge_tts
from elevenlabs.client import ElevenLabs
from gtts import gTTS
from tenacity import retry, stop_after_attempt, wait_exponential


def get_audio_duration(audio_path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return float(res.stdout.strip())


async def _edge_tts_save(text: str, out_path: Path, voice: str, rate: str) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_path))


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=8))
def _save_edge_tts_with_retry(text: str, out_path: Path, voice: str, rate: str) -> None:
    asyncio.run(_edge_tts_save(text, out_path, voice, rate))


def _synthesize_free_thai(text: str, out_path: Path, voice: str, rate: str) -> None:
    """Try edge-tts with retries (Premwadee -> Niwat), then fall back to gTTS if blocked."""
    for candidate_voice in [voice, "th-TH-NiwatNeural"]:
        try:
            _save_edge_tts_with_retry(text, out_path, candidate_voice, rate)
            return
        except Exception as e:
            print(f"edge-tts ({candidate_voice}) failed ({e})")
    print("Falling back to gTTS (th)...")
    gTTS(text=text, lang="th", slow=False).save(str(out_path))


def synthesize_voiceovers(
    scenes: list,
    audio_dir: Path,
    tts_mode: str = "edge_tts",
    elevenlabs_api_key: str = "",
    edge_voice: str = "th-TH-PremwadeeNeural",
    edge_rate: str = "+15%",
    eleven_voice_id: str = "21m00Tcm4TlvDq8ikWAM",
) -> Tuple[Dict[int, Path], Dict[int, float]]:
    """Synthesize Thai voiceover per scene and return exact durations."""
    voice_paths: Dict[int, Path] = {}
    durations: Dict[int, float] = {}

    eleven_client = ElevenLabs(api_key=elevenlabs_api_key) if (tts_mode == "elevenlabs" and elevenlabs_api_key) else None

    for scene in scenes:
        sid = scene["scene_id"]
        out_path = audio_dir / f"voice_{sid:02d}.mp3"

        if not out_path.exists():
            text = scene["narration_text"]
            if eleven_client is not None:
                try:
                    audio_stream = eleven_client.text_to_speech.convert(
                        voice_id=eleven_voice_id,
                        model_id="eleven_multilingual_v2",
                        text=text,
                        voice_settings={"stability": 0.55, "similarity_boost": 0.75},
                    )
                    with open(out_path, "wb") as f:
                        for chunk in audio_stream:
                            f.write(chunk)
                except Exception as e:
                    print(f"ElevenLabs TTS scene {sid} failed ({e}) -> fallback to free Thai TTS")
                    _synthesize_free_thai(text, out_path, edge_voice, edge_rate)
            else:
                _synthesize_free_thai(text, out_path, edge_voice, edge_rate)

        dur = get_audio_duration(out_path)
        voice_paths[sid] = out_path
        durations[sid] = round(dur + 0.25, 2)

    return voice_paths, durations


def build_mixed_audio(
    scenes: list,
    voice_paths: Dict[int, Path],
    scene_durations: Dict[int, float],
    sfx_dir: Path,
    bgm_dir: Path,
    out_audio_path: Path,
) -> Path:
    """Concatenate voiceovers, overlay SFX by cue, and mix BGM with sidechain auto-ducking."""
    audio_dir = out_audio_path.parent
    padded_voices: List[Path] = []
    sfx_events: List[Tuple[float, Path]] = []

    current_offset = 0.0
    for scene in scenes:
        sid = scene["scene_id"]
        dur = scene_durations[sid]
        v_path = voice_paths[sid]
        padded_path = audio_dir / f"voice_pad_{sid:02d}.wav"

        subprocess.run([
            "ffmpeg", "-y", "-i", str(v_path),
            "-af", f"apad=whole_dur={dur:.2f}",
            "-ar", "44100", "-ac", "2", str(padded_path),
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        padded_voices.append(padded_path)

        cue = scene.get("sfx_cue", "none")
        if cue and cue != "none":
            for ext in [".wav", ".mp3"]:
                candidate = sfx_dir / f"{cue}{ext}"
                if candidate.exists():
                    sfx_events.append((current_offset, candidate))
                    break

        current_offset += dur

    concat_list = audio_dir / "voice_concat.txt"
    concat_list.write_text("\n".join([f"file '{p.resolve()}'" for p in padded_voices]), encoding="utf-8")
    voice_master = audio_dir / "voice_master.wav"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(voice_master),
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)

    voice_with_sfx = audio_dir / "voice_with_sfx.wav"
    if sfx_events:
        inputs = ["-i", str(voice_master)]
        filters = ["[0:a]volume=1.0[v0]"]
        mix_labels = ["[v0]"]
        for idx, (offset_sec, sfx_path) in enumerate(sfx_events, start=1):
            inputs.extend(["-i", str(sfx_path)])
            delay_ms = int(offset_sec * 1000)
            filters.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms},volume=0.45[s{idx}]")
            mix_labels.append(f"[s{idx}]")
        filters.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[aout]")
        subprocess.run([
            "ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters),
            "-map", "[aout]", str(voice_with_sfx),
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    else:
        voice_with_sfx = voice_master

    bgm_files = [p for p in bgm_dir.glob("*") if p.suffix.lower() in [".mp3", ".wav", ".m4a"]]
    if bgm_files:
        bgm_file = random.choice(bgm_files)
        total_dur = current_offset
        fc = (
            "[1:a]volume=0.22[bgm];"
            "[0:a]asplit=2[vo_sc][vo_mix];"
            "[bgm][vo_sc]sidechaincompress=threshold=0.02:ratio=6:attack=50:release=350[bgm_ducked];"
            "[vo_mix][bgm_ducked]amix=inputs=2:duration=first:normalize=0[final_a]"
        )
        subprocess.run([
            "ffmpeg", "-y",
            "-i", str(voice_with_sfx),
            "-stream_loop", "-1", "-i", str(bgm_file),
            "-t", f"{total_dur:.2f}",
            "-filter_complex", fc,
            "-map", "[final_a]",
            str(out_audio_path),
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    else:
        out_audio_path.write_bytes(voice_with_sfx.read_bytes())

    return out_audio_path

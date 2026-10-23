"""Runs in a disposable subprocess. Models never share GPU lifetime."""
import json
import os
import shutil
import socket
import sys
from pathlib import Path

# Enforce offline loading even if a provider attempts an implicit download.
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", ACESTEP_INIT_LLM="false")


def offline_connect(*args, **kwargs):
    raise RuntimeError("모델 자동 다운로드/네트워크 연결은 차단되어 있습니다.")


def main():
    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    socket.socket.connect = offline_connect
    output = Path(payload["output"])
    if payload["kind"] == "speech":
        model_path = Path(payload["model_path"])
        if not (model_path / "config.json").is_file():
            raise ValueError("Qwen3-TTS 로컬 모델이 없습니다. 별도 다운로드 승인이 필요합니다.")
        import torch
        import soundfile as sf
        from qwen_tts import Qwen3TTSModel
        if payload.get("seed") is not None:
            torch.manual_seed(int(payload["seed"]))
        model = Qwen3TTSModel.from_pretrained(str(model_path), device_map="cpu", dtype=torch.float32, attn_implementation="sdpa", local_files_only=True)
        mode = payload.get("mode", "clone")
        if mode == "clone":
            prompt = model.create_voice_clone_prompt(ref_audio=payload["reference"], ref_text=payload["transcript"])
            best_wave, best_score, rate = None, -1.0, None
            attempts = 0
            for attempt in range(int(payload.get("max_attempts", 1))):
                if payload.get("seed") is not None:
                    torch.manual_seed(int(payload["seed"]) + attempt)
                waveforms, rate = model.generate_voice_clone(text=payload["text"], language=payload["language"], voice_clone_prompt=prompt, max_new_tokens=2048)
                attempts += 1
                wave = waveforms[0]
                if payload.get("score_output"):
                    import librosa
                    import numpy as np
                    candidate = np.asarray(wave, dtype=np.float32)
                    if rate != model.model.speaker_encoder_sample_rate:
                        candidate = librosa.resample(candidate, orig_sr=rate, target_sr=model.model.speaker_encoder_sample_rate)
                    try:
                        embedding = model.model.extract_speaker_embedding(candidate, model.model.speaker_encoder_sample_rate)
                        similarity = torch.nn.functional.cosine_similarity(prompt[0].ref_spk_embedding.float(), embedding.float(), dim=0).item()
                        score = similarity if -1 <= similarity <= 1 else -1.0
                    except (RuntimeError, ValueError):
                        score = -1.0
                else:
                    score = 0.0
                if score > best_score or best_wave is None:
                    best_wave, best_score = wave, score
                if score >= float(payload.get("min_speaker_similarity", 1.0)):
                    break
            waveforms = [best_wave]
            if payload.get("score_output"):
                Path(payload["score_output"]).write_text(json.dumps({"speaker_similarity": best_score, "attempts": attempts}), encoding="utf-8")
        elif mode == "preset":
            waveforms, rate = model.generate_custom_voice(text=payload["text"], language=payload["language"], speaker=payload["speaker"], max_new_tokens=2048)
        elif mode == "design":
            waveforms, rate = model.generate_voice_design(text=payload["text"], language=payload["language"], instruct=payload["instruct"], max_new_tokens=2048)
        else:
            raise ValueError("지원하지 않는 음성 생성 방식입니다.")
        sf.write(str(output), waveforms[0], rate)
    else:
        root = Path(payload["model_path"])
        for name in ("acestep-v15-turbo/model.safetensors", "vae/diffusion_pytorch_model.safetensors", "Qwen3-Embedding-0.6B/model.safetensors", "acestep-5Hz-lm-1.7B/model.safetensors"):
            if not (root / name).is_file():
                raise ValueError(f"ACE-Step 로컬 파일이 없습니다: {name}")
        from acestep.handler import AceStepHandler
        from acestep.llm_inference import LLMHandler
        from acestep.inference import GenerationParams, GenerationConfig, generate_music
        os.environ["ACESTEP_CHECKPOINTS_DIR"] = str(root)
        handler = AceStepHandler()
        status, ok = handler.initialize_service(project_root=str(root.parent), config_path="acestep-v15-turbo", device="cpu", offload_to_cpu=True, offload_dit_to_cpu=True, quantization=None, compile_model=False)
        if not ok:
            raise RuntimeError(status)
        params = GenerationParams(caption=payload["prompt"], lyrics="[Instrumental]", instrumental=True, duration=payload["seconds"], seed=payload["seed"], thinking=False, use_cot_metas=False, use_cot_caption=False, use_cot_language=False)
        config = GenerationConfig(batch_size=1, use_random_seed=False, seeds=[payload["seed"]], audio_format="wav")
        result = generate_music(handler, LLMHandler(), params, config, save_dir=str(output.parent))
        if not result.success or not result.audios:
            raise RuntimeError(str(result.error or "음악 생성 실패"))
        generated = Path(result.audios[0]["path"]).resolve()
        if not generated.is_file():
            raise RuntimeError("생성된 음악 파일을 찾을 수 없습니다.")
        if generated != output.resolve() and generated.is_relative_to(output.parent.resolve()):
            shutil.move(str(generated), str(output))
        elif generated != output.resolve():
            shutil.copyfile(generated, output)


if __name__ == "__main__":
    main()

import math
import re
from pathlib import Path

from . import media
from .studio import digest
from .storage import contained


def subtitle_chunks(text, limit=42):
    sentences = [match.group().strip() for match in re.finditer(r"[^.!?。！？]+[.!?。！？]*", text.replace("\n", " ")) if match.group().strip()]
    chunks = []
    for sentence in sentences:
        while len(sentence) > limit:
            boundary = sentence.rfind(" ", 0, limit + 1)
            boundary = boundary if boundary >= limit // 2 else limit
            chunks.append(sentence[:boundary].strip())
            sentence = sentence[boundary:].strip()
        if sentence:
            chunks.append(sentence)
    return chunks or [text.strip()]


def timed_subtitles(text, start, end, limit=42):
    chunks = subtitle_chunks(text, limit=limit)
    total = sum(max(1, len(chunk)) for chunk in chunks)
    elapsed = 0
    entries = []
    for index, chunk in enumerate(chunks):
        chunk_start = start + (end - start) * elapsed / total
        elapsed += max(1, len(chunk))
        chunk_end = end if index == len(chunks) - 1 else start + (end - start) * elapsed / total
        entries.append((chunk_start, chunk_end, chunk))
    return entries


def render(studio, doc, request, job_id, cancel):
    pid, lang = doc["project_id"], request["language_code"]
    localized = next(item for item in doc["localized_content"] if item["language_code"] == lang)
    output = doc["output_settings"]
    video_format = request.get("video_format", "landscape")
    portrait = video_format == "shorts"
    width, height = (1080, 1920) if portrait else (1920, 1080)
    subtitle_options = {"style": output.get("subtitle_style", "cozy"),
                        "font": output.get("subtitle_font", "Malgun Gothic"),
                        "font_size": output.get("subtitle_size", 38),
                        "margin_v": output.get("subtitle_margin_v", 90),
                        "width": width, "height": height}
    ordered = sorted(doc["scenes"], key=lambda s:s["order"])
    if request.get("scene_id"):
        ordered = [s for s in ordered if s["scene_id"] == request["scene_id"]]
    if not ordered:
        raise ValueError("렌더링할 장면이 없습니다.")
    root = studio.storage.project_root(pid)
    work = contained(root, f"languages/{lang}/output/{job_id}")
    work.mkdir(parents=True)
    clips, lengths, transitions, entries, timeline = [], [], [], [], []
    offset = 0.0
    assets = studio.assets(pid)
    for position, scene in enumerate(ordered):
        if cancel.is_set():
            raise media.Cancelled()
        image = contained(root, scene["image_path"])
        if not image.is_file():
            raise ValueError(f"{scene['scene_id']}: 이미지가 없습니다.")
        content = next(s for s in localized["scenes"] if s["scene_id"] == scene["scene_id"])
        if not content["dialogues"]:
            raise ValueError(f"{scene['scene_id']}: 대사가 없습니다.")
        outgoing = min(scene["transition_ms"] / 1000, 1.0) if position < len(ordered)-1 else 0
        incoming = transitions[-1] if transitions else 0
        folder = work / f"scene-{position}"
        folder.mkdir()
        parts, scene_entries, speech_ids = [(None, incoming)], [], []
        cursor = incoming
        for line in content["dialogues"]:
            asset = studio.current_speech(pid, localized, line)
            if not asset:
                raise ValueError(f"{lang} / {line['dialogue_id']}: 현재 원고에 맞는 음성이 없습니다. 음성을 먼저 생성하세요.")
            length = media.duration(studio.path(asset))
            start = max(0, cursor + line.get("subtitle_offset_ms", 0) / 1000)
            end = max(start + .1, cursor + length + line.get("subtitle_offset_ms", 0) / 1000)
            if line["subtitle"]:
                scene_entries.extend(timed_subtitles(line["subtitle"], start, end, limit=24 if portrait else 42))
            parts.append((studio.path(asset), line["pause_after_ms"] / 1000))
            speech_ids.append(asset["sha256"])
            timeline.append({"scene_id":scene["scene_id"], "dialogue_id":line["dialogue_id"], "start":offset+cursor, "end":offset+cursor+length, "subtitle":line["subtitle"]})
            cursor += length + line["pause_after_ms"] / 1000
        total = math.ceil((cursor + max(.5, outgoing)) * 30) / 30
        parts.append((None, total - cursor))
        scene_entries = [(s, min(e, total), t) for s,e,t in scene_entries if s < total]
        entries.extend((s+offset,e+offset,t) for s,e,t in scene_entries)
        media.subtitles(scene_entries, folder, **subtitle_options)
        voice = folder / "voice.wav"
        media.join_wavs(parts, voice)
        localized_scene = content
        scene_music_id = localized_scene.get("music_asset_id")
        global_music_id = localized.get("music_asset_id")
        music_id = None if localized_scene.get("music_disabled") else scene_music_id or global_music_id
        music = None
        if request.get("include_music", True) and music_id:
            music = next((a for a in assets if a["id"] == music_id and a["kind"] == "music" and a["metadata"].get("language_code") in (None, lang) and studio.path(a).is_file()), None)
            if not music:
                raise ValueError(f"{lang} / {scene['scene_id']}: 배치한 음악을 찾을 수 없습니다. 배경음악 화면에서 다시 선택하세요.")
        audio = voice
        if music:
            if music["metadata"].get("trial"):
                raise ValueError("시험용 클라우드 결과물은 제작에 사용할 수 없습니다.")
            loop = folder / "loop.wav"
            whole_video = bool(global_music_id) and not scene_music_id
            media.loop_music(studio.path(music), total, loop, cancel, start_seconds=offset if whole_video else 0, continuous=whole_video and position < len(ordered)-1)
            audio = folder / "mixed.wav"
            gain = request.get("music_gain_db", -18)
            media.ffmpeg(["-i",voice,"-i",loop,"-filter_complex",f"[0:a]asplit=2[voice][side];[1:a]volume={gain}dB[bg];[bg][side]sidechaincompress=threshold=0.015:ratio=8:attack=20:release=400[duck];[voice][duck]amix=inputs=2:normalize=0,alimiter=limit=0.95[out]","-map","[out]","-c:a","pcm_s16le",audio],cancel)
        signature = digest({"image":__import__('hashlib').sha256(image.read_bytes()).hexdigest(), "speech":speech_ids,"scene":scene,"lines":content["dialogues"],"music":music["sha256"] if music else None,"music_offset":offset if music and whole_video else 0,"gain":request.get("music_gain_db",-18),"incoming":incoming,"outgoing":outgoing,"subtitles":output["subtitles"],"subtitle_options":subtitle_options,"video_format":video_format})
        cached = next((a for a in assets if a["kind"] == "scene-video" and a["metadata"].get("signature") == signature and studio.path(a).is_file()),None)
        if cached and not request.get("force"):
            clip = studio.path(cached)
        else:
            clip = folder / "scene.mp4"
            frames = round(total * 30)
            motion = scene["motion"]
            zoom = "1" if motion == "none" else (f"1.08-0.08*on/{frames}" if motion == "zoom_out" else f"1+0.08*on/{frames}" if motion == "zoom_in" else "1.08")
            x = f"(iw-iw/zoom)*on/{frames}" if motion == "pan_right" else f"(iw-iw/zoom)*(1-on/{frames})" if motion == "pan_left" else "iw/2-iw/zoom/2"
            frame = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                     f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x172d30") if portrait else (
                     f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}")
            vf = f"{frame},zoompan=z='{zoom}':x='{x}':y='ih/2-ih/zoom/2':d={frames}:s={width}x{height}:fps=30,setsar=1"
            if doc["output_settings"]["subtitles"] == "burn_in":
                vf += ",ass=subtitles.ass"
            media.ffmpeg(["-i",image,"-i",audio,"-vf",vf,"-t",total,"-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-c:a","aac","-ar","48000","-ac","2","-movflags","+faststart",clip],cancel,cwd=folder)
            studio.register(clip,"scene-video",pid,{"language_code":lang,"scene_id":scene["scene_id"],"signature":signature,"duration":total,"video_format":video_format})
        clips.append(clip); lengths.append(total); transitions.append(outgoing)
        offset += total-outgoing
        studio.state(job_id,"running",.8*(position+1)/len(ordered))
    final = work / f"{pid}_{lang}.mp4"
    # Pairwise merges keep filter graph memory bounded for a 4GB laptop.
    previous, accumulated = clips[0], lengths[0]
    for index in range(1,len(clips)):
        transition = transitions[index-1]
        merged = work / f"merge-{index}.mp4"
        if transition > 0:
            filters = f"[0:v]settb=AVTB[v0];[1:v]settb=AVTB[v1];[v0][v1]xfade=transition=fade:duration={transition}:offset={accumulated-transition}[v];[0:a][1:a]acrossfade=d={transition}[a]"
        else:
            filters = "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]"
        media.ffmpeg(["-i",previous,"-i",clips[index],"-filter_complex_threads","1","-filter_complex",filters,"-map","[v]","-map","[a]","-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",merged],cancel)
        previous=merged; accumulated += lengths[index]-transition
        studio.state(job_id,"running",.8+.18*index/max(1,len(clips)-1))
    __import__('shutil').copyfile(previous,final)
    media.subtitles(entries,work,**subtitle_options)
    (work/"timeline.json").write_text(__import__('json').dumps(timeline,ensure_ascii=False,indent=2),encoding="utf-8")
    for name in ("subtitles.srt","subtitles.ass","timeline.json"):
        studio.register(work/name,"subtitle" if name.endswith((".srt",".ass")) else "timeline",pid,{"language_code":lang})
    result = studio.register(final,"video",pid,{"language_code":lang,"duration":accumulated,"scene_id":request.get("scene_id"),"document_hash":digest(doc),"video_format":video_format,"trial":False})
    return {"assets":[result["id"]],"timeline":timeline,"path":str(final)}

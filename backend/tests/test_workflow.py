import io
import json
import math
import struct
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.studio import digest
from app import media


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FAIRYTALE_DATA_ROOT",str(tmp_path/"data"))
    monkeypatch.setenv("FAIRYTALE_CONFIG_HOME",str(tmp_path/"config"))
    with TestClient(app,base_url="http://127.0.0.1:8000") as value:
        value.headers["X-FairyTale-Client"]="local-web"
        token=value.get("/api/session").json()["token"]
        value.headers["X-FairyTale-Token"]=token
        yield value


def wav(seconds=.4):
    buffer=io.BytesIO()
    with wave.open(buffer,"wb") as output:
        output.setparams((1,2,24000,0,"NONE","not compressed"))
        output.writeframes(b"".join(struct.pack("<h",round(1500*math.sin(i*2*math.pi*220/24000))) for i in range(round(seconds*24000))))
    return buffer.getvalue()


def sample(client):
    source=Path(__file__).resolve().parents[2]/"examples/moon-forest.multilingual.json"
    doc=json.loads(source.read_text(encoding="utf-8"))
    response=client.post("/api/projects/import",json=doc)
    assert response.status_code==201,response.text
    return response.json()


def wait_job(client,pid,job_id,timeout=180):
    started=time.monotonic()
    while time.monotonic()-started<timeout:
        jobs=client.get(f"/api/projects/{pid}/jobs").json()
        job=next(j for j in jobs if j["job_id"]==job_id)
        if job["status"] in ("completed","failed","cancelled"):
            return job
        time.sleep(.3)
    pytest.fail("job timed out")


def test_access_validation_and_conflicts(client):
    assert client.get('/api/projects',headers={'Origin':'https://evil.example'}).status_code==403
    assert client.get('/api/projects',headers={'X-FairyTale-Token':'wrong'}).status_code==401
    assert client.get('/api/projects',headers={'Host':'evil.example'}).status_code==400
    record=sample(client);doc=record['document'];pid=doc['project_id']
    assert client.post('/api/projects/import',json=doc).status_code==409
    unsafe=json.loads(json.dumps(doc));unsafe['project_id']='another';unsafe['scenes'][0]['image_path']='../secrets.png'
    assert client.post('/api/projects/import',json=unsafe).status_code==422
    assert client.put(f'/api/projects/{pid}',json={'revision':99,'document':doc}).status_code==409
    assert client.get('/api/projects').json()[0]['languages']==['ko-KR','en-US','es-ES']
    assert client.post(f'/api/projects/{pid}/jobs',json={'kind':'speech','language_code':'ko-KR','provider':'unsupported'}).status_code==422


def test_voice_lifecycle_and_missing_model(client):
    sample(client)
    upload=client.post('/api/voices/reference',files={'file':('ref.wav',wav(),'audio/wav')})
    assert upload.status_code==200,upload.text
    asset=upload.json()
    response=client.post('/api/voices',json={'name':'Test voice','reference_asset_id':asset['id'],'reference_text':'test','reference_language':'en-US'})
    assert response.status_code==200,response.text
    voice=response.json()
    assert client.get('/api/voices').json()[0]['profile_id']==voice['profile_id']
    updated=client.put(f"/api/voices/{voice['profile_id']}",json={'name':'Updated voice','kind':'clone','reference_asset_id':asset['id'],'reference_text':'updated test','reference_language':'en-US'})
    assert updated.status_code==200,updated.text
    assert updated.json()['profile_id']==voice['profile_id'] and updated.json()['name']=='Updated voice'
    assert client.get('/api/voices').json()[0]['name']=='Updated voice'
    job=client.post('/api/projects/rabbit-moon-forest/jobs',json={'kind':'speech','language_code':'en-US','preview_text':'test','profile_id':voice['profile_id']}).json()
    result=wait_job(client,'rabbit-moon-forest',job['job_id'])
    assert result['status']=='failed'
    assert client.get('/api/health').status_code==200
    assert client.delete(f"/api/voices/{voice['profile_id']}").status_code==422
    assert client.delete(f"/api/voices/{voice['profile_id']}?confirm=true").status_code==200
    assert client.get('/api/voices').json()==[]


def test_image_library_upload_and_scene_assignment(client):
    record=sample(client)
    pid=record['document']['project_id']
    image=io.BytesIO()
    Image.new('RGB',(32,24),(70,120,90)).save(image,format='PNG')
    uploaded=client.post(f'/api/projects/{pid}/image-library',files={'file':('library.png',image.getvalue(),'image/png')})
    assert uploaded.status_code==200,uploaded.text
    asset=uploaded.json()
    assert asset['kind']=='image' and asset['metadata']['library'] is True
    image_path=asset['relative_path'].replace('\\','/').removeprefix(f'projects/{pid}/')
    current=client.get(f'/api/projects/{pid}').json()
    current['document']['scenes'][0]['image_path']=image_path
    saved=client.put(f'/api/projects/{pid}',json={'revision':current['revision'],'document':current['document']})
    assert saved.status_code==200,saved.text
    assert saved.json()['document']['scenes'][0]['image_path']==image_path


def test_real_multilingual_render(client,tmp_path):
    record=sample(client);pid=record['document']['project_id']
    for index,scene in enumerate(record['document']['scenes']):
        image=io.BytesIO();Image.new('RGB',(640,360),(50+index*70,100,80)).save(image,format='PNG')
        current=client.get(f'/api/projects/{pid}').json()
        response=client.post(f"/api/projects/{pid}/images/{scene['scene_id']}",data={'revision':current['revision']},files={'file':('scene.png',image.getvalue(),'image/png')})
        assert response.status_code==200,response.text
    current=client.get(f'/api/projects/{pid}').json()
    for localized in current['document']['localized_content']:
        for scene in localized['scenes']:
            for line in scene['dialogues']:
                response=client.post(f'/api/projects/{pid}/speech-upload',data={'language_code':localized['language_code'],'dialogue_id':line['dialogue_id']},files={'file':('test-fixture.wav',wav(),'audio/wav')})
                assert response.status_code==200,response.text
    # Explicit synthetic audio fixture validates mixing only; it is not AI-generated music.
    service=app.state.studio
    music=service.storage.project_root(pid)/'music/shared/test-fixture.wav'
    music.write_bytes(wav(1.2))
    service.register(music,'music',pid,{'spec_hash':digest(current['document']['music']),'duration':1.2,'test_fixture':True})
    video_ids=[]
    for lang in ('ko-KR','en-US','es-ES'):
        response=client.post(f'/api/projects/{pid}/jobs',json={'kind':'render','language_code':lang,'include_music':True})
        assert response.status_code==202,response.text
        job=wait_job(client,pid,response.json()['job_id'])
        assert job['status']=='completed',job['error']
        path=Path(job['result']['path'])
        assert path.is_file() and path.stat().st_size>1000
        media.ffmpeg(['-i',path,'-f','null','-'])
        timeline=job['result']['timeline']
        assert len(timeline)==4 and timeline[-1]['end']>timeline[0]['start']
        video_ids.extend(job['result']['assets'])
    # Editing one language must leave other language speech reusable.
    current=client.get(f'/api/projects/{pid}').json()
    doc=current['document'];doc['localized_content'][0]['scenes'][0]['dialogues'][0]['dialogue']='변경된 대사'
    assert client.put(f'/api/projects/{pid}',json={'revision':current['revision'],'document':doc}).status_code==200
    local=doc['localized_content'][1]
    assert service.current_speech(pid,local,local['scenes'][0]['dialogues'][0])
    korean=doc['localized_content'][0]
    assert service.current_speech(pid,korean,korean['scenes'][0]['dialogues'][0]) is None
    export=tmp_path/'export';export.mkdir()
    assert client.post(f'/api/assets/{video_ids[0]}/export',json={'directory':str(export)}).status_code==200
    assert client.post(f'/api/assets/{video_ids[0]}/export',json={'directory':str(export)}).status_code==503
    assert client.get(f'/api/assets/{video_ids[0]}/file').status_code==200

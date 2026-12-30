"""Private-only YouTube delivery; a pending marker prevents uncertain repeat uploads."""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

HOME=Path.home()/'.config/nf1-oracle'
SCOPES=['https://www.googleapis.com/auth/youtube.'+s for s in ('upload','readonly')]
API='https://www.googleapis.com/youtube/v3/'


def connect():
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import AuthorizedSession, Request
    from dotenv import load_dotenv
    from story import resolve_local
    load_dotenv(resolve_local('.env'),interpolate=False)
    channel=os.getenv('YOUTUBE_CHANNEL_ID','')
    if not re.fullmatch('UC[0-9A-Za-z_-]{22}',channel):raise ValueError('Set YOUTUBE_CHANNEL_ID in .env to the destination channel ID, not the handle.')
    client=HOME/'client_secret.json';token=HOME/'token.json'
    if token.exists():
        creds=Credentials.from_authorized_user_file(str(token),SCOPES)
        if not creds.valid:creds.refresh(Request())
    else:
        if not client.exists():raise ValueError('Missing desktop OAuth client: '+str(client))
        flow=InstalledAppFlow.from_client_secrets_file(str(client),SCOPES,autogenerate_code_verifier=True)
        creds=flow.run_local_server(host='127.0.0.1',port=0,access_type='offline',prompt='consent')
    session=AuthorizedSession(creds)
    rows=lookup(session,'channels',mine='true',part='id,snippet')
    if [r['id'] for r in rows]!=[channel]:raise ValueError('Wrong YouTube channel; no upload attempted. Reauthorize with the intended channel.')
    if not creds.refresh_token:raise ValueError('Offline consent required')
    temp=token.with_suffix('.tmp');temp.write_text(creds.to_json());temp.chmod(0o600);temp.replace(token)
    print('Verified channel:', rows[0]['snippet']['title'],channel)
    return session,channel


def lookup(session,resource,**params):
    r=session.get(API+resource,params=params,timeout=30);r.raise_for_status();return r.json()['items']


ALLOWED_STATUS_KEYS=frozenset({'privacyStatus','selfDeclaredMadeForKids','containsSyntheticMedia','embeddable','publicStatsViewable','license'})


def metadata(title,description,*,contains_synthetic_media=True,made_for_kids=False):
    if not title.strip() or len(title)>100 or len(description.encode())>5000 or re.search('[<>]',title+description):raise ValueError('Invalid YouTube metadata')
    return {
        'snippet':{'title':title,'description':description,'categoryId':'27','defaultLanguage':'en','defaultAudioLanguage':'en'},
        'status':{
            'privacyStatus':'private',
            'selfDeclaredMadeForKids':bool(made_for_kids),
            'containsSyntheticMedia':bool(contains_synthetic_media),
            'embeddable':True,
            'publicStatsViewable':True,
            'license':'youtube',
        },
    }


def deliver(session,channel,video,body,receipt):
    status_in=body.get('status') or {}
    if status_in.get('privacyStatus')!='private' or status_in.get('publishAt') or not set(status_in).issubset(ALLOWED_STATUS_KEYS):
        raise ValueError('Only unscheduled private uploads allowed')
    if receipt.exists():
        record=json.loads(receipt.read_text())
        if record.get('channel')!=channel or not record.get('id'):raise ValueError('Pending or mismatched upload. Check Studio before retrying: '+str(receipt))
        vid=record['id']
    else:
        with receipt.open('x') as f:json.dump(dict(channel=channel,pending=True),f)
        size=str(video.stat().st_size)
        r=session.post('https://www.googleapis.com/upload/youtube/v3/videos',params={'part':'snippet,status','uploadType':'resumable','notifySubscribers':'false'},json=body,headers={'X-Upload-Content-Type':'video/mp4','X-Upload-Content-Length':size},timeout=45,allow_redirects=False)
        r.raise_for_status();url=r.headers['Location'];parts=urlsplit(url)
        if parts.scheme!='https' or parts.hostname not in ('www.googleapis.com','youtube.googleapis.com','upload.youtube.com'):raise ValueError('Unexpected upload destination')
        with video.open('rb') as src:r=session.put(url,headers={'Content-Type':'video/mp4','Content-Length':size},data=src,timeout=300,allow_redirects=False)
        r.raise_for_status();vid=r.json()['id']
        tmp=receipt.with_suffix('.tmp');tmp.write_text(json.dumps(dict(channel=channel,id=vid)));tmp.replace(receipt)
    for _ in range(30):
        rows=lookup(session,'videos',id=vid,part='snippet,status,processingDetails')
        if rows:
            row=rows[0];status=row['status']
            if row['id']!=vid or row['snippet']['channelId']!=channel or status['privacyStatus']!='private' or status.get('publishAt'):raise ValueError('Channel, ID, privacy or schedule mismatch. Review Studio.')
            if status['uploadStatus']=='processed':
                if 'snippet' in body and row['snippet']['description']!=body['snippet']['description']:
                    raise ValueError('Video uploaded, but description differs. Check Studio: '+vid)
                return 'https://studio.youtube.com/video/'+vid+'/edit'
            if status['uploadStatus']!='uploaded':raise ValueError('Upload status: '+status['uploadStatus'])
        time.sleep(5)
    raise ValueError('Processing not confirmed. Retry the same question to recheck without uploading twice.')


def upload_episode(episode_dir):
    folder=Path(episode_dir).resolve()
    out=folder/'out'/'short'
    video=out/'short.mp4'
    if not video.is_file():raise FileNotFoundError(f'Missing rendered video: {video}')
    ep=json.loads((folder/'episode.json').read_text())
    title=ep['cuts']['short']['question']
    desc=(out/'description.txt').read_text()
    body=metadata(title,desc)
    (out/'metadata.json').write_text(json.dumps(body,indent=2,ensure_ascii=False))
    session,channel=connect()
    return deliver(session,channel,video,body,folder/'upload.json')


if __name__=='__main__':
    import sys
    if len(sys.argv)<2:sys.exit('Usage: private_upload.py <episode_dir> [<episode_dir> ...]')
    for arg in sys.argv[1:]:
        url=upload_episode(arg)
        print(f'UPLOADED {arg} -> {url}',flush=True)

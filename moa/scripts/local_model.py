#!/usr/bin/env python3
"""Manage only Moa's loopback text model; never contacts a cloud inference API."""
import argparse,hashlib,json,os,shutil,socket,subprocess,sys,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/'models/local-text'
MODEL=FOLDER/'Qwen3-4B-Q4_K_M.gguf'
SIZE=2497280256
SHA='7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5'
REV='bc640142c66e1fdd12af0bd68f40445458f3869b'
URL=f'https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/{REV}/Qwen3-4B-Q4_K_M.gguf'
LABEL='local.moa.text-model'
TARGET=f'gui/{os.getuid()}/{LABEL}'
PLIST=FOLDER/'service.plist'
def checked(path):
    if not path.exists() or path.stat().st_size!=SIZE:return False
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()==SHA
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['download','start','status','stop']);args=p.parse_args()
    FOLDER.mkdir(parents=True,exist_ok=True)
    if args.action=='download':
        if checked(MODEL):print('Verified model already present.');return
        part=MODEL.with_suffix('.gguf.part')
        if checked(part):part.rename(MODEL);print('Verified model ready.');return
        if shutil.disk_usage(FOLDER).free<SIZE+4*1024**3:sys.exit('Need model size plus4GiB free before downloading; existing files preserved.')
        # Only public model bytes are downloaded. No prompts or project data are sent.
        with urllib.request.urlopen(URL,timeout=30) as response,part.open('wb') as dest:
            while block:=response.read(1024*1024):dest.write(block)
        if not checked(part):sys.exit('Model checksum mismatch; partial file retained, not loaded.')
        part.rename(MODEL)
        print('Pinned official model SHA256 verified.')
    elif args.action=='start':
        if not checked(MODEL):sys.exit('Verified model missing; run python3 scripts/local_model.py download first.')
        if subprocess.run(['launchctl','print',TARGET],capture_output=True).returncode==0:print('Model service already loaded.');return
        binary=shutil.which('llama-server') or '/opt/homebrew/bin/llama-server'
        if not Path(binary).is_file():sys.exit('llama-server is not installed.')
        with socket.socket() as probe:
            try:probe.bind(('127.0.0.1',43894))
            except OSError:sys.exit('Port43894 occupied; existing process preserved.')
        arguments=[binary,'--model',str(MODEL),'--alias','moa-qwen3-4b','--host','127.0.0.1','--port','43894',
                   '--ctx-size','8192','--parallel','1','--threads','4','--jinja','--chat-template-kwargs','{"enable_thinking":false}',
                   '--reasoning-budget','0','--log-disable']
        config={'Label':LABEL,'ProgramArguments':arguments,'WorkingDirectory':str(ROOT),'RunAtLoad':True,
                'KeepAlive':True,'ThrottleInterval':10,'StandardOutPath':str(FOLDER/'service.log'),'StandardErrorPath':str(FOLDER/'service.log')}
        from html import escape
        def xml(value):
            if isinstance(value,bool):return '<true/>' if value else '<false/>'
            if isinstance(value,int):return f'<integer>{value}</integer>'
            if isinstance(value,list):return '<array>'+''.join(xml(v) for v in value)+'</array>'
            if isinstance(value,dict):return '<dict>'+''.join('<key>'+escape(k)+'</key>'+xml(v) for k,v in value.items())+'</dict>'
            return '<string>'+escape(value)+'</string>'
        PLIST.write_text('<?xml version="1.0"?><plist version="1.0">'+xml(config)+'</plist>')
        subprocess.run(['launchctl','bootstrap',f'gui/{os.getuid()}',str(PLIST)],check=True)
        print('Moa local text model starting at127.0.0.1:43894; no login startup installed.')
    elif args.action=='status':
        sys.path.insert(0,str(ROOT));import local_generation
        print(json.dumps(local_generation.status(),ensure_ascii=False))
    else:
        subprocess.run(['launchctl','bootout',TARGET],check=True)
        print('Only Moa text model service stopped.')
if __name__=='__main__':main()

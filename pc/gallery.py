"""Read-only Android gallery transport. Only serve files recorded by the renderer."""
import hashlib
import hmac
import re
import secrets
import time
from functools import lru_cache

class Gallery:
    def __init__(self,home):
        self.path=home/'gallery.key'
        self.key=self.path.read_text(encoding='ascii') if self.path.exists() else ''
        self.pin=''
        self.until=0
        self.attempts=0
        self.last_contact=None

    def issue(self):
        self.pin=f'{secrets.randbelow(100000000):08d}'
        self.until=time.monotonic()+300
        self.attempts=5
        return self.pin

    def exchange(self,code):
        if not self.pin or time.monotonic()>=self.until or self.attempts<=0:return None
        self.attempts-=1
        if not hmac.compare_digest(self.pin,code):return None
        self.pin=''
        new=secrets.token_urlsafe(32)
        tmp=self.path.with_suffix('.tmp')
        tmp.write_text(new,encoding='ascii')
        tmp.replace(self.path)
        self.key=new
        self.last_contact=None
        return new

    def valid(self,key):
        return bool(self.key) and hmac.compare_digest(self.key,key)

@lru_cache(maxsize=256)
def digest(path,size,mtime,ctime):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def item(key,record,output_path):
    if not re.fullmatch('[a-z0-9]+',key) or not record.get('file') or record.get('cleanup'):return None
    path=output_path(record['file'])
    if not path.is_file():return None
    stat=path.stat()
    sha=digest(path,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
    return dict(id=key,name=path.name,sha=sha,size=stat.st_size)

def manifest(records,output_path):
    files=[]
    removed=[]
    for key,record in records.items():
        if record.get('removed') and not record.get('file'):
            removed.append(key)
        elif record.get('file'):
            entry=item(key,record,output_path)
            if entry:files.append(entry)
    return dict(files=files,removed=removed)

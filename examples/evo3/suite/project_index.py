"""Per-worktree catalog. SQLite is authoritative; FAISS is a disposable in-memory view."""
import hashlib
import os
import re
import sys
import threading
from contextlib import closing,contextmanager
from pathlib import Path

import hybrid as h
sys.path.insert(0,str(h.ROOT/'search-packages'))
import apsw
from pathspec import GitIgnoreSpec
from semantic import DIM, EXT, IGNORE, MODEL, REVISION, SENSITIVE, VECTOR, slices

IGNORE.update({'packages-cache','search-packages','site-packages','artifacts','logs','cache',
               'checkpoints','models','generated','tmp','temp','bower_components','__snapshots__'})
EXT.update({'.mjs','.cjs','.mts','.cts','.php','.ps1','.sh','.html','.scss','.zig','.scala','.lua','.dart'})
SKIP=re.compile(r'(?i)(?:\.min\.|\.generated\.|(?:^|[-_.])(?:credentials?|secret[s]?|passwords?|token[s]?|id_rsa)(?:[-_.]|$))')
LIMIT=256000
VERSION=f'{MODEL}:{REVISION}:{DIM}:v3'
def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def db_path(root):
    return h.ROOT/'cache'/'projects'/(digest(os.path.normcase(str(root)))+'.hybrid.sqlite')

def eligible(name,directory=False):
    p=Path(name)
    return (not p.anchor and bool(p.parts) and
            not any(x.startswith('.') or x.lower() in IGNORE or ':' in x for x in p.parts)
            and (directory or (p.suffix.lower() in EXT and not SKIP.search(p.name))))

# Only configured by the remote client, never by the local server.
client_roots=()

def scope_root(root):
    return next((base for base in client_roots if root.is_relative_to(base)),root)


class Files:
    def __init__(self,root):
        self.root=root
        self.rules={}

    def accepted(self,p,directory=False):
        name=p.relative_to(self.root).as_posix()
        if not eligible(name,directory):return False
        # Apply local gitignore rules in order, never following a linked parent.
        folder=scope_root(self.root)
        if folder!=self.root and not eligible(p.relative_to(folder).as_posix(),directory):return False
        include=True
        for part in p.relative_to(folder).parts:
            if folder not in self.rules:
                f=folder/'.gitignore'
                rule=None
                if f.is_file() and not f.is_symlink():
                    if f.stat().st_size>1048576:raise ValueError('File .gitignore troppo grande.')
                    rule=GitIgnoreSpec.from_lines(f.read_text('utf-8-sig',errors='replace').splitlines())
                self.rules[folder]=rule
            rule=self.rules[folder]
            if rule is not None:
                result=rule.check_file(p.relative_to(folder).as_posix()+('/' if directory else ''))
                if result.include is not None:include=not result.include
            folder=folder/part
            if folder.is_symlink() or folder.is_junction():return False
        return include and p.resolve().is_relative_to(self.root)

    def walk(self):
        for base,dirs,files in os.walk(self.root,followlinks=False):
            folder=Path(base)
            dirs[:]=sorted(x for x in dirs if self.accepted(folder/x,True))
            for x in sorted(files):
                if eligible(x):yield (folder/x).relative_to(self.root).as_posix()

    def read(self,name,previous=None):
        p=self.root/name
        try:
            if not self.accepted(p) or not p.is_file():return None
            st=p.stat()
            stamp=(st.st_mtime_ns,st.st_size)
            if st.st_size>LIMIT or st.st_nlink>1:return None
            if previous==stamp:return True
            with p.open('rb') as f:raw=f.read(LIMIT+1)
            if len(raw)!=st.st_size or b'\0' in raw:return None
            body=raw.decode('utf-8-sig')
            if SENSITIVE.search(body):return None
            return stamp,body
        except (OSError,UnicodeError):return None

STOP=set('''a al alla alle allo agli all ai che chi con come da dal dalla dei del dell della delle di e ed è
i il in io la le lo nel nella nello negli un una uno per più se si su sul sulla o e tra gli li dopo sotto
dove quale quali quanto quante quanti vengono viene sono posso vorrei progetto codice file modifica
cambia modifico cambiare modificare senza rispondi solo ogni is on how what it code file project where
the this these those want to and or from which that should can do does are an by of for in i with'''.split())
def terms(text):
    words=re.findall(r'\w+',text)
    parts=re.findall(r'[^\W_]+',re.sub(r'([a-z])([A-Z])',r'\1 \2',text))
    all_words=list(dict.fromkeys(w.lower() for w in words+parts if w.strip('_')))
    # Keep short symbols for targeted lookups, drop common words in longer questions.
    filtered=[w for w in all_words if w not in STOP and len(w)>1]
    return (filtered or all_words)[:36]

class Vectors:
    """One hot project. No deserialization of native FAISS files from disk."""
    def __init__(self):
        self.root=None
        self.index=None
        self.lock=threading.RLock()

    def discard(self,root):
        with self.lock:
            if root==self.root:self.index=self.root=None

    def change(self,root,removed=(),added=()):
        with self.lock:
            if self.root!=root:return
            import numpy as np
            import faiss
            faiss.omp_set_num_threads(1)
            try:
                if removed:self.index.remove_ids(np.asarray(removed,dtype='int64'))
                if added:
                    ids,blobs=zip(*added)
                    data=np.frombuffer(b''.join(blobs),dtype='<f4').reshape(len(ids),DIM).copy()
                    self.index.add_with_ids(data,np.asarray(ids,dtype='int64'))
            except Exception:
                self.discard(root)
                raise

    def find(self,root,db,query,k):
        with self.lock:
            import faiss
            import numpy as np
            faiss.omp_set_num_threads(1)
            if self.root!=root:
                self.index=faiss.IndexIDMap2(faiss.IndexFlatIP(DIM))
                self.root=root
                self.change(root,added=list(db.execute('SELECT id,vec FROM chunks WHERE vec IS NOT NULL')))
            if not self.index.ntotal:return []
            _,idx=self.index.search(np.asarray([query],dtype='float32'),min(k,self.index.ntotal))
            return [int(i) for i in idx[0] if i>=0]

def connect(root,create=False,timeout_ms=3000):
    path=db_path(root)
    if not create and not path.is_file():raise ValueError('Indice in preparazione.')
    if create:path.parent.mkdir(parents=True,exist_ok=True)
    db=apsw.Connection(str(path))
    db.set_busy_timeout(timeout_ms)
    if create:
        db.execute("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,stamp INTEGER,size INTEGER,hash TEXT);
            CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY AUTOINCREMENT,path TEXT,start INTEGER,
                stop INTEGER,key TEXT,vec BLOB);
            CREATE INDEX IF NOT EXISTS by_path ON chunks(path);
            CREATE INDEX IF NOT EXISTS pending ON chunks(id) WHERE vec IS NULL;
            CREATE TABLE IF NOT EXISTS encoder(version TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS lex USING fts5(path,body,content='',contentless_delete=1);
        """).fetchall()
        if db.execute('SELECT version FROM encoder').fetchone()!=(VERSION,):
            with db:
                db.execute('UPDATE chunks SET vec=NULL')
                db.execute('DELETE FROM encoder')
                db.execute('INSERT INTO encoder VALUES(?)',(VERSION,))
    return db

def counts(db):
    n=db.execute('SELECT count(*) FROM chunks').fetchone()[0]
    ready=n-db.execute('SELECT count(*) FROM chunks WHERE vec IS NULL').fetchone()[0]
    return dict(files=db.execute('SELECT count(*) FROM files').fetchone()[0],chunks=n,vectors=ready)

@contextmanager
def changes(db,root,hot):
    # A query must never hydrate a fresh FAISS view between commit and delta replay.
    with hot.lock:
        removed,added=[],[]
        with db:
            yield removed,added
        hot.change(root,removed,added)

def remove(db,path):
    ids=[x[0] for x in db.execute('SELECT id FROM chunks WHERE path=?',(path,))]
    db.executemany('DELETE FROM lex WHERE rowid=?',[(i,) for i in ids])
    db.execute('DELETE FROM chunks WHERE path=?',(path,))
    db.execute('DELETE FROM files WHERE path=?',(path,))
    return ids

def update(root,names,cfg,hot,check):
    fs=Files(root)
    limited=False
    changed=0
    full=names is None
    with closing(connect(root,True)) as db:
        known={p:(t,s,d) for p,t,s,d in db.execute('SELECT * FROM files')}
        total=counts(db)['chunks']
        gone=set()
        if full:
            names=set()
            for i,name in enumerate(fs.walk()):
                if i%64==0:check()
                names.add(name)
            gone=set(known)-names
            names.update(gone)
        else:
            # Account for case-only renames on NTFS even if both paths still resolve.
            spelling={os.path.normcase(n):n for n in known}
            for name in list(names):
                old=spelling.get(os.path.normcase(name))
                if old and name!=old and (root/name).is_file():
                    gone.add(old)
                    names.add(old)
        # Process removals first so renames can reuse capacity.
        for num,name in enumerate(sorted(names,key=lambda n:(n not in gone,n not in known,n))):
            if num%16==0:check()
            old=known.get(name)
            if not old and (len(known)>=cfg['max_files'] or total>=cfg['max_chunks']):
                limited=True
                continue
            result=None if name in gone else fs.read(name,old[:2] if old and full else None)
            if result is True or (not result and not old):continue
            entries=[]
            if result:
                stamp,body=result
                fingerprint=digest(body)
                if old and fingerprint==old[2]:
                    db.execute('UPDATE files SET stamp=?,size=? WHERE path=?',(*stamp,name))
                    continue
                entries=list(slices(body))
            before=list(db.execute('SELECT key,vec FROM chunks WHERE path=?',(name,)))
            reuse=dict(before)
            room=cfg['max_chunks']-total+len(before)
            if len(entries)>room:
                limited=True
                entries=[]  # never mark partially indexed files as up to date
            with changes(db,root,hot) as (removed,added):
                if old:removed.extend(remove(db,name))
                known.pop(name,None)
                if entries:
                    known[name]=(*stamp,fingerprint)
                    db.execute('INSERT INTO files VALUES(?,?,?,?)',(name,*stamp,fingerprint))
                    for start,end,text in entries:
                        key=digest(text)
                        vec=reuse.get(key)
                        db.execute('INSERT INTO chunks(path,start,stop,key,vec) VALUES(?,?,?,?,?)',
                                   (name,start,end,key,vec))
                        i=db.last_insert_rowid()
                        db.execute('INSERT INTO lex(rowid,path,body) VALUES(?,?,?)',(i,name,text))
                        if vec is not None:added.append((i,vec))
            total+=len(entries)-len(removed)
            changed+=1
        return dict(**counts(db),limited=limited,changed=changed)

def snippet(fs,row):
    name,start,end,key=row
    result=fs.read(name)
    if not result:return
    body=result[1]
    text=body[start:end]
    if digest(text)==key:return dict(path=name,line=body.count('\n',0,start)+1,text=text)

def fill(root,hot,encode,check,dirty):
    fs=Files(root)
    with closing(connect(root)) as db:
        rows=db.execute('SELECT id,path,start,stop,key FROM chunks WHERE vec IS NULL ORDER BY id LIMIT 4').fetchall()
        pending=[]
        for i,*row in rows:
            part=snippet(fs,row)
            if part:pending.append((i,"title: "+part['path']+" | text: "+part['text']))
            else:dirty(row[0])
        if pending:
            check()
            vectors=encode([text for _,text in pending])
            check()
            pairs=[(i,VECTOR.pack(*v)) for (i,_),v in zip(pending,vectors)]
            with changes(db,root,hot) as (_,added):
                db.executemany('UPDATE chunks SET vec=? WHERE id=?',[(v,i) for i,v in pairs])
                added.extend(pairs)
        return counts(db)

def exact_matches(db,vector,cap):
    # The same normalized NPU vectors as FAISS, streamed from the workspace DB.
    import heapq
    rows=db.execute('SELECT id,vec FROM chunks WHERE vec IS NOT NULL')
    ranked=((sum(x*y for x,y in zip(vector,VECTOR.unpack(blob))),i) for i,blob in rows)
    return [i for _,i in heapq.nlargest(cap,ranked)]

def search(root,query,k,hot,vector,trace=None):
    fs=Files(root)
    scores={}
    cap=max(32,k*6)
    with closing(connect(root,timeout_ms=0 if trace is not None and not trace.get("manual") else 3000)) as db:
        words=terms(query)
        lexical=[]
        semantic=[]
        if words:
            match=' OR '.join('"'+w+'"' for w in words)
            lexical=[r[0] for r in db.execute(
                'SELECT rowid FROM lex WHERE lex MATCH ? ORDER BY bm25(lex,4.0,1.0) LIMIT ?',(match,cap))]
        if vector is not None:
            try:
                semantic=hot.find(root,db,vector,cap)
                if trace is not None:trace['faiss']=len(semantic)
            except Exception as exc:
                hot.discard(root)
                print('FAISS:',exc,flush=True)
            if trace is not None and trace.get('remote_index') and not semantic:
                status=counts(db)
                if status['vectors']:
                    hot.discard(root)
                    semantic=exact_matches(db,vector,cap)
                    trace['exact']=len(semantic)
                elif not status['chunks']:
                    trace['empty_index']=True
                else:
                    trace['reason']='vectors_pending'
        candidates={}
        overlap=0
        for i in dict.fromkeys(lexical+semantic):
            row=db.execute('SELECT path,start,stop,key FROM chunks WHERE id=?',(i,)).fetchone()
            if not row:continue
            hit=snippet(fs,row)
            if not hit:continue
            candidates[i]=hit
            if semantic and i in lexical and overlap<3:
                tokens=set(re.findall(r'[^\W_]+',(hit['path']+' '+hit['text']).lower()))
                overlap=max(overlap,sum(w in tokens for w in words))
        # Isolated incidental words should not suppress semantic matches in
        # paraphrases. Retain the full lexical vote for short identifier lookups.
        weak=bool(semantic) and len(words)>3 and overlap<3
        base=12 if weak else 60
        for ranking,weight in ((lexical,.15 if weak else 1.),(semantic,1.)):
            for rank,i in enumerate(ranking):scores[i]=scores.get(i,0)+weight/(base+rank)
        hits=[]
        source_first=not re.search(r'(?i)\b(?:test\w*|specs?|readme|docs?|design|document\w*|piano|plan|guida|manual\w*)\b',query)
        for i,hit in candidates.items():
            score=scores[i]
            if query.casefold() in (hit['path']+'\n'+hit['text']).casefold():score+=.1
            path=hit['path'].lower()
            if source_first and (path.endswith('.md') or re.search(r'(^|/)(?:test[s]?|spec[s]?|docs?)/|\.(?:spec|test)\.',path)):
                score*=.76
            hits.append(dict(**hit,score=round(score,6)))
        return sorted(hits,key=lambda hit:-hit['score'])[:k]

# Only copy short, literal numeric declarations from the same revalidated source.
# The displayed line number must stay attached to the original excerpt.
LITERAL=re.compile(r'^[ \t]*(?:(?:export|static|public|private|final|const|let|var|constexpr|int|float|double)\s+)*([A-Z][A-Z0-9_]{2,})\s*=\s*[-+]?\d+(?:\.\d+)?\s*;?\s*(?://.*|#.*)?$')

def context(root,hits):
    fs=Files(root)
    result=[]
    available=3800
    for hit in hits:
        if len(result)==3 or available<250:break
        name=hit['path']
        if sum(item['path']==name for item in result)>=2:continue
        if any(item['path']==name and item['line']==hit['line'] for item in result):continue
        current=fs.read(name)
        if not current:continue
        source=current[1]
        if hit['text'] not in source:continue
        limit=min(available,1200 if result else 1250)
        text=hit['text'][:limit]
        symbols=set(re.findall(r'\b[A-Z][A-Z0-9_]{2,}\b',hit['text']))
        declarations=[]
        if symbols:
            for n,line in enumerate(source.splitlines(),1):
                if len(line)>150 or line.strip() in text:continue
                match=LITERAL.match(line)
                if match and match[1] in symbols:
                    declarations.append(f'{n}: {line.strip()}')
                    if len(declarations)==3:break
        item=dict(path=name,line=hit['line'],text=text)
        if declarations:
            item['definitions']='\n'.join(declarations)[:240]
            available-=len(item['definitions'])
        available-=len(text)+len(name)
        result.append(item)
    return result


def tool_context(root,hits,query):
    """Return small literal ranges around a matching identifier, with verified line coordinates."""
    fs=Files(root)
    terms_=sorted(set(re.findall(r'[A-Za-z_][A-Za-z_0-9]{2,}',query)),key=lambda a:(-len(a),a))[:20]
    terms_=[word.lower() for word in terms_ if word.lower() not in STOP]
    results=[]
    budget=4800
    for hit in hits:
        if len(results)>=5 or budget<250:break
        path,start=hit['path'],hit['line']
        if sum(item['path']==path for item in results)>=2:continue
        current=fs.read(path)
        if not current:continue
        body=current[1]
        if hit['text'] not in body:continue
        source=body.splitlines()
        start=max(0,start-1)
        if start>=len(source):continue
        stop=min(len(source),start+hit['text'].count('\n')+1)
        def score(i):
            line=source[i].lower()
            return sum(min(len(word),18) for word in terms_ if word in line)
        center=max(range(start,stop),key=score)
        lo=max(0,center-5)
        hi=min(len(source),center+13)
        while lo<center and sum(len(s)+1 for s in source[lo:center])>320:lo+=1
        limit=min(1150,budget)
        text='\n'.join(source[lo:hi])[:limit]
        if not text.strip():continue
        end=lo+text.count('\n')+1
        if any(r['path']==path and r['line']<=center+1<=r['endLine'] for r in results):continue
        offset=max(1,lo+1-8)
        results.append(dict(path=path,line=lo+1,endLine=end,offset=offset,
                            limit=min(len(source)-offset+1,48),text=text))
        budget-=len(text)+len(path)
    return results

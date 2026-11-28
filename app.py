from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, unquote
from datetime import datetime
import json, re, mimetypes, os
import hashlib, base64, shutil, subprocess
import socket, ipaddress, threading, time

# Todas las rutas se calculan desde la carpeta del proyecto, no desde el
# directorio desde el que se haya lanzado `python app.py`.
ROOT = Path(__file__).resolve().parent
VIDEOS = ROOT / 'Videos'
DB = ROOT / 'video-library.json'
INDEX = ROOT / 'video-index.json'
# Extensiones que la aplicación considera vídeos y puede servir al navegador.
EXTS = {'.mp4', '.avi', '.mov', '.mxf', '.m4v', '.webm', '.mpg', '.mpeg', '.wmv'}
_recent_video_logs = {}
_video_log_lock = threading.Lock()

def log_event(action, details='', client_ip=None):
    """Escribe en la consola una acción importante del servidor."""
    timestamp=datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')
    source=f' | {client_ip}' if client_ip else ''
    suffix=f' | {details}' if details else ''
    print(f'[{timestamp}]{source} | {action}{suffix}', flush=True)

def video_request_log_action(client_ip, video, interval=5):
    """Evita llenar el registro con cada petición de fragmentos del reproductor."""
    now=time.monotonic(); key=(client_ip,video)
    with _video_log_lock:
        previous=_recent_video_logs.get(key)
        _recent_video_logs[key]=now
        if len(_recent_video_logs)>500:
            cutoff=now-interval
            for old_key,stamp in list(_recent_video_logs.items()):
                if stamp<cutoff: _recent_video_logs.pop(old_key,None)
        if previous is None: return 'VIDEO'
        if now-previous>=interval: return 'REPRODUCCIÓN'
        return None

def read_library_metadata():
    """Lee etiquetas y preferencias guardadas por la aplicación."""
    try: return json.loads(DB.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError): return {}

def write_library_metadata(db):
    """Reemplaza el JSON mediante un temporal para reducir el riesgo de truncarlo."""
    tmp = DB.with_suffix('.tmp')
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(DB)

def media_tool(name):
    """Busca ffmpeg/ffprobe en PATH o en la instalación habitual de WinGet."""
    found=shutil.which(name)
    if found: return found
    package_root=Path(os.environ.get('LOCALAPPDATA',''))/'Microsoft'/'WinGet'/'Packages'
    candidates=sorted(package_root.glob(f'Gyan.FFmpeg*/*/bin/{name}.exe')) if package_root.is_dir() else []
    return str(candidates[-1]) if candidates else None

def read_index():
    """Lee el índice técnico de vídeos; contiene datos extraídos previamente."""
    try: return json.loads(INDEX.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError): return {}

def local_network_ip():
    """Encuentra una dirección privada para que otros dispositivos vean el álbum."""
    probe=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try:
        probe.connect(('192.0.2.1',80))
        address=probe.getsockname()[0]
        if address and not address.startswith('127.'): return address
    except OSError: pass
    finally: probe.close()
    for item in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET):
        address=item[4][0]
        try:
            ip=ipaddress.ip_address(address)
            if ip.is_private and not ip.is_loopback and not ip.is_link_local: return address
        except ValueError: pass
    return None

def metadata_date(value):
    """Normaliza distintos formatos de fecha de metadatos a AAAA-MM-DD."""
    if not value: return None
    value=str(value).strip().replace('Z','+00:00')
    try: return datetime.fromisoformat(value).date().isoformat()
    except ValueError: pass
    match=re.search(r'(?<!\d)(20\d{2})[-/](\d{1,2})[-/](\d{1,2})',value)
    if match:
        try: return datetime(int(match[1]),int(match[2]),int(match[3])).date().isoformat()
        except ValueError: pass
    match=re.search(r'(?<!\d)(20\d{2})(?!\d)',value)
    return f'{match[1]}-01-01' if match else None

def content_labels(text):
    """Propone etiquetas de contenido por palabras presentes en nombre/carpeta."""
    text=text.casefold()
    rules=[(['cumple','birthday','años'],'Cumpleaños'),(['boda','casamiento','matrimonio'],'Boda'),(['baile','bailando','coreograf'],'Baile'),(['teatro','obra','actuando'],'Teatro'),(['navidad','villancico'],'Navidad'),(['viaje','vacaciones','huaraz','cuzco','bulgaria'],'Viaje'),(['puenting','salto','escalando','cueva','bosque','monkey park'],'Aventura'),(['iglesia','culto','oracion','oración','misionera'],'Iglesia'),(['despedida'],'Despedida'),(['serenata','cancion','canción','música'],'Música')]
    return [label for words,label in rules if any(word in text for word in words)]

def person_labels(text):
    """Reconoce nombres conocidos en nombre/carpeta; usa Familia como respaldo."""
    normalized=text.casefold()
    known=['Daniel','Efraín','Efrain','Rafael','Rosita','Rosa','Samuel','Gabriel','Gianela','Tim','Ana','Claire','Leoni']
    found=[]
    for name in known:
        if re.search(r'(?<!\w)'+re.escape(name.casefold())+r'(?!\w)',normalized):
            canonical='Rosita' if name.casefold()=='rosa' else name
            if canonical.casefold() not in [x.casefold() for x in found]: found.append(canonical)
    return found or ['Familia']

def is_named_location(value):
    if not value: return False
    value=str(value).replace('\x00','').strip()
    if not re.search(r'[A-Za-zÀ-ÿ]',value): return False
    # GPS coordinates are not a city/country name; keep them out of the place facet.
    if re.fullmatch(r'[A-Za-z]{0,5}[+-]\d{2,3}(?:\.\d+)?[+-]\d{2,3}(?:\.\d+)?(?:[+-]\d+(?:\.\d+)?)?/?',value): return False
    return True

def location_labels(metadata_value, text):
    # Never show raw coordinates. Keep named place metadata when present;
    # otherwise infer only recognizable physical places from names/folders.
    if is_named_location(metadata_value): return [str(metadata_value).replace('\x00','').strip()]
    normalized=re.sub(r'[^a-záéíóúüñ]+',' ',text.casefold())
    known=[
        (r'\b(peru|perú|huaraz|atipayan|atipay[aá]n|cuzco|cusco)\b','Perú'),
        (r'\b(espa[nñ]a|spain|madrid|barcelona|valencia|sevilla)\b','España'),
        (r'\b(francia|france|paris|par[ií]s)\b','Francia'),
        (r'\b(bulgaria|sofia)\b','Bulgaria'),
    ]
    return [label for pattern,label in known if re.search(pattern,normalized)]

def build_video_catalog():
    """Combina archivos, índice técnico, reglas automáticas y datos manuales."""
    rows=[]; index=read_index(); library=read_library_metadata()
    # El sistema de archivos sigue siendo el origen de verdad de los vídeos;
    # los JSON solo aportan metadatos y anotaciones.
    for p in VIDEOS.rglob('*'):
        if not p.is_file() or p.suffix.lower() not in EXTS: continue
        try:
            stat=p.stat(); rel=p.relative_to(VIDEOS).as_posix()
            match=re.search(r'(?<!\d)(20\d{2})[-_. ](\d{1,2})[-_. ](\d{1,2})(?!\d)', p.stem)
            info=index.get(rel,{})
            # Si tamaño o fecha cambiaron, los metadatos del índice pueden estar obsoletos.
            metadata=info if info.get('size')==stat.st_size and info.get('mtime_ns')==stat.st_mtime_ns else {}
            date=metadata_date(metadata.get('date')); date_source='metadatos' if date else 'archivo'
            if date: pass
            elif match:
                try: date=datetime(int(match[1]),int(match[2]),int(match[3])).date().isoformat(); date_source='nombre'
                except ValueError: date=datetime.fromtimestamp(stat.st_mtime).date().isoformat()
            else:
                folder_year=next((part for part in p.relative_to(VIDEOS).parts[:-1] if re.fullmatch(r'20\d{2}',part)),None)
                date=datetime.fromtimestamp(stat.st_mtime).date().isoformat()
                if folder_year: date=f'{folder_year}-01-01'; date_source='carpeta'
            folder=p.parent.relative_to(VIDEOS).as_posix() if p.parent!=VIDEOS else ''
            tags=[date[:4]] if date_source!='archivo' else []
            text=p.stem+' '+folder
            content=content_labels(text)
            people=person_labels(text)
            places=location_labels(metadata.get('location'),text)
            # Las etiquetas inferidas se pueden ocultar por vídeo desde la interfaz.
            removed=library.get(rel,{}).get('removedLabels',{})
            def keep_labels(values, category):
                hidden={str(x).casefold() for x in removed.get(category,[])} if isinstance(removed,dict) else set()
                return [value for value in values if value.casefold() not in hidden]
            content=keep_labels(content,'tags'); people=keep_labels(people,'people'); places=keep_labels(places,'places')
            tags.extend(places); tags.extend(content[:1]); tags.extend(people); tags.extend(content[1:])
            dims=(metadata.get('width'),metadata.get('height'))
            orientation='vertical' if dims[0] and dims[1] and int(dims[0])<int(dims[1]) else 'horizontal' if dims[0] and dims[1] else 'unknown'
            # Este objeto es el formato común que consume el JavaScript del navegador.
            rows.append({'id':rel,'name':p.stem,'file':p.name,'date':date,'dateSource':date_source,'year':date[:4], 'size':stat.st_size,'ext':p.suffix[1:].upper(),'folder':folder,'orientation':orientation,'places':places,'people':people,'contentTags':content,'autoTags':list(dict.fromkeys(tags))})
        except OSError: pass
    rows.sort(key=lambda x:(x['date'],x['name'].casefold()), reverse=True)
    return rows

class Handler(SimpleHTTPRequestHandler):
    """Servidor HTTP: entrega la página, la API local y los archivos de vídeo."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)
    def end_headers(self):
        raw_path = getattr(self, "path", "") or ""
        request_path = urlparse(raw_path).path if raw_path else ""
        if request_path in ("/", "/index.html"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, format, *args):
        raw_path = getattr(self, "path", "") or ""
        path = urlparse(raw_path).path if raw_path else "-"
        command = getattr(self, "command", "-")
        super().log_message(format, *args)
        parsed = urlparse(raw_path)
        if path.startswith("/media/"):
            video = unquote(path[len("/media/"):])
            action = video_request_log_action(self.client_address[0], video)
            if not action:
                return
        elif path == "/api/metadata":
            from urllib.parse import parse_qs
            action = "METADATOS"
            video = parse_qs(parsed.query).get("id", [""])[0]
        elif path in ("/", "/index.html"):
            action = "INDEX"
            video = ""
        elif path in ("/api/library", "/api/network"):
            return
        elif path in ("/api/meta", "/api/delete") or path.startswith("/ConvertedVideos/.thumbnails/") or path.lower().startswith(("/favicon", "/apple-touch-icon")):
            return
        else:
            action = f"{command} {path}"
            video = ""
        log_event(action, video, self.client_address[0])
    def send_json(self, obj, status=200):
        data=json.dumps(obj,ensure_ascii=False).encode(); self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        # Las rutas /api devuelven datos; /media sirve el original con soporte
        # para rangos, que permite buscar dentro del vídeo sin descargarlo entero.
        path=urlparse(self.path).path
        if path=='/api/library':
            self.send_json({'videos':build_video_catalog(),'meta':read_library_metadata()}); return
        if path=='/api/network':
            address=local_network_ip()
            self.send_json({'url':f'http://{address}:8765' if address else None}); return
        if path=='/api/metadata':
            from urllib.parse import parse_qs
            rel=parse_qs(urlparse(self.path).query).get('id',[''])[0]
            try:
                target=(VIDEOS/rel).resolve(); target.relative_to(VIDEOS.resolve())
                if not target.is_file() or target.suffix.lower() not in EXTS: raise ValueError()
            except Exception: self.send_json({'error':'Vídeo no válido'},400); return
            probe=media_tool('ffprobe')
            if not probe: self.send_json({'available':False}); return
            try:
                result=subprocess.run([probe,'-v','error','-show_format','-show_streams','-of','json',str(target)],capture_output=True,text=True,timeout=25,check=True,encoding='utf-8',errors='replace')
                data=json.loads(result.stdout); fmt=data.get('format',{}); streams=data.get('streams',[])
                video=next((s for s in streams if s.get('codec_type')=='video'),{})
                tags={**(fmt.get('tags') or {}),**(video.get('tags') or {})}
                def find_tag(*names):
                    return next((str(v) for k,v in tags.items() if k.casefold() in {n.casefold() for n in names} and v),None)
                self.send_json({'available':True,'duration':float(fmt['duration']) if fmt.get('duration') else None,'width':video.get('width'),'height':video.get('height'),'codec':video.get('codec_name'),'recorded':find_tag('creation_time','com.apple.quicktime.creationdate','date','date_recorded'),'title':find_tag('title'),'comment':find_tag('comment','description')})
            except Exception as exc:
                detail=getattr(exc,'stderr',None) or str(exc) or type(exc).__name__
                if isinstance(detail,bytes): detail=detail.decode(errors='replace')
                log_event('ERROR METADATOS',f'{rel} | {type(exc).__name__}: {" ".join(str(detail).split())[:400]}',self.client_address[0])
                self.send_json({'available':True,'error':'No se pudieron leer los metadatos de este archivo'})
            return
        if path=='/api/thumbnail':
            from urllib.parse import parse_qs
            rel=parse_qs(urlparse(self.path).query).get('id',[''])[0]
            target=ROOT/'ConvertedVideos'/'.thumbnails'/(hashlib.sha256(rel.encode()).hexdigest()+'.jpg')
            if not target.is_file():
                source=(VIDEOS/rel).resolve()
                try: source.relative_to(VIDEOS.resolve())
                except ValueError: self.send_error(403); return
                ffmpeg=media_tool('ffmpeg')
                if source.is_file() and ffmpeg:
                    try:
                        target.parent.mkdir(parents=True,exist_ok=True)
                        subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-ss','2','-i',str(source),'-frames:v','1','-vf','scale=480:270:force_original_aspect_ratio=decrease','-q:v','5','-y',str(target)],capture_output=True,timeout=30,check=True)
                    except Exception:
                        try: target.unlink()
                        except OSError: pass
            if not target.is_file(): self.send_error(404); return
            self.path='/'+str(target.relative_to(ROOT)).replace(os.sep,'/'); return super().do_GET()
        if path.startswith('/media/'):
            rel=unquote(path[len('/media/'):]); target=(VIDEOS/rel).resolve()
            try: target.relative_to(VIDEOS.resolve())
            except ValueError: self.send_error(403); return
            if not target.is_file(): self.send_error(404); return
            size=target.stat().st_size; start=0; end=size-1
            match=re.match(r'bytes=(\d*)-(\d*)',self.headers.get('Range',''))
            if match:
                if match.group(1): start=int(match.group(1))
                if match.group(2): end=min(end,int(match.group(2)))
                if start>=size or start>end: self.send_error(416); return
                self.send_response(206); self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            else: self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(target.name)[0] or 'application/octet-stream'); self.send_header('Accept-Ranges','bytes'); self.send_header('Content-Length',str(end-start+1)); self.end_headers()
            try:
                with target.open('rb') as f:
                    f.seek(start); remaining=end-start+1
                    while remaining:
                        chunk=f.read(min(65536,remaining))
                        if not chunk: break
                        self.wfile.write(chunk); remaining-=len(chunk)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                # Browsers routinely cancel a range request when the user
                # seeks, closes the player, or starts another video.
                pass
            return
        self.path='/index.html' if path=='/' else self.path
        return super().do_GET()
    def do_POST(self):
        # Las escrituras recibidas desde la interfaz se validan y persisten aquí.
        path=urlparse(self.path).path
        try: body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
        except Exception: self.send_json({'error':'Petición no válida'},400); return
        if path=='/api/meta':
            # Se guarda solo la ficha editada, pero el JSON completo se reescribe.
            rel=body.get('id',''); db=read_library_metadata()
            if not isinstance(rel,str) or not rel: self.send_json({'error':'Vídeo no válido'},400); return
            entry=db.setdefault(rel,{}); previous=dict(entry)
            entry.update({k:body[k] for k in ('favorite','tags','people','places','note','removedLabels') if k in body})
            changed=[k for k in ('people','places','tags','removedLabels') if entry.get(k,[])!=previous.get(k,[])]
            if changed:
                detail=', '.join(f'{key}={entry.get(key,[])}' for key in changed if key!='removedLabels')
                log_event('ETIQUETAS',f'{rel}'+(f' | {detail}' if detail else ''),self.client_address[0])
            elif entry.get('favorite')!=previous.get('favorite'):
                log_event('FAVORITO',f'{rel}: {bool(entry.get("favorite"))}',self.client_address[0])
            write_library_metadata(db); self.send_json(entry); return
        if path=='/api/settings':
            settings=body.get('settings')
            if not isinstance(settings,dict): self.send_json({'error':'Ajustes no válidos'},400); return
            db=read_library_metadata(); db['__settings__']=settings; write_library_metadata(db); self.send_json({'ok':True}); return
        if path=='/api/thumbnail':
            rel=body.get('id',''); encoded=body.get('data','')
            try:
                target=(VIDEOS/rel).resolve(); target.relative_to(VIDEOS.resolve())
                if not target.is_file() or not isinstance(encoded,str) or not encoded.startswith('data:image/jpeg;base64,'): raise ValueError()
                raw=base64.b64decode(encoded.split(',',1)[1],validate=True)
                if len(raw)>1_000_000: raise ValueError()
                out=ROOT/'ConvertedVideos'/'.thumbnails'; out.mkdir(parents=True,exist_ok=True)
                (out/(hashlib.sha256(rel.encode()).hexdigest()+'.jpg')).write_bytes(raw)
                self.send_json({'ok':True})
            except Exception: self.send_json({'error':'Miniatura no válida'},400)
            return
        if path=='/api/delete':
            rel=body.get('id',''); target=(VIDEOS/rel).resolve()
            try: target.relative_to(VIDEOS.resolve())
            except (ValueError,TypeError): self.send_json({'error':'Vídeo no válido'},400); return
            if not target.is_file() or target.suffix.lower() not in EXTS: self.send_json({'error':'No se encontró el vídeo'},404); return
            target.unlink(); db=read_library_metadata(); db.pop(rel,None); write_library_metadata(db)
            log_event('ELIMINADO',rel,self.client_address[0])
            self.send_json({'ok':True}); return
        self.send_error(404)

if __name__=='__main__':
    address=local_network_ip()
    log_event('SERVIDOR INICIADO')
    if address: log_event('ACCESO',f'http://{address}:8765')
    else: log_event('RED', 'No se detectó una dirección local para el acceso móvil')
    with ThreadingHTTPServer(('0.0.0.0',8765), Handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log_event('SERVIDOR DETENIDO')


from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from playwright.async_api import async_playwright
import uvicorn
from readability import Document
from bs4 import BeautifulSoup
import re
from urllib.parse import urljoin, urlparse
import httpx
from contextlib import asynccontextmanager
import yt_dlp
import json

app = FastAPI(title="Google News Decryptor and Scraper")

class URLRequest(BaseModel):
    url: str

@asynccontextmanager
async def get_playwright_browser():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-dev-shm-usage',
                '--disable-blink-features=AutomationControlled',
                '--disable-http2'
            ]
        )
        
        context = await browser.new_context(
            viewport={
                'width': 1920,
                'height': 1080
            },
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
            locale='es-ES'
        ) 
        
        yield context
        await browser.close()

def extract_article_data(html_content, final_url):
    soup_full = BeautifulSoup(html_content, 'html.parser')
    
    meta_image = soup_full.find("meta", property="og:image") or soup_full.find("meta", attrs={"name": "twitter:image"})
    image_url = meta_image["content"] if meta_image and meta_image.has_attr("content") else ""
    
    meta_author = soup_full.find("meta", property="article:author") or soup_full.find("meta", attrs={"name": "author"})
    author = meta_author["content"] if meta_author and meta_author.has_attr("content") else "Medio Informativo"
    
    title = soup_full.title.string if soup_full.title else ""
    
    try: 
        doc = Document(html_content)
        article_html = doc.summary()
        soup = BeautifulSoup(article_html, 'html.parser')
        
        video_url = None
        for iframe in soup_full.find_all("iframe"):
            src = iframe.get("src")
            if 'youtube' in src or 'youtu.be' in src:
                video_url = src
        
        text_content = soup.get_text(separator = "\n")
        
        if len(text_content.strip()) < 200:
            wp_content = soup_full.find(class_='entry-content') or soup_full.find('article')
            if wp_content:
                text_content = wp_content.get_text(separator = "\n")
                
        clean_text = re.sub(r'\n\s*\n', '\n\n', text_content).strip()
            
    except Exception:
        clean_text = soup_full.get_text(separator="\n")
        clean_text = re.sub(r'\n\s*\n', '\n\n', clean_text).strip()
        
    return {
        "clean_url": str(final_url),
        "title": title.strip(),
        "content": clean_text,
        "image_url": image_url,
        "author": author,
        "video_url" : video_url
    }

async def is_valid_feed(url, debug_log):
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8'
    }
    try:
        async with httpx.AsyncClient(follow_redirects=True, headers=headers) as client:
            debug_log.append(f"Intentando: {url}")
            response = await client.get(url, timeout=8.0)
            
            debug_log.append(f"-> Código HTTP: {response.status_code}")
            
            if response.status_code == 200:
                content_type = response.headers.get('content-type', '').lower()
                text_start = response.text.strip().lower()[:150] # Cogemos un poco del texto
                
                debug_log.append(f"-> Content-Type: {content_type}")
                debug_log.append(f"-> Inicio del texto: {text_start[:40]}...") # Solo los primeros 40 chars para no saturar el log
                
                if 'xml' in content_type or text_start.startswith('<?xml') or text_start.startswith('<rss') or text_start.startswith('<feed'):
                    debug_log.append("-> ¡VALIDACIÓN EXITOSA!")
                    return True
                else:
                    debug_log.append("-> FALLO: El contenido no parece XML/RSS.")
            else:
                debug_log.append(f"-> FALLO: El servidor no devolvió 200 OK.")
                
    except Exception as e:
        debug_log.append(f"-> EXCEPCIÓN de red: {str(e)}")
        return False
        
    return False

def get_youtube_id(url):
    pattern = r'(?:youtube\.com\/(?:[^\/]+\/.+\/|(?:v|e(?:mbed)?)\/|.*[?&]v=)|youtu\.be\/)([a-zA-Z0-9_-]{11})'
    match = re.search(pattern, url)
    print(f"{match.group(1)}", flush=True)
    return match.group(1) if match else None

@app.post("/extract-youtube-transcript")
def extract_youtube_transcript(request: URLRequest):
    src = request.url
    
    if not src or ('youtube' not in src and 'youtu.be' not in src):
        return None
    
    video_id = get_youtube_id(src)
    if not video_id:
        return {"text": f"\n[VÍDEO INSERTADO: {src}]\n"}
    
    ydl_opts = {
        'quiet': True,                 # Sin logs basura en la consola
        'skip_download': True,         # CRÍTICO: No descargar el MP4, solo metadatos
        'writesubtitles': True,        # Pedir subtítulos manuales
        'writeautomaticsub': True,     # Pedir subtítulos automáticos
        'subtitleslangs': ['es', 'en', 'es.*', 'en.*'], # Idiomas preferidos
        'dump_single_json': True,      # CRÍTICO: Devolver todo como un JSON en memoria (nada de archivos txt o vtt)
        'cookies': 'www.youtube.com_cookies.txt'
    }
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info_dict = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            
            subtitles = info_dict.get('subtitles', {})
            auto_subtitles = info_dict.get('automatic_captions', {})
            
            chosen_track = None
            chosen_lang = None
            
            for lang in ['es', 'es-ES', 'en', 'en-US', 'en-GB']:
                if lang in subtitles:
                    chosen_track = subtitles[lang]
                    chosen_lang = lang
                    break
            
            if not chosen_track:
                for lang in ['es', 'es-ES', 'en', 'en-US', 'en-GB']:
                    if lang in auto_subtitles:
                        chosen_track = auto_subtitles[lang]
                        chosen_lang = lang
                        break
                    
            if not chosen_track:
                raise Exception("No se encontraron subtítulos")

            json_url = None 
            for fmt in chosen_track:
                if fmt['ext'] == 'json3':
                    json_url = fmt.get('url')
                    break
                
            if not json_url:
                raise Exception("No se encontraron subtítulos en formato JSON")
            
            import urllib.request
            req = urllib.request.Request(json_url)
            with urllib.request.urlopen(req) as response:
                subs_data = json.loads(response.read().decode('utf-8'))
            
            text_lines = []
            for event in subs_data.get('events', []):
                if 'segs' in event:
                    for seg in event['segs']:
                        if 'utf8' in seg:
                            text_chunk = re.sub(r'[\u200b\u200c\u200d\uFEFF]', '', seg['utf8'])
                            text_chunk = text_chunk.replace('\n', ' ').strip()
                            if text_chunk:
                                if len(text_lines) == 0 or text_chunk not in text_lines[-3:]:
                                    text_lines.append(text_chunk)
            
            clean_text = " ".join(text_lines)
            clean_text = " ".join(clean_text.split())

            return {"text": f"\n[TRANSCRIPCIÓN DEL VÍDEO INSERTADO ({video_id})]:\n{clean_text}\n"}
        
    except Exception as e:
        return {"text": f"\n[VÍDEO INSERTADO SIN TRANSCRIPCIÓN: https://www.youtube.com/watch?v={video_id}]\n",
                "error": f"{str(e)}"}
    
    
    
    

@app.post("/find-rss")
async def findRss(request: URLRequest):
    if not request.url:
        raise HTTPException(status_code=400, detail="URL is required")
    
    debug_log = []
    debug_log.append(f"Iniciando búsqueda para: {request.url}")
    common_paths = ['/feed', '/rss', '/rss.xml', '/atom.xml', '/index.xml', '/feed.xml', '/feed/']
    parsed = urlparse(request.url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    
    for path in common_paths:
        candidate = f"{base_url}{path}"
        if await is_valid_feed(candidate, debug_log):
            return {
                "status": "success",
                "found_rss": candidate,
                "debug": debug_log
            }
    
    debug_log.append("Fuerza bruta agotada. Pasando a Playwright...")

    found_rss = None
    
    async with get_playwright_browser() as context:
        
        try:
            page = await context.new_page()
            await page.goto(request.url, wait_until='networkidle', timeout=20000)
            found_rss = await page.evaluate('''
                () => {
                    const el = document.querySelector('link[type*="rss"], link[type*="atom"], link[href*="feed"][rel="alternate"], link[type="application/rss+xml"], link[type="application/atom+xml"], link[type="application/rss"], link[type="application/atom"]');
                    return el ? el.href : null;    
                }                          
            ''')
        except Exception as e:
            debug_log.append(f"Error en Playwright: {str(e)}")
    
    if found_rss:
        final_url = urljoin(request.url, found_rss)
        return {
            "status": "success",
            "found_rss": final_url,
            "debug": debug_log
        }
        
    return {
        "status": "Error Finding RSS",
        "message": "No se ha encontrado un RSS para esta url",
        "found_rss": request.url,
        "debug": debug_log
    }

@app.post("/scrape")
async def scrape_url(request: URLRequest): 
    if not request.url:
        raise HTTPException(status_code=400, detail="URL is required")
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
        'Referer': 'https://www.google.com/',
        'X-Forwarded-For': '66.249.66.1'
    }
    
    cookies = {
        "CONSENT": "YES+cb.20230501-14-p0.es+FX+414",
        "SOCS": "CAESHAgBEhJnd3NfMjAyMzA4MTAtMF9SQzIaAmVzIAEaBgiA_LyaBg"
    }
    try:
        async with httpx.AsyncClient(follow_redirects=True, headers=headers, cookies=cookies) as client:
            response = await client.get(request.url, timeout=12.0)
            if response.status_code == 200:
                data = extract_article_data(response.text, response.url)
                forbidden_texts = [
                    "Nosotros y nuestros socios almacenamos",
                    "Usamos \ncookies\n y datos para",
                    "Si eliges Aceptar todo"
                ]
                if len(data["content"]) > 300 and not any(t in data["content"] for t in forbidden_texts):
                    data.update({"success": "succes", "method": "httpx"})
                    return data
    except Exception:
        pass
    
    async with get_playwright_browser() as context:
        try:
            await context.add_cookies([
                {
                    "name": "CONSENT",
                    "value": "YES+cb.20230501-14-p0.es+FX+414",
                    "domain": ".google.com",
                    "path": "/"
                },
                {
                    "name": "SOCS",
                    "value": "CAESHAgBEhJnd3NfMjAyMzA4MTAtMF9SQzIaAmVzIAEaBgiA_LyaBg",
                    "domain": ".google.com",
                    "path": "/"
                }
            ])
            
            page = await context.new_page()
            await page.goto(request.url, wait_until='domcontentloaded', timeout=30000)
                        
            if "consent.google.com" in page.url:
                await page.evaluate('''() => {
                    // 1. Atacamos primero a la mina de oro: el aria-label del botón principal
                    let btn = document.querySelector('button[aria-label="Rechazar todo"], button[aria-label="Reject all"], button[aria-label="Accept all"], button[aria-label="Aceptar todo"]');
                    
                    if (btn) {
                        btn.click();
                    } else {
                        // 2. Plan B (Por si le quitan el aria-label): 
                        // Buscamos cualquier span que tenga el texto, ignorando si está "hidden", y hacemos clic en su botón padre.
                        const spans = Array.from(document.querySelectorAll('span'));
                        const targetSpan = spans.find(s => 
                            s.innerText && s.innerText.trim().match(/rechazar todo|reject all|aceptar todo/i)
                        );
                        
                        if (targetSpan && targetSpan.closest('button')) {
                            targetSpan.closest('button').click();
                        } else {
                            // 3. Plan C: Formulario bruto
                            const form = document.querySelector('form');
                            if (form) form.submit();
                        }
                    }
                }''')
                
                await page.wait_for_url(lambda url: "consent.google.com" not in url, timeout=15000)
                await page.wait_for_timeout(2000)

            else:
                try:
                    selectores_cookies = [
                        "button:has-text('Aceptar todo')",
                        "span:has-text('Aceptar todo')",
                        "button:has-text('Accept all')",
                        "button[data-testid='accept-all-button']",
                        "#didomi-notice-agree-button",             
                        "#pmConsentWall-button-accept",            
                        ".sp_choice_type_11",                      
                        "#onetrust-accept-btn-handler",            
                        ".fc-cta-consent",
                        "text='Aceptar y continuar'",
                        "text='Aceptar todo'",
                        "text='Aceptar todas'",
                        "text='Aceptar'",
                        "text='Acepto'",
                        "text='Permitir todas'",
                        "text='Accept all'",
                        "text='Accept & continue'",
                        "text='Aceptar y cerrar'",
                        "text='Permitir todas las cookies'",
                        "text='SÍ, ACEPTO'",
                        "text='ACEPTAR'",
                        "text='Acepto y continúo gratis'",
                        "[id*='cookie'] button",
                        "[class*='cookie'] button"
                    ]
                    
                    cookie_clickeada = False
                    
                    for selector in selectores_cookies:
                        if cookie_clickeada:
                            break
                        locator = page.locator(selector)
                        if await locator.first.is_visible():
                            await locator.first.click(timeout=2000)
                            await page.wait_for_timeout(5000)
                            break
                        else:
                            for frame in page.frames:
                                locator = frame.locator(selector)
                                if await locator.first.is_visible():
                                    await locator.first.click(timeout=2000)
                                    await page.wait_for_timeout(5000)
                                    break
                except Exception as e:
                    pass
            
            clean_url = page.url
            
            title = await page.title()

            html_content = await page.content()
            
            soup_full = BeautifulSoup(html_content, 'html.parser')
            
            meta_image = soup_full.find("meta", property="og:image") or soup_full.find("meta", attrs={"name": "twitter:image"})
            image_url = meta_image["content"] if meta_image and meta_image.has_attr("content") else ""
            
            meta_author = soup_full.find("meta", property="article:author") or soup_full.find("meta", attrs={"name": "author"})
            author = meta_author["content"] if meta_author and meta_author.has_attr("content") else "Medio Informativo"
            
            try: 
                doc = Document(html_content)
                article_html = doc.summary()
                soup = BeautifulSoup(article_html, 'html.parser')
                
                video_url = None
                for iframe in soup_full.find_all("iframe"):
                    src = iframe.get("src")
                    if 'youtube' in src or 'youtu.be' in src:
                        video_url = src
                
                text_content = soup.get_text(separator = "\n")
                
                if len(text_content.strip()) < 200:
                    wp_content = soup_full.find(class_='entry-content') or soup_full.find(class_='article')
                    if wp_content:
                        text_content = wp_content.get_text(separator = "\n")
                
                clean_text = re.sub(r'\n\s*\n', '\n\n', text_content).strip()
                
            except Exception as e:
                raw_text = await page.evaluate("document.body.innerText")
                clean_text = raw_text.strip()
            
            return {
                "status": "success",
                "clean_url": clean_url,
                "title": title,
                "content": clean_text,
                "image_url": image_url,
                "author": author,
                "video_url": video_url
            }
        
        except Exception as e:
            return {
                "status": "partial_error",
                "message": str(e),
                "clean_url": page.url if page else request.url,
                "content": ""
            }


if __name__ == "__main__":
    uvicorn.run(app,host="0.0.0.0", port=8000)
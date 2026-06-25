# Apuntes Adicionales: Servicios Integrados a Dify

Este documento sirve como un anexo al `README.md` principal para documentar los servicios personalizados que se han añadido a esta instancia del proyecto Dify.

Junto con la arquitectura estándar de Dify, el ecosistema se ha ampliado y actualmente el `docker-compose.yaml` despliega tres servicios adicionales que potencian las capacidades de automatización, exposición a internet y recolección de datos.

## 1. n8n (Automatización de Flujos de Trabajo)
- **¿Qué es?**: [n8n](https://n8n.io/) es una herramienta avanzada de automatización de flujos de trabajo basada en nodos que permite conectar distintas aplicaciones y APIs.
- **¿Por qué se ha añadido?**: Se utiliza para orquestar flujos de trabajo complejos, pudiendo integrar los agentes y aplicaciones creadas en Dify con servicios de terceros, bases de datos o herramientas externas sin necesidad de programar integraciones desde cero.
- **Ubicación en el proyecto**: Su contenedor se inicializa y configura en el archivo `docker-compose.yaml` (ubicado dentro de la carpeta `docker/`).

## 2. ngrok (Exposición y Túneles Seguros)
- **¿Qué es?**: [ngrok](https://ngrok.com/) es un servicio que crea túneles seguros hacia localhost, exponiendo aplicaciones locales a internet mediante una URL pública temporal o fija.
- **¿Por qué se ha añadido?**: Se ha implementado este contenedor específicamente para poder **exponer n8n a internet** y permitir que reciba webhooks. En el contexto de este proyecto, esto es indispensable para **lograr la integración directa entre n8n y Telegram**, permitiendo que los bots de Telegram se comuniquen bidireccionalmente con nuestros flujos de trabajo en local.
- **Ubicación en el proyecto**: Se ejecuta como un contenedor más en el archivo `docker-compose.yaml`, enrutando el tráfico automáticamente hacia el puerto `5678` de n8n.

## 3. News Scraper (Extractor de Noticias Personalizado)
- **¿Qué es?**: Es un servicio de scraping implementado a medida en Python, diseñado para navegar, extraer y procesar información y noticias de fuentes externas.
- **¿Por qué se ha añadido?**: Actúa como una fuente activa de adquisición de datos. La información extraída por este scraper puede ser consumida por los flujos de n8n o inyectada directamente en las bases de conocimiento (Knowledge Bases) de Dify para que la inteligencia artificial responda basándose en datos actualizados en tiempo real.
- **Funcionamiento a grandes rasgos (`main.py`)**: 
  El núcleo de este servicio es una aplicación basada en **FastAPI** que expone tres rutas (endpoints) principales:
  1. **`/scrape` (Extracción de artículos)**: Recibe una URL y extrae el contenido limpio (texto, título, autor, imagen principal e incluso vídeos embebidos). Intenta hacerlo de forma rápida y ligera (con `httpx` y `BeautifulSoup`), pero si detecta muros de cookies, utiliza **Playwright** (un navegador invisible) con algoritmos específicos para localizar y hacer clic automáticamente en los botones de "Aceptar todo", logrando así acceder al contenido real de la noticia.
  2. **`/find-rss` (Búsqueda de Feeds)**: Dada la URL principal de un sitio web, este endpoint se encarga de localizar su feed RSS/Atom. Primero prueba suerte en rutas habituales (`/feed`, `/rss`, etc.) y, si falla, levanta Playwright para analizar el `<head>` de la página y encontrar las etiquetas `<link>` ocultas que apuntan al feed.
  3. **`/extract-youtube-transcript` (Transcripción de YouTube)**: Utilizando `yt-dlp` configurado con cookies de sesión, este endpoint extrae los metadatos y subtítulos (manuales o automáticos) de un vídeo de YouTube sin necesidad de descargar el vídeo pesado (MP4). Se encarga de procesar el JSON interno de YouTube y devuelve el texto limpio y concatenado de la transcripción.
- **Ubicación en el proyecto**: 
  Todo el código de esta herramienta se encuentra en el directorio `/news-scraper` en la raíz del proyecto. Su imagen se construye y despliega como un servicio más junto al resto del entorno dentro del `docker-compose.yaml`.

## 4. Notas de Configuración al Clonar el Repositorio
Por motivos de seguridad, ciertos archivos sensibles y datos de estado **no se suben al repositorio** (están excluidos vía `.gitignore`). Si otra persona clona este proyecto, deberá realizar las siguientes configuraciones iniciales para que los tres servicios funcionen correctamente:

### A. Archivos de Variables de Entorno (`.env`)
Los archivos `.env` (como `docker/.env` o `docker/envs/infrastructure/n8n.env`) no se suben al repositorio. Quien clone el proyecto deberá copiar los archivos `.env.example` correspondientes, renombrarlos a `.env` y rellenar las variables necesarias.
- **ngrok y n8n**: En el archivo `.env`, se deberán definir las variables `NGROK_DOMAIN` y `N8N_WEBHOOK_URL` con el dominio que ngrok vaya a utilizar. Además, si ngrok requiere un token de autenticación, este deberá configurarse según la cuenta de ngrok que se esté utilizando.

### B. Base de Datos y Flujos de n8n
- **Flujos (Workflows) y Credenciales**: La base de datos interna de n8n (que se guarda en un volumen de Docker independiente) no forma parte del código fuente. Por tanto, la nueva instancia de n8n arrancará vacía. Cualquier flujo de trabajo o credencial de integración que estuviera creado en la instancia original deberá importarse manualmente (desde archivos JSON exportados previamente) o volver a crearse.

### C. Cookies de News Scraper (YouTube)
- **Archivo de Cookies**: El scraper utiliza un archivo llamado `www.youtube.com_cookies.txt` (ubicado en `news-scraper/`) para poder eludir los bloqueos de YouTube mediante `yt-dlp`. **Este archivo contiene cookies de sesión personales y por seguridad ha sido excluido del repositorio**.
- **Cómo regenerarlo**: Al clonar el repo, este archivo faltará. Para que la funcionalidad de transcripción de YouTube opere correctamente, la persona deberá exportar sus propias cookies de YouTube utilizando una extensión del navegador (como *Get cookies.txt LOCALLY*) y guardar el resultado en el archivo `news-scraper/www.youtube.com_cookies.txt`.

---
*Para desplegar el entorno completo con Dify y estos servicios adicionales, simplemente navega al directorio `docker/` (o donde se encuentre tu docker-compose) y ejecuta `docker compose up -d`.*

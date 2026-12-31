# OneTV-EPG

Herramienta para generar una fuente XMLTV de programación, episodios e imágenes para One.tv.
Lee el catálogo de canales de Sincroguía dinámicamente; conserva los identificadores
de los 46 canales originales para los que sigue existiendo el mismo slug. Los demás
canales reciben un identificador estable derivado de su slug. Extrae los enlaces a
las dos imágenes cuando existen y las fechas exactas de inicio y fin. Conserva cada emisión por separado y añade `sub-title`, `category` y `episode-num` (`xmltv_ns`, índices desde cero) cuando la fuente aporta esos datos. No inventa números cuando faltan. No aloja los archivos de imagen ni copia sinopsis: el texto de la parrilla puede ser general de la serie en lugar de la sinopsis de un capítulo. Los identificadores de episodio permiten a One.tv buscar esa sinopsis en sus proveedores de metadatos. Incluye un índice auxiliar de imágenes
generales de los últimos 14 días; únicamente se consideran estables las URLs
idénticas observadas en fechas de emisión distintas. No añade emisiones falsas.

## Derechos y uso

El código es independiente de los contenidos de Sincroguía. Sus condiciones de uso
permiten reproducción para uso privado y exigen autorización expresa para
difusión pública. No se debe publicar el XML generado sin dicha autorización.
Los títulos, horarios y URLs de imágenes proceden del sitio de Sincroguía TV.
No se inventan horarios ni se generan imágenes ausentes. El extractor respeta
robots.txt y detiene el proceso ante denegaciones de acceso o limitaciones HTTP.

## Uso privado

Python 3.11 o superior, sin dependencias externas.

```sh
python3 -m unittest -v
python3 build_epg.py --output output
```

Genera `output/epg.xml`, `output/epg.xml.gz` y `output/status.json`.
El intervalo mínimo entre extracciones correctas es de 23 horas, salvo un cambio de versión del esquema. `status.json` informa del número de emisiones con temporada/episodio, título de capítulo y categoría.
Las actualizaciones incompletas no sustituyen el último fichero válido.

Para servirlo a One.tv desde un ordenador o dispositivo que permanezca encendido
en tu red doméstica, ejecuta:

```sh
python3 serve_epg.py --bind DIRECCION_IP_LOCAL
```

Introduce `http://DIRECCION_IP_LOCAL:8765/epg.xml.gz` como fuente EPG.
La IP debe pertenecer al equipo que ejecuta el script; no abras el puerto
en el router ni expongas el servidor a Internet. El servidor comprueba cada
15 minutos si han transcurrido 23 horas y reintenta si la extracción falla.

## Automatización en GitHub

El titular del repositorio ha confirmado que dispone de autorización para
distribuir públicamente la guía. No se alojan las imágenes: se incluyen sus
enlaces originales. La acción solo publica desde main en este repositorio.
Comprueba cada hora si han pasado 23 horas desde la última extracción válida.
GitHub Actions puede retrasar sus horarios. También puede iniciarse manualmente
con la opción de forzar la actualización.

Cuando el repositorio sea público y la primera extracción termine correctamente,
la dirección XMLTV comprimida estable sin autenticación será:

`https://raw.githubusercontent.com/Ayanabyte/OneTV-EPG/main/output/epg.xml.gz`

No requiere GitHub Pages, token ni un servidor local.

En One.tv: añadir la URL como EPG de TV, habilitar Póster y Fanart y elegir la
fuente de imágenes en TDT o en cada lista IPTV. Puede dejarse desactivada la
programación y las descripciones si ya se usa otra guía. Si la TDT agrupa varios capítulos en un único bloque, elegir Sincroguía como fuente de programación de ese canal permite mostrar las emisiones individuales cuando están disponibles.

Las pruebas usan datos sintéticos, sin copiar contenidos del sitio.

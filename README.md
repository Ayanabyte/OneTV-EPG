# OneTV-EPG

Herramienta para generar una fuente XMLTV de imágenes de programación para One.tv.
Lee el catálogo de canales de Sincroguía dinámicamente; conserva los identificadores
de los 46 canales originales para los que sigue existiendo el mismo slug. Los demás
canales reciben un identificador estable derivado de su slug. Extrae los enlaces a
las dos imágenes cuando existen y las fechas exactas de inicio y fin. No aloja
los archivos de imagen ni copia sinopsis.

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
El intervalo mínimo entre extracciones correctas es de 23 horas.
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

## Automatización privada en GitHub

La acción solo publica si el repositorio es privado y se ejecuta en main.
Comprueba cada hora si han pasado 23 horas desde la última extracción válida.
GitHub Actions puede retrasar sus horarios. También puede iniciarse manualmente
con la opción de forzar la actualización. Mantén el repositorio privado: ponerlo
público expondría también los ficheros generados en su historial.

Cuando la primera extracción termine correctamente, la dirección estable es:

`https://api.github.com/repos/Ayanabyte/OneTV-EPG/contents/output/epg.xml.gz?ref=main`

El cliente debe enviar `Accept: application/vnd.github.raw+json` y
`Authorization: Bearer TOKEN`. Crea un token fine-grained limitado a este
repositorio con Contents: read-only. No incluyas el token en la URL ni en
el código. No requiere GitHub Pages ni un servidor local.

En One.tv: añadir la URL como EPG de TV, habilitar Póster y Fanart y elegir la
fuente de imágenes en TDT o en cada lista IPTV. Puede dejarse desactivada la
programación y las descripciones si ya se usa otra guía.

Las pruebas usan datos sintéticos, sin copiar contenidos del sitio.

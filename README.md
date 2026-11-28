# Álbum familiar · VideoExplorer

Interfaz local para explorar la carpeta `Videos` sin subir archivos a internet.

## Iniciar

En Windows, abre PowerShell en esta carpeta y ejecuta:

```powershell
python app.py
```

Después abre http://127.0.0.1:8765 en el navegador. Para cerrar, pulsa Ctrl+C en PowerShell.

### Abrir desde el móvil

Conecta el móvil a la misma red Wi-Fi que el ordenador. Al iniciar, PowerShell muestra una dirección `http://...:8765`; también aparece como **Acceso móvil** en la cabecera del álbum. Escríbela en el navegador del teléfono. El servidor solo se publica en la red local y no sube vídeos a internet. Si Windows pregunta, permite el acceso de Python en redes privadas. Si no aparece la dirección, reinicia la aplicación con el ordenador conectado a la Wi-Fi.

## Funciones

- Búsqueda por nombre y navegación por año.
- Panel lateral de filtros con casillas para fecha (año), lugar físico deducido de metadatos con nombre o de carpetas reconocidas, personas y contenido. Se pueden combinar valores de una categoría y cruzar categorías; cada opción indica cuántos vídeos coinciden.
- Dos columnas de vídeos separadas por orientación horizontal y vertical.
- Etiquetas automáticas para el año, los lugares con nombre que existan en metadatos o puedan reconocerse en carpetas (por ejemplo, Huaraz → Perú), el contenido reconocible en nombre/carpeta y las personas nombradas en esos datos (o `Familia` si no aparece una persona reconocible).
- Botón **Editar** en el panel para cambiar el nombre visible u ocultar valores de cada categoría. Permite además crear vocabulario de personas y etiquetas para asignarlo después a los vídeos. Esos ajustes se guardan junto a la biblioteca y no modifican los nombres, carpetas ni fechas originales.
- Etiquetas automáticas tomadas de las carpetas y del nombre, además de etiquetas, personas, favoritos y notas manuales guardados en `video-library.json`.
- Miniaturas creadas al aparecer un vídeo en pantalla y almacenadas en `ConvertedVideos/.thumbnails` para reutilizarlas. Se usa FFmpeg si está disponible (incluidos formatos antiguos) y el navegador como alternativa. No se transcodifican los vídeos completos.
- Reproducción desde la carpeta original `Videos`.
- Eliminar con confirmación.
- Fecha extraída de nombres con formato `AAAA-MM-DD`; si falta, usa la fecha del archivo o el año de carpeta.

El servidor local admite solicitudes por rangos para que el navegador pueda buscar dentro de archivos grandes sin descargarlos enteros.

La aplicación no convierte ni duplica vídeos y no implementa reconocimiento facial automático. Los nombres de personas se pueden registrar manualmente para filtrar la colección. Los originales se mantienen intactos salvo que se confirme su eliminación desde la interfaz.

## Metadatos técnicos opcionales

Para que la ficha de cada vídeo muestre duración, resolución, códec y, si está guardada en el archivo, fecha de grabación o un lugar con nombre; las coordenadas no se muestran, instala FFmpeg (incluye FFprobe). En Windows con `winget`, ejecuta:

```powershell
winget install --id Gyan.FFmpeg -e
```

Cierra y vuelve a abrir PowerShell y reinicia `python app.py`. Comprueba que Windows lo encuentra con `ffprobe -version`. Si winget no está disponible, descarga FFmpeg desde la página oficial, que enlaza a compilaciones para Windows, y añade su carpeta `bin` al `PATH`.

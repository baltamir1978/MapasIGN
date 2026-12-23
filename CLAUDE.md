# MapasIGN

App de escritorio para Linux (Python + PyQt6, todo de los paquetes de Debian 13; desde la 0.2.0, antes GTK 4) para ver, guardar e
imprimir en A3/A4 los mapas del IGN. Empezada el 23-dic-2026. Repositorio público: ni secretos ni datos personales
(tampoco en capturas, pruebas o coordenadas de ejemplo: se usan los Picos de Europa).

## Piezas (`mapasign/`)

- `geo.py`: Web Mercator normalizado (0..1) y UTM (Krüger), sin pyproj.
- `capas.py`: las capas WMTS. Topográfico y ortofoto, como GpsDroid; callejero y rótulos, en imagen (`ign-base`).
- `red.py`: HTTP con la biblioteca de Python (sin `requests`), una conexión abierta por hilo y servidor.
- `almacen.py`: SQLite en `~/.local/share/mapas-ign/teselas.db`. Todo lo visto se guarda, sin tope. Un mapa guardado
  es una caja con nombre: `descargar` baja lo que falta (retoma) o todo (renovar); `borrar` respeta lo compartido.
- `hoja.py`: la hoja. `Hoja.zoom` elige el nivel cuya **cartografía** se lee a esa escala (no el de más puntos: los
  rótulos encogen a la mitad con cada zoom; el MTN25 es el mismo dibujo en z15 y z16). `dibujar` pinta con QPainter en mm, igual
  para el PDF (`QPdfWriter`) y para imprimir (`QPrinter`, papel sin márgenes); Qt recomprime el JPEG (≈ +10 %). La escala corrige el Mercator con la latitud del centro.
- `mapa.py`: widget propio del mapa (QWidget + QPainter; las teselas se decodifican en hilos como QImage).
  `app.py`: la ventana. Los hilos no tocan la interfaz: pasan funciones por `Puente` (señal de Qt).

## Comprobar

`python3 pruebas/probar.py` (sin red ni pantalla) tiene que decir «Todo bien». `Tools/build-deb.sh` lo pasa y deja el
`.deb` en `~/Documentos/Software`. Sin pantalla, la interfaz se mira con `QT_QPA_PLATFORM=offscreen` y `ventana.grab()` (sin iconos del tema:
hay texto de repuesto); para no tocar los mapas de verdad, `XDG_DATA_HOME` y `XDG_CONFIG_HOME` a una carpeta temporal.

## Estado

- 0.1.0 (23-dic-2026): primera versión. Vista en pantalla virtual y PDF comprobados (A3, mural A4 2×2, Canarias).
  **Sin probar en un escritorio de verdad ni en una impresora.**
- 0.1.1 (23-dic-2026): los PDF y la impresión de varias hojas podían cerrar la app (fallo de segmentación): cairo no
  copia el JPEG incrustado y lo lee en `show_page`, cuando `dibujar` ya había soltado la imagen. Ahora `dibujar` la
  devuelve y quien llama la guarda hasta entonces. Con prueba (mural de 6 hojas grandes).
- 0.2.0 (23-dic-2026): pasada de GTK 4 + libadwaita a **PyQt6**, a petición de Bruno: el único escritorio es el HP,
  con KDE, que ya trae Qt, y así no hacen falta GTK4, PyGObject, pycairo ni `requests` (`red.py` usa la biblioteca de
  Python). Misma función y mismos datos (`~/.local/share/mapas-ign`, `~/.config/mapas-ign.json`). PDF comparado con
  el de la 0.1.1: igual. Comprobado en pantalla virtual y en la sesión de KDE (captura), PDF de 2 hojas, guardar y
  borrar una zona y buscar. **Sin probar a mano por Bruno ni en una impresora.**

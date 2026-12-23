# MapasIGN

App de escritorio para Linux (Python + GTK 4 + libadwaita, todo de los paquetes de Debian 13) para ver, guardar e
imprimir en A3/A4 los mapas del IGN. Empezada el 23-dic-2026. Repositorio público: ni secretos ni datos personales
(tampoco en capturas, pruebas o coordenadas de ejemplo: se usan los Picos de Europa).

## Piezas (`mapasign/`)

- `geo.py`: Web Mercator normalizado (0..1) y UTM (Krüger), sin pyproj.
- `capas.py`: las capas WMTS. Topográfico y ortofoto, como GpsDroid; callejero y rótulos, en imagen (`ign-base`).
- `almacen.py`: SQLite en `~/.local/share/mapas-ign/teselas.db`. Todo lo visto se guarda, sin tope. Un mapa guardado
  es una caja con nombre: `descargar` baja lo que falta (retoma) o todo (renovar); `borrar` respeta lo compartido.
- `hoja.py`: la hoja. `Hoja.zoom` elige el nivel cuya **cartografía** se lee a esa escala (no el de más puntos: los
  rótulos encogen a la mitad con cada zoom; el MTN25 es el mismo dibujo en z15 y z16). `dibujar` pinta en cairo, igual
  para el PDF y para imprimir; el JPEG va incrustado tal cual. La escala corrige el Mercator con la latitud del centro.
- `mapa.py`: widget propio del mapa. `app.py`: la ventana.

## Comprobar

`python3 pruebas/probar.py` (sin red ni pantalla) tiene que decir «Todo bien». `Tools/build-deb.sh` lo pasa y deja el
`.deb` en `~/Documentos/Software`. Sin pantalla, la interfaz se mira con `xvfb-run` (`GDK_BACKEND=x11 GSK_RENDERER=cairo`).

## Estado

- 0.1.0 (23-dic-2026): primera versión. Vista en pantalla virtual y PDF comprobados (A3, mural A4 2×2, Canarias).
  **Sin probar en un escritorio de verdad ni en una impresora.**
- 0.1.1 (23-dic-2026): los PDF y la impresión de varias hojas podían cerrar la app (fallo de segmentación): cairo no
  copia el JPEG incrustado y lo lee en `show_page`, cuando `dibujar` ya había soltado la imagen. Ahora `dibujar` la
  devuelve y quien llama la guarda hasta entonces. Con prueba (mural de 6 hojas grandes).

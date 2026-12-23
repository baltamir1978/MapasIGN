# Mapas IGN

App de escritorio para Linux para **ver, guardar e imprimir a escala** los mapas del Instituto Geográfico Nacional de
España: topográfico, satélite, híbrido y callejero.

> **Sólo para España**: fuera de lo que cubre el IGN no hay mapa. La interfaz está en español.

![Preparar una hoja A3](capturas/imprimir.jpg)

## Qué hace

- **Imprime a escala real** en A4 o A3, o guarda un PDF, de 1:5.000 a 1:1.000.000. El recuadro rojo enseña lo que
  cabe en el papel. Cada hoja lleva título, barra de escala, coordenadas del centro y, si se quiere, **cuadrícula UTM**
  para dar y buscar posiciones con el mapa en la mano.
- **Murales**: reparte el mapa en varias hojas que se solapan 1 cm para pegarlas. Así sale un mapa grande de una
  impresora de A4.
- **Guarda zonas para usarlas sin conexión**, con las capas y el detalle que se elijan; antes de bajar nada dice cuánto
  ocupará. Una descarga cortada se retoma. Lo que se va viendo también se queda en el disco.
- **Busca** pueblos, montes y calles, o va a unas coordenadas: `43.2, -4.81` o `30 353000 4784900` (UTM). Las
  coordenadas funcionan sin red.

| Mural de 3×2 hojas | Zonas guardadas |
|---|---|
| ![Mural](capturas/mural.jpg) | ![Guardados](capturas/guardados.jpg) |

Una hoja A3 a 1:25.000:

![Hoja A3](capturas/hoja-a3.jpg)

## Instalar

En Debian 13 (o una distribución con GTK 4 y libadwaita 1.7 o posterior), con el `.deb` de la
[última versión](https://github.com/baltamir1978/MapasIGN/releases/latest):

```sh
sudo apt install ./mapas-ign_0.1.0_all.deb
```

Sin instalar, desde el repositorio: `./mapas-ign` (hacen falta `python3-gi`, `python3-gi-cairo`, `python3-pil`,
`python3-requests`, `gir1.2-gtk-4.0` y `gir1.2-adw-1`).

## Consejos

- Al imprimir un PDF, **tamaño real (100 %)**, sin «ajustar a la página»: si no, la escala deja de valer. Se comprueba
  con una regla sobre la barra de escala.
- «Detalle» cambia el dibujo del mapa, no sólo la nitidez: más detalle trae la letra más pequeña.
- Los mapas guardados están en `~/.local/share/mapas-ign`.

## Privacidad

Sin cuentas ni telemetría. La app pide los mapas al IGN; lo que se busca va a Photon y, si lleva un número de portal,
también a CartoCiudad.

## Licencia y datos

Código: [MIT](LICENSE). Mapas: © Instituto Geográfico Nacional de España, CC BY 4.0 (ign.es / scne.es). Búsqueda:
[Photon](https://photon.komoot.io), con datos © colaboradores de OpenStreetMap, y CartoCiudad (IGN). No es una app
oficial del IGN.

---

*Linux desktop app (GTK 4, Python) to view, save offline and print to scale (A4/A3, multi-sheet murals, UTM grid) the
maps of Spain's National Geographic Institute. Spain only; interface in Spanish.*

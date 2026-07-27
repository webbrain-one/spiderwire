# SpiderWire

[![PyPI](https://img.shields.io/pypi/v/spiderwire.svg)](https://pypi.org/project/spiderwire/)
[![Python](https://img.shields.io/pypi/pyversions/spiderwire.svg)](https://pypi.org/project/spiderwire/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/1am/spiderwire/actions/workflows/ci.yml/badge.svg)](https://github.com/1am/spiderwire/actions/workflows/ci.yml)

Librería abierta de Modbus RTU y CLI `gss-ctrl` para el bus periférico **SpiderFarmer GSS** (ventiladores en línea, sensor de CO₂, concentrador de sensores, controlador de luces). El hub GSS OEM es un maestro Modbus RTU sobre un diseño de cableado RJ12 propietario; SpiderWire reemplaza ese hub para que puedas controlar el bus desde cualquier host, de forma local y sin cuenta en la nube.

> **No oficial y experimental.** Este es un proyecto independiente sin afiliación, respaldo o relación con SpiderFarmer. Funciona en mi hardware, pero el ecosistema GSS se distribuye en muchas revisiones de hardware y firmware; es posible que el tuyo se comporte de manera diferente o no funcione en absoluto. Espera detalles sin pulir y verifica el comportamiento en tu propio bus antes de confiar en él.

Dos interfaces, una librería:

| Interfaz                     | Rol                                       | Qué incluye                                           |
| --------------------------- | ------------------------------------------ | ------------------------------------------------------------ |
| Paquete Python `spiderwire` | Transporte, mapa de registros, maestro de bus | `bus.py`, `protocol.py`, `registers.py`, `transport.py`      |
| CLI `gss-ctrl`              | Pruebas / ops / control manual sobre USB-RS485 | `gss-ctrl scan / poll / read / write / fan / blower / light` |

Una integración complementaria para Home Assistant se encuentra en [spiderfarmer-ha](https://github.com/1am/spiderfarmer-ha).

## Hardware

Consulta [./docs/hw-notes.md](./docs/hw-notes.md) para más detalles sobre cómo conectarse al bus.

## Uso

Puedes usarlo independientemente como controlador y lector del bus.

[![asciicast](https://asciinema.org/a/1030214.svg)](https://asciinema.org/a/1030214)

También es posible simplemente "olfatear" (sniff) el bus con el GSS conectado para ver qué está sucediendo, pero como es de esperar, habrá bastantes errores de CRC al tener 2 dispositivos haciendo sondeo (polling) en el mismo bus.

[![asciicast](https://asciinema.org/a/pjMOnAvHK90CbKit.svg)](https://asciinema.org/a/pjMOnAvHK90CbKit)

## Instalación

Desde PyPI (recomendado):

```bash
pip install spiderwire
```

Desde el código fuente (para desarrollo):

```bash
git clone https://github.com/1am/spiderwire.git
cd spiderwire
uv sync                        # instala runtime + herramientas de desarrollo (pytest, ruff, build, twine)
# o, con pip:
pip install -e .
pip install pytest ruff build twine
```

Requiere Python 3.10+ y un adaptador USB-RS485 (`pyserial` es la única dependencia de ejecución).

## Inicio rápido de la CLI

```bash
make scan    PORT=/dev/ttyUSB0        # descubrir dispositivos en el bus
make poll    PORT=/dev/ttyUSB0        # modo maestro: sondeo escalonado + heartbeat
make read    PORT=... ADDR=0x0A QTY=28
make fan     PORT=... ADDR=0x04 SPEED=15
make light   PORT=... PCT=50
make blower  PORT=... PCT=40
```

Sin el hub GSS OEM en el bus, **`gss-ctrl poll`** asume las funciones de maestro: sondeo escalonado (~1 s rápido, ~2.5 s actuadores, ~7 s escaneo) más el broadcast de heartbeat del punto de consigna (~3.5 s), coincidiendo con la cadencia OEM que esperan los periféricos.

CLI completa: `gss-ctrl --help`. Comandos: `scan`, `poll`, `read`, `write`, `fan`, `blower`, `light`.

## Uso de la librería

```python
from spiderwire import BusMaster, RS485Transport

with RS485Transport("/dev/ttyUSB0", baudrate=115200) as tx:
    bus = BusMaster(tx)
    bus.poll_loop(interval=1.0, callback=print)
```

Consulta `src/spiderwire/bus.py` para el planificador escalonado, `src/spiderwire/registers.py` para el mapa de registros por dispositivo y `src/spiderwire/transport.py` para el formateador RS-485.

## Estructura

```
spiderwire/
├── src/
│   ├── spiderwire/              Paquete Python (lib)
│   │   ├── bus.py               maestro escalonado + planificador de heartbeat
│   │   ├── protocol.py          trama Modbus RTU + CRC
│   │   ├── registers.py         mapa de registros por dispositivo + decodificadores
│   │   └── transport.py         formateador RS-485 sobre pyserial
│   └── gss_ctrl_pc/             CLI gss-ctrl (sustituto del maestro OEM)
├── tests/                       suite de pytest (no requiere hardware)
├── docs/                        referencia de protocolo + mapa de dispositivos
├── pyproject.toml               construye el wheel de `spiderwire` + el script `gss-ctrl`
└── Makefile                     atajos de desarrollo
```

## Documentación

- [`docs/device-map.md`](docs/device-map.md) - mapa de registros por dispositivo para cada dirección observada en el bus.
- [`docs/protocol-analysis.md`](docs/protocol-analysis.md) - referencia del protocolo: capa física, códigos de función, sondeo escalonado, heartbeat.
- [`docs/hw-notes.md`](docs/hw-notes.md) - notas sobre la placa del hub OEM y pinout del RJ12.

## Licencia

Copyright (c) 2026 [1AM](https://1am.pl)

Publicado bajo la [Licencia MIT](LICENSE) - libre de usar, modificar y distribuir, incluyendo en productos comerciales y de código cerrado. El único requisito es que el aviso de copyright y el texto de la licencia se preserven en las copias o partes sustanciales del software.

## Descargo de responsabilidad

Este software se proporciona "tal cual", sin garantía de ningún tipo, expresa o implícita, incluyendo pero no limitada a las garantías de comerciabilidad, idoneidad para un propósito particular y no infracción.

Este proyecto interactúa con equipos de cultivo alimentados por red eléctrica a través de un bus RS-485. El cableado incorrecto, conectores mal instalados, dispositivos no compatibles o el mal uso del protocolo pueden dañar el hardware, anular las garantías del fabricante, provocar incendios o resultar en lesiones personales. Usted es el único responsable de verificar la corrección de su cableado, la configuración de sus dispositivos y los comandos que envíe.

En ningún caso el autor o los colaboradores serán responsables de ningún daño directo, indirecto, incidental, especial, ejemplar o consecuente, incluyendo pero no limitado a daños en equipos, cultivos, propiedad o personas, que surjan del uso o la imposibilidad de usar este software.

Úselo bajo su propio riesgo.

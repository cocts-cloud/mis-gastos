"""Emite en ARCA las facturas mensuales de los clientes de clientes.json.

Uso:
    python -m arca.facturar --ultimo                 # consulta el último número emitido
    python -m arca.facturar maineri bitar            # emite solo esos clientes
    python -m arca.facturar --todos --mes "Nov 26"   # emite las de clientes mensuales
    python -m arca.facturar hm --importe 85000       # cliente ocasional con monto

Configuración por variables de entorno:
    ARCA_CUIT      CUIT del emisor (ej. 20286560955)
    ARCA_CERT      ruta al certificado (.crt)
    ARCA_KEY       ruta a la clave privada (.key)
    ARCA_ENTORNO   homo (pruebas, por defecto) o prod
    ARCA_PTO_VTA   punto de venta habilitado para web services
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from .wsaa import obtener_ta
from .wsfe import CONDICION_IVA, WSFE, ErrorARCA

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
         "Septiembre", "Octubre", "Noviembre", "Diciembre"]
CLIENTES = Path(__file__).parent / "clientes.json"
REGISTRO = Path(__file__).parent / "emitidas.jsonl"


def _config() -> dict:
    faltan = [v for v in ("ARCA_CUIT", "ARCA_CERT", "ARCA_KEY", "ARCA_PTO_VTA") if not os.environ.get(v)]
    if faltan:
        sys.exit(f"Faltan variables de entorno: {', '.join(faltan)}")
    return {
        "cuit": os.environ["ARCA_CUIT"],
        "cert": os.environ["ARCA_CERT"],
        "key": os.environ["ARCA_KEY"],
        "entorno": os.environ.get("ARCA_ENTORNO", "homo"),
        "pto_vta": int(os.environ["ARCA_PTO_VTA"]),
    }


def _mes_facturado(texto: str | None) -> tuple[str, str]:
    """Devuelve ('Nov 26', 'Noviembre'); por defecto, el mes anterior."""
    if texto:
        abrev = texto.strip()
        nombre = next(m for m in MESES if m.lower().startswith(abrev[:3].lower()))
        return abrev, nombre
    hoy = date.today()
    m = hoy.month - 1 or 12
    a = hoy.year if hoy.month > 1 else hoy.year - 1
    return f"{MESES[m - 1][:3]} {str(a)[2:]}", MESES[m - 1]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("clientes", nargs="*", help="claves de clientes.json")
    p.add_argument("--todos", action="store_true", help="emitir a todos los clientes")
    p.add_argument("--mes", help='mes facturado, ej. "Nov 26" (por defecto el mes anterior)')
    p.add_argument("--importe", type=float, help="importe distinto al de clientes.json (solo con un cliente)")
    p.add_argument("--ultimo", action="store_true", help="solo consultar el último número emitido")
    a = p.parse_args()

    cfg = _config()
    ta = obtener_ta(cfg["cuit"], cfg["cert"], cfg["key"], cfg["entorno"])
    ws = WSFE(cfg["cuit"], ta["token"], ta["sign"], cfg["entorno"])
    print(f"Entorno: {cfg['entorno'].upper()}  |  Punto de venta: {cfg['pto_vta']}")

    if a.ultimo:
        print(f"Último Factura C emitida: {ws.ultimo_numero(cfg['pto_vta'])}")
        return

    clientes = json.loads(CLIENTES.read_text())
    claves = [k for k, c in clientes.items() if c.get("mensual")] if a.todos else a.clientes
    if not claves:
        p.error("indicá clientes o --todos")
    if a.importe and len(claves) != 1:
        p.error("--importe solo se puede usar con un cliente")
    desconocidos = [c for c in claves if c not in clientes]
    if desconocidos:
        p.error(f"clientes desconocidos: {', '.join(desconocidos)}")
    for clave in claves:
        c = clientes[clave]
        if c["condicion_iva"] not in CONDICION_IVA:
            p.error(f"{clave}: falta confirmar la condición frente al IVA en clientes.json")
        if not (a.importe or c.get("importe")):
            p.error(f"{clave}: no tiene importe fijo, indicalo con --importe")

    mes, _ = _mes_facturado(a.mes)
    for clave in claves:
        c = clientes[clave]
        importe = a.importe or c["importe"]
        try:
            r = ws.emitir_factura_c(cfg["pto_vta"], c["cuit"], c["condicion_iva"], importe)
        except ErrorARCA as e:
            print(f"✗ {clave}: {e}")
            continue
        r.update(cliente=clave, entorno=cfg["entorno"], mes=mes,
                 descripcion=c["descripcion"].format(mes=mes),
                 archivo=c["archivo"].format(numero=r["numero"], mes=mes))
        with REGISTRO.open("a") as fh:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"✓ {clave}: Factura C {r['pto_vta']:05d}-{r['numero']:08d}  "
              f"${importe:,.2f}  CAE {r['cae']} (vence {r['vto_cae']})")


if __name__ == "__main__":
    main()

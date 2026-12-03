"""Autenticación con ARCA (WSAA): obtiene token y sign para un servicio.

ARCA entrega un "ticket de acceso" (TA) válido por 12 horas y rechaza pedir
otro mientras el anterior siga vigente, así que se guarda en disco y se reutiliza.
"""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7
from zeep import Client

WSAA_WSDL = {
    "homo": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms?wsdl",
    "prod": "https://wsaa.afip.gov.ar/ws/services/LoginCms?wsdl",
}

CACHE_DIR = Path(__file__).parent / ".ta_cache"


def _tra(servicio: str) -> bytes:
    """Arma el pedido de ticket (TRA) en XML."""
    ahora = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%S%z"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<loginTicketRequest version="1.0"><header>'
        f"<uniqueId>{int(time.time())}</uniqueId>"
        f"<generationTime>{(ahora - timedelta(minutes=10)).strftime(fmt)}</generationTime>"
        f"<expirationTime>{(ahora + timedelta(minutes=10)).strftime(fmt)}</expirationTime>"
        f"</header><service>{servicio}</service></loginTicketRequest>"
    ).encode()


def _firmar(tra: bytes, cert_path: Path, key_path: Path) -> str:
    """Firma el TRA en formato CMS (PKCS#7) y lo devuelve en base64."""
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    cms = (
        pkcs7.PKCS7SignatureBuilder()
        .set_data(tra)
        .add_signer(cert, key, hashes.SHA256())
        .sign(serialization.Encoding.DER, [])
    )
    return base64.b64encode(cms).decode()


def obtener_ta(cuit: str, cert_path: Path, key_path: Path, entorno: str = "homo",
               servicio: str = "wsfe") -> dict:
    """Devuelve {'token', 'sign', 'expira'}; usa el TA guardado si sigue vigente."""
    CACHE_DIR.mkdir(exist_ok=True)
    cache = CACHE_DIR / f"{entorno}_{servicio}_{cuit}.json"
    if cache.exists():
        ta = json.loads(cache.read_text())
        if datetime.fromisoformat(ta["expira"]) > datetime.now(timezone.utc) + timedelta(minutes=5):
            return ta

    cms = _firmar(_tra(servicio), Path(cert_path), Path(key_path))
    respuesta = Client(WSAA_WSDL[entorno]).service.loginCms(in0=cms)

    xml = ET.fromstring(respuesta)
    ta = {
        "token": xml.findtext("credentials/token"),
        "sign": xml.findtext("credentials/sign"),
        "expira": datetime.fromisoformat(xml.findtext("header/expirationTime")).isoformat(),
    }
    cache.write_text(json.dumps(ta))
    cache.chmod(0o600)
    return ta

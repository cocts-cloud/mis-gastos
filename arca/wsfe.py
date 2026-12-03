"""Factura electrónica (WSFEv1): consulta el último número y pide CAE."""
from __future__ import annotations

from datetime import date

from zeep import Client

WSFE_WSDL = {
    "homo": "https://wswhomo.afip.gov.ar/wsfev1/service.asmx?WSDL",
    "prod": "https://servicios1.afip.gov.ar/wsfev1/service.asmx?WSDL",
}

FACTURA_C = 11
CONCEPTO_SERVICIOS = 2
DOC_CUIT = 80

# Condición frente al IVA del receptor (obligatoria desde la RG 5616)
CONDICION_IVA = {
    "responsable_inscripto": 1,
    "exento": 4,
    "consumidor_final": 5,
    "monotributo": 6,
}


class ErrorARCA(Exception):
    pass


def _errores(resp) -> list[str]:
    msgs = []
    if getattr(resp, "Errors", None):
        msgs += [f"[{e.Code}] {e.Msg}" for e in resp.Errors.Err]
    return msgs


class WSFE:
    def __init__(self, cuit: str, token: str, sign: str, entorno: str = "homo"):
        self.client = Client(WSFE_WSDL[entorno])
        self.auth = {"Token": token, "Sign": sign, "Cuit": int(cuit)}

    def ultimo_numero(self, pto_vta: int, tipo: int = FACTURA_C) -> int:
        r = self.client.service.FECompUltimoAutorizado(Auth=self.auth, PtoVta=pto_vta, CbteTipo=tipo)
        if errs := _errores(r):
            raise ErrorARCA("; ".join(errs))
        return r.CbteNro

    def emitir_factura_c(self, pto_vta: int, cuit_cliente: str, condicion_iva: str,
                         importe: float, fecha: date | None = None,
                         desde: date | None = None, hasta: date | None = None) -> dict:
        """Emite una Factura C de servicios y devuelve número, CAE y vencimiento."""
        fecha = fecha or date.today()
        desde, hasta = desde or fecha, hasta or fecha
        numero = self.ultimo_numero(pto_vta) + 1
        f = lambda d: d.strftime("%Y%m%d")  # noqa: E731

        detalle = {
            "Concepto": CONCEPTO_SERVICIOS,
            "DocTipo": DOC_CUIT,
            "DocNro": int(cuit_cliente),
            "CbteDesde": numero,
            "CbteHasta": numero,
            "CbteFch": f(fecha),
            "ImpTotal": round(importe, 2),
            "ImpTotConc": 0,
            "ImpNeto": round(importe, 2),  # en Factura C el neto es el total
            "ImpOpEx": 0,
            "ImpTrib": 0,
            "ImpIVA": 0,
            "FchServDesde": f(desde),
            "FchServHasta": f(hasta),
            "FchVtoPago": f(fecha),
            "MonId": "PES",
            "MonCotiz": 1,
            "CondicionIVAReceptorId": CONDICION_IVA[condicion_iva],
        }
        pedido = {
            "FeCabReq": {"CantReg": 1, "PtoVta": pto_vta, "CbteTipo": FACTURA_C},
            "FeDetReq": {"FECAEDetRequest": [detalle]},
        }
        r = self.client.service.FECAESolicitar(Auth=self.auth, FeCAEReq=pedido)

        errs = _errores(r)
        det = r.FeDetResp.FECAEDetResponse[0] if r.FeDetResp else None
        if det is not None and det.Observaciones:
            errs += [f"[{o.Code}] {o.Msg}" for o in det.Observaciones.Obs]
        if det is None or det.Resultado != "A":
            raise ErrorARCA("Factura rechazada: " + ("; ".join(errs) or "sin detalle"))

        return {
            "numero": numero,
            "pto_vta": pto_vta,
            "cae": det.CAE,
            "vto_cae": det.CAEFchVto,
            "fecha": f(fecha),
            "importe": importe,
            "observaciones": errs,
        }

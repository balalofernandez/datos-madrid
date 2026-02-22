"""
Madrid Parking SOAP API Client
Reads parking data from https://servayto.madrid.es/MTPAR_WSINFO/InfoParking
"""

import xml.etree.ElementTree as ET
from datetime import datetime

import requests

ENDPOINT = "https://servayto.madrid.es/MTPAR_WSINFO/InfoParking"
NS_TEMPURI = "http://tempuri.org/"
NS_INFOPARKING = "http://schemas.datacontract.org/2004/07/InfoParking"
NS_ARRAYS = "http://schemas.microsoft.com/2003/10/Serialization/Arrays"

HEADERS = {
    "Content-Type": "text/xml; charset=utf-8",
}


def soap_request(action: str, body_xml: str) -> ET.Element:
    """Send a SOAP request and return the parsed XML response body."""
    envelope = f"""<?xml version="1.0" encoding="utf-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
                  xmlns:tem="http://tempuri.org/"
                  xmlns:inf="http://schemas.datacontract.org/2004/07/InfoParking"
                  xmlns:arr="http://schemas.microsoft.com/2003/10/Serialization/Arrays">
  <soapenv:Header/>
  <soapenv:Body>
    {body_xml}
  </soapenv:Body>
</soapenv:Envelope>"""

    headers = {**HEADERS, "SOAPAction": action}
    resp = requests.post(ENDPOINT, data=envelope.encode("utf-8"), headers=headers, timeout=30)
    resp.raise_for_status()
    return ET.fromstring(resp.content)


def find_all(root: ET.Element, tag: str, ns: str = NS_INFOPARKING) -> list[ET.Element]:
    """Find all elements matching a tag in the given namespace."""
    return root.findall(f".//{{{ns}}}{tag}")


def text(element: ET.Element, tag: str, ns: str = NS_INFOPARKING) -> str:
    """Get text content of a child element, or empty string if missing."""
    child = element.find(f"{{{ns}}}{tag}")
    return child.text if child is not None and child.text else ""


# ---------------------------------------------------------------------------
# 1. GetListParking — list all parkings with occupation data
# ---------------------------------------------------------------------------
def get_list_parking(language: str = "es") -> ET.Element:
    body = f"""<tem:GetListParking>
      <tem:language>{language}</tem:language>
    </tem:GetListParking>"""
    return soap_request(f"{NS_TEMPURI}iInfoParking/GetListParking", body)


def print_list_parking():
    print("=" * 80)
    print("LISTADO DE PARKINGS EN MADRID")
    print("=" * 80)

    root = get_list_parking()
    parkings = find_all(root, "lstParking")

    if not parkings:
        print("No se encontraron parkings.")
        return

    for p in parkings:
        pid = text(p, "id")
        name = text(p, "name")
        address = text(p, "address")
        lat = text(p, "latitude")
        lon = text(p, "longitude")
        family = text(p, "family")
        category = text(p, "category")
        state = text(p, "state")

        print(f"\n--- Parking ID: {pid} ---")
        print(f"  Nombre:    {name}")
        print(f"  Direccion: {address}")
        print(f"  Familia:   {family}")
        print(f"  Categoria: {category}")
        print(f"  Estado:    {state}")
        print(f"  Coords:    {lat}, {lon}")

        # Occupation data
        occupations = p.findall(f".//{{{NS_INFOPARKING}}}occupation")
        if occupations:
            print("  Ocupacion:")
            for occ in occupations:
                occ_name = text(occ, "name")
                occ_free = text(occ, "free")
                occ_code = text(occ, "code")
                occ_moment = text(occ, "moment")
                renewal = text(occ, "renewalIndex")
                print(f"    - {occ_name} (codigo: {occ_code}): {occ_free} libres"
                      f" | indice renovacion: {renewal}"
                      f" | momento: {occ_moment}")

    print(f"\nTotal parkings: {len(parkings)}")


# ---------------------------------------------------------------------------
# 2. GetDetailParking — detailed info for a specific parking
# ---------------------------------------------------------------------------
def get_detail_parking(parking_id: int, family: str = "300", language: str = "es") -> ET.Element:
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
    body = f"""<tem:GetDetailParking>
      <tem:parametersDetailParking>
        <inf:date>{now}</inf:date>
        <inf:family>{family}</inf:family>
        <inf:id>{parking_id}</inf:id>
        <inf:language>{language}</inf:language>
        <inf:publicData>true</inf:publicData>
      </tem:parametersDetailParking>
    </tem:GetDetailParking>"""
    return soap_request(f"{NS_TEMPURI}iInfoParking/GetDetailParking", body)


def print_detail_parking(parking_id: int, family: str = "300"):
    print(f"\n{'=' * 80}")
    print(f"DETALLE PARKING ID: {parking_id}")
    print("=" * 80)

    root = get_detail_parking(parking_id, family)
    details = find_all(root, "parkingDetails")

    if not details:
        print("No se encontraron detalles para este parking.")
        return

    for d in details:
        name = text(d, "name")
        schedule = text(d, "schedule")
        fam = text(d, "family")
        fam_code = text(d, "familyCode")

        print(f"  Nombre:      {name}")
        print(f"  Familia:     {fam} ({fam_code})")
        print(f"  Horario:     {schedule}")

        # General data
        gen = d.find(f"{{{NS_INFOPARKING}}}general")
        if gen is not None:
            print(f"  Direccion:   {text(gen, 'address')}")
            print(f"  Categoria:   {text(gen, 'category')} ({text(gen, 'categoryCode')})")
            print(f"  Tipo:        {text(gen, 'type')} ({text(gen, 'typeCode')})")
            print(f"  Estado:      {text(gen, 'state')}")
            print(f"  Coords:      {text(gen, 'latitude')}, {text(gen, 'longitude')}")

        # Occupation
        occupations = find_all(d, "occupation")
        if occupations:
            print("  Ocupacion:")
            for occ in occupations:
                occ_name = text(occ, "name")
                occ_free = text(occ, "free")
                occ_code = text(occ, "code")
                occ_moment = text(occ, "moment")
                renewal = text(occ, "renewalIndex")
                print(f"    - {occ_name} ({occ_code}): {occ_free} plazas libres"
                      f" | renovacion: {renewal} | momento: {occ_moment}")

        # Rates
        rates = find_all(d, "rates")
        if rates:
            print("  Tarifas:")
            for r in rates:
                desc = text(r, "description")
                rate_val = text(r, "rate")
                period = text(r, "periodPricing")
                sched_init = text(r, "scheduleInitial")
                sched_end = text(r, "scheduleEnd")
                min_start = text(r, "minutesStayInitation")
                min_end = text(r, "minutesStayEnd")
                print(f"    - {desc}: {rate_val} EUR/{period}"
                      f" | horario: {sched_init}-{sched_end}"
                      f" | estancia: {min_start}-{min_end} min")

        # Features
        features = find_all(d, "feature")
        if features:
            print("  Caracteristicas:")
            for f_ in features:
                fname = text(f_, "name")
                fcontent = text(f_, "content")
                print(f"    - {fname}: {fcontent}")

        # Access points
        accesses = find_all(d, "access")
        if accesses:
            print("  Accesos:")
            for a in accesses:
                aname = text(a, "name")
                aaddr = text(a, "address")
                print(f"    - {aname}: {aaddr}")


# ---------------------------------------------------------------------------
# 3. GetListFeatures — list parking feature types
# ---------------------------------------------------------------------------
def get_list_features(language: str = "es") -> ET.Element:
    body = f"""<tem:GetListFeatures>
      <tem:parametersListFeatures>
        <inf:language>{language}</inf:language>
        <inf:publicData>true</inf:publicData>
      </tem:parametersListFeatures>
    </tem:GetListFeatures>"""
    return soap_request(f"{NS_TEMPURI}iInfoParking/GetListFeatures", body)


def print_list_features():
    print(f"\n{'=' * 80}")
    print("TIPOS DE CARACTERISTICAS DE PARKINGS")
    print("=" * 80)

    root = get_list_features()
    features = find_all(root, "featureType")

    if not features:
        print("No se encontraron tipos de caracteristicas.")
        return

    for ft in features:
        name = text(ft, "name")
        name_code = text(ft, "nameCode")
        desc = text(ft, "description")
        name_field = text(ft, "nameFieldTranslated")
        print(f"  - {name} ({name_code}): {desc} [{name_field}]")

    print(f"\nTotal: {len(features)}")


# ---------------------------------------------------------------------------
# 4. GetListStreetPoisParking — search parkings by street name
# ---------------------------------------------------------------------------
def get_list_street_pois_parking(address: str, language: str = "es") -> ET.Element:
    body = f"""<tem:GetListStreetPoisParking>
      <tem:address>{address}</tem:address>
      <tem:language>{language}</tem:language>
    </tem:GetListStreetPoisParking>"""
    return soap_request(f"{NS_TEMPURI}iInfoParking/GetListStreetPoisParking", body)


def print_street_pois(address: str):
    print(f"\n{'=' * 80}")
    print(f"PARKINGS CERCA DE: {address}")
    print("=" * 80)

    root = get_list_street_pois_parking(address)
    pois = find_all(root, "PoisParking")

    if not pois:
        print("No se encontraron parkings para esa direccion.")
        return

    for poi in pois:
        pid = text(poi, "id")
        name = text(poi, "name")
        addr = text(poi, "address")
        addr_num = text(poi, "addressNumber")
        family = text(poi, "family")
        category = text(poi, "category")
        lat = text(poi, "latitude")
        lon = text(poi, "longitude")
        print(f"\n  Parking ID: {pid}")
        print(f"    Nombre:    {name}")
        print(f"    Direccion: {addr} {addr_num}")
        print(f"    Familia:   {family}")
        print(f"    Categoria: {category}")
        print(f"    Coords:    {lat}, {lon}")

    print(f"\nTotal: {len(pois)}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("Consultando API SOAP de Parkings de Madrid...\n")

    # 1. List all parkings
    print_list_parking()

    # 2. List feature types
    print_list_features()

    # 3. Search parkings near a street
    print_street_pois("Gran Via")

    # 4. Get detail for the first parking found (if any)
    #    We re-fetch the list to grab the first ID
    root = get_list_parking()
    parkings = find_all(root, "lstParking")
    if parkings:
        first_id = text(parkings[0], "id")
        first_family_code = text(parkings[0], "familyCode")
        if first_id:
            print_detail_parking(int(first_id), first_family_code or "300")

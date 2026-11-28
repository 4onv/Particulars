"""Builds the mini synthetic test vault (same planted issues as the mock
vault, content is regex-relevant so MockLLM behaves identically in tests)."""
from __future__ import annotations

from pathlib import Path

FILES: dict[str, str] = {
"03_Purchasing/AP/vendor_master.csv": """vendor_id,vendor_code,vendor_name,address1,city,prov_state,postal,country,phone,email,currency,terms,tax_reg,status,created
V0201,MV,"Les Metaux Viger (Exemple) Inc.","2100, rue des Toliers",Saint-Jean-sur-Richelieu,QC,J3B 9Z9,CA,450-555-0231,facturation@metauxviger.example,CAD,Net 30,,Active,2024-06-14
V0202,NL,Northline Steel Service (Example) Inc.,88 Wharf Road,Hamilton,ON,L8L 9Z9,CA,905-555-0222,ap@northline.example,CAD,Net 30,,Active,2022-09-02
V0203,BA,"Boltamer Fasteners (Example) LLC",4020 Foundry Parkway,Dayton,OH,45404,US,937-555-0233,sales@boltamer.example,USD,Net 15,,Active,2025-02-11
V0204,PC,Pacifica Components (Example) Ltd.,Unit 7 Meridian Business Park,,,,,604-555-0244,orders@pacificacomp.example,CAD,Net 30,,Active,2026-04-19
V0205,KP,Kitchener Powder Coating (Example) Ltd.,45 Ore Court,Kitchener,ON,N2C 9Z9,CA,519-555-0255,office@kpc.example,CAD,Net 15,,Active,2021-03-19
V0206,WC,"WeldCo Supplies (Example)",12 Industrial Road,Kitchener,ON,N2E 9Z9,CA,519-555-0266,sales@weldco.example,CAD,COD,,Active,2019-08-30

# ERP vendor export; MOCK fixture data
""",
"03_Purchasing/AP/ap_register.csv": """invoice_no,vendor_code,vendor_name,date,currency,amount,status,notes
NL-26-1107,V0202,Northline Steel Service (Example) Inc.,2026-02-26,CAD,5136.00,Paid,
MV-26-0231,V0201,"Les Metaux Viger (Exemple) Inc.",2026-03-14,CAD,4416.00,Paid,
BA-26-0582,V0203,"Boltamer Fasteners (Example) LLC",2026-03-05,USD,675.00,Paid,
PC-26-0091,V0204,Pacifica Components (Example) Ltd.,2026-03-21,CAD,5000.00,Paid,
KP-26-0214,V0205,Kitchener Powder Coating (Example) Ltd.,2026-02-08,CAD,2100.00,Paid,no document on file
WC-26-0077,V0206,"WeldCo Supplies (Example)",2026-01-30,CAD,185.00,Paid,no document on file

# AP register export
""",
"03_Purchasing/Northline/inv_NL-26-1107.txt": """
NORTHLINE STEEL SERVICE (EXAMPLE) INC.
88 Wharf Road, Hamilton, Ontario

Invoice No: NL-26-1107                        Date: 2026-02-26
Bill to: Bramhaven Precision (Example) Inc., Brantford, Ontario
Your PO: PO-26-0211

40 SH      Hot rolled sheet 4.76mm 44W          $128.40         $5,136.00
Heat No: 552301 (mill test report attached)

Country of origin: Canada
Rolled and processed at our Hamilton facility.

Terms: Net 30. Currency: CAD. Total: $5,136.00
""",
"03_Purchasing/Northline/inv_NL-26-1107 (copy).txt": None,  # byte-duplicate, filled by builder
"03_Purchasing/Northline/mtr_heat_552301.txt": """
MILL TEST REPORT - EN 10204 TYPE 3.1
Northline Steel Service (Example) Inc., Hamilton, Ontario

Report No: NL-MTR-26-0093          Date: 2026-02-26          Heat No: 552301
Invoice ref: NL-26-1107
Product: Hot-rolled steel sheet 4.76 mm, CSA G40.21-44W

STEEL ORIGIN:
Melted and poured at: Gary, Indiana, USA
Hot-rolled at: Hamilton, Ontario, Canada
Country of origin (per mill certificate): USA
""",
"03_Purchasing/Northline/inv_NL-25-0416.txt": """
NORTHLINE STEEL SERVICE (EXAMPLE) INC.
Invoice No: NL-25-0416                        Date: 2025-01-22
40 SH      Hot rolled sheet 4.76mm 44W          $119.30         $4,772.00
Country of origin: Canada
Terms: Net 30. Currency: CAD. Total: $4,772.00
""",
"03_Purchasing/LesMetauxViger_FR/facture_MV-26-0231.txt": """
FACTURE / INVOICE
Les Metaux Viger (Exemple) Inc.
2100, rue des Toliers, Saint-Jean-sur-Richelieu (Quebec) J3B 9Z9

Facture no MV-26-0231                              Date : 2026-03-14
Client : Bramhaven Precision (Example) Inc., Brantford (Ontario)
Votre commande : PO-26-0207

Plaque aluminium 6061-T6 6,35 mm       24      184,00 $ CAD       4 416,00 $ CAD

Pays d'origine : Canada
Matiere premiere : aluminium fondu et coule a Shawinigan (Quebec)
Paiement : Net 30 jours - Devise : CAD
Total : 4 416,00 $ CAD. Merci de votre confiance.
""",
"03_Purchasing/LesMetauxViger_FR/certificat_usine_L-26-0119.txt": """
CERTIFICAT D'USINE - EN 10204 TYPE 3.1
Les Metaux Viger (Exemple) Inc., Saint-Jean-sur-Richelieu (Quebec)

Certificat no L-26-0119                  Date d'emission : 2026-03-14
Facture ref. : MV-26-0231
Client : Bramhaven Precision (Example) Inc., Brantford (Ontario)

Materiau : Plaque d'aluminium 6061-T6
Quantite : 24 plaques - Norme : ASTM B209

Origine : aluminium fondu et coule a Shawinigan (Quebec), Canada
Pays d'origine : Canada
""",
"03_Purchasing/LesMetauxViger_FR/facture_scan_OCR.txt": """
[SCANNED COPY - OCR TEXT, PAGE SKEW, DEGRADED READ QUALITY]
FACTURE / INVOICE
Les Metaux Viger (Exemple) Inc.
Facture n0 MV-26-023l                              Date : 2O26-O3-l4
Client : Bramhaven PrecisiOn WOrks (Example) Inc., BrantfOrd (OntariO)
P1ace a1uminium 6O6l-T6 6,35 mm      24      184,OO $ CAD     4 4l6,OO $ CAD
Pays d'0rigine : Can ada
T0tal : 4 4l6,OO $ CAD
""",
"03_Purchasing/Boltamer/inv_BA-26-0582.txt": """
BOLTAMER FASTENERS (EXAMPLE) LLC
4020 Foundry Parkway, Dayton, Ohio 45404, USA

Invoice No: BA-26-0582                        Date: 2026-03-05
Ship to: Bramhaven Precision (Example) Inc., Brantford, ON, Canada
Your PO: PO-26-0299

100 KITS     M10x40 hex bolt + nut, black oxide    $6.75         $675.00

Country of origin: U.S.A.
Product of U.S.A. FOB Dayton, Ohio.
Terms: Net 15. Currency: USD. Total: $675.00 USD
""",
"03_Purchasing/Pacifica/inv_PC-26-0091.txt": """
PACIFICA COMPONENTS (EXAMPLE) LTD. - DISTRIBUTION
Unit 7 Meridian Business Park

Invoice No: PC-26-0091                        Date: 2026-03-21
Re: Your PO-26-0304

2,000 EA     Rubber isolator pad 40A durometer              $2.50         $5,000.00

Country of origin: see Attachment A-1 (country of origin declaration)
Note: goods shipped from regional fulfilment warehouse.

Terms: Net 30. Currency: CAD. Total: $5,000.00
""",
"04_Engineering/BOMs/erp_bom_BRK-2200_RevA_old.csv": """parent_item,parent_desc,parent_rev,seq,component_item,component_desc,qty_per,uom,std_cost,ext_std_cost,vendor_code,make_buy,eff_date,last_updated,updated_by
BRK-2200,STANCHION MOUNT BRACKET ASSY,A,10,RM-ALU-6061-63,PLATE 6061-T6 6.35MM BLANK,0.100,SH,169.0000,16.9000,V0215,B,2024-11-04,2024-11-04,DPRATT
BRK-2200,STANCHION MOUNT BRACKET ASSY,A,20,RM-STL-HR-476,HOT ROLLED SHEET 4.76MM 44W,0.250,SH,119.3000,29.8300,V0212,B,2024-11-04,2024-11-04,DPRATT
BRK-2200,STANCHION MOUNT BRACKET ASSY,A,30,HW-FST-KIT-M10,FASTENER KIT M10X40 + NUT,1.000,SET,5.9000,5.9000,V0211,B,2024-11-04,2024-11-04,DPRATT
BRK-2200,STANCHION MOUNT BRACKET ASSY,A,40,SV-PWD-COAT,POWDER COAT BLACK (OUTSOURCED),1.000,EA,3.9000,3.9000,V0205,B,2024-11-04,2024-11-04,DPRATT
BRK-2200,STANCHION MOUNT BRACKET ASSY,A,50,CN-WIRE-ER70,MIG WIRE ER70S-6,0.050,KG,42.0000,2.1000,V0206,B,2024-11-04,2024-11-04,DPRATT
""",
"04_Engineering/BOMs/erp_bom_BRK-2200_RevC.csv": """parent_item,parent_desc,parent_rev,seq,component_item,component_desc,qty_per,uom,std_cost,ext_std_cost,vendor_code,make_buy,eff_date,last_updated,updated_by
BRK-2200,STANCHION MOUNT BRACKET ASSY,C,10,RM-ALU-6061-63,PLATE 6061-T6 6.35MM BLANK,0.100,SH,184.0000,18.4000,V0201,B,2026-01-15,2026-01-15,MDIAZ
BRK-2200,STANCHION MOUNT BRACKET ASSY,C,20,RM-STL-HR-476,HOT ROLLED SHEET 4.76MM 44W,0.250,SH,128.4000,32.1000,V0202,B,2026-01-15,2026-01-15,MDIAZ
BRK-2200,STANCHION MOUNT BRACKET ASSY,C,30,HW-FST-KIT-M10,FASTENER KIT M10X40 + NUT,1.000,SET,6.7500,6.7500,V0203,B,2026-01-15,2026-01-15,MDIAZ
BRK-2200,STANCHION MOUNT BRACKET ASSY,C,40,SV-PWD-COAT,POWDER COAT BLACK (OUTSOURCED),1.000,EA,4.2000,4.2000,V0205,B,2026-01-15,2026-01-15,MDIAZ
BRK-2200,STANCHION MOUNT BRACKET ASSY,C,50,PC-ISOPAD-40A,RUBBER ISOLATOR PAD 40A DUROMETER,2.000,EA,2.5000,5.0000,V0204,B,2026-01-15,2026-01-15,MDIAZ
BRK-2200,STANCHION MOUNT BRACKET ASSY,C,60,CN-WIRE-ER70,MIG WIRE ER70S-6,0.050,KG,37.0000,1.8500,V0206,B,2026-01-15,2026-01-15,MDIAZ
""",
"04_Engineering/Costing/costsheet_BRK-2200.csv": """item,amount,currency,notes
direct_materials_cad_lines,61.55,CAD,alu 18.40 + steel 32.10 + coating 4.20 + pads 5.00 + wire 1.85 (per BRK-2200 unit, BOM rev C)
fastener_kit,6.75,USD,invoice BA-26-0582
direct_labour,38.75,CAD,per unit
manufacturing_overhead,12.30,CAD,standard rate 2026
inbound_freight,3.10,CAD,per unit
total_cost_per_unit,115.70,CAD,plus 6.75 USD fastener line (FX rate not on file)
selling_price_per_unit,142.50,CAD,effective 2026-01-01
""",
"05_Trade/origin_tracker_DRAFT.csv": """component,description,supplier,country_of_origin,evidence_source,confidence,notes
RM-ALU-6061-63,Plate 6061-T6,Les Metaux Viger,CA,Facture MV-26-0231,high,
RM-STL-HR-476,HR sheet 44W,Northline Steel,CA,Invoice NL-26-1107,high,per supplier invoice
HW-FST-KIT-M10,Fastener kit,Boltamer,CA?,invoice BA-26-0582,low,verify - ships from a warehouse somewhere?
SV-PWD-COAT,Coating service,Kitchener Powder Coating,CA,,high,Canadian vendor
PC-ISOPAD-40A,Isolator pad,Pacifica Components,US?,,low,couldn't locate A-1; asked twice
CN-WIRE-ER70,MIG wire,WeldCo Supplies,CA,,medium,assumed

# DRAFT origin tracker - maintained by M. Diaz - UNVERIFIED - for review only
""",
"01_Company/profile_2026.txt": """
BRAMHAVEN PRECISION (EXAMPLE) INC. - COMPANY PROFILE 2026

WHY BRAMHAVEN:

* Built 100% Canadian-made. Every Bramhaven bracket - steel, aluminum,
  hardware and finish - is made from Canadian materials in our plant.
* ISO 9001:2015 certified quality management system.
* All input materials sourced from Canadian suppliers.
""",
"01_Company/Prequal_Certs/iso9001_cert.txt": """
CERTIFICATE OF REGISTRATION - QUALITY MANAGEMENT SYSTEM
QMS Certifications Inc. (Example), Toronto, Ontario

Certificate No.: QMS-CA-2022-3391

This is to certify that Bramhaven Precision (Example) Inc., Brantford, Ontario
complies with ISO 9001:2015 for the scope: precision machining and fabrication
of metal brackets and welded assemblies.

Issue date: 2022-08-10          Expiry date: 2025-08-09
""",
"03_Purchasing/emails/internal_pads.eml.txt": """From: marcus.diaz@bramhaven.example
To: purchasing@bramhaven.example
Subject: where do the Pacifica pads actually come from?
Date: Wed, 30 Sep 2026 14:02:11 -0400

Team,

Following up on the isolator pads (BOM line PC-ISOPAD-40A). We switched to
Pacifica Components in the spring. I have asked Pacifica twice for origin
papers - their invoice just says "see Attachment A-1", which nobody can find.
So I honestly don't know if these are US or overseas product.

Also - our company profile says "100% Canadian-made". That used to be true
when we bought domestic fasteners, but we have been on Boltamer (Ohio) since
last year. Is that claim still accurate?

- Marcus
""",
"99_Misc/fantasy_hockey_pool.txt": """
Bramhaven Fantasy Pool - draft sheet
Marcus: McDavid, Draisaitl, Hedman
Leader after week 3: Marcus (114 pts)
""",
"99_Misc/hr_contacts_DO_NOT_SHARE.csv": """name,position,phone,personal_email
D. Pratt,Plant supervisor,519-555-0311,dpratt.personal@example.example
M. Diaz,Purchasing,519-555-0312,mdiaz.personal@example.example

# HR contact export - DO NOT SHARE
""",
"99_Misc/invoice_copy_stale.txt": None,
}


def build_vault(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in FILES.items():
        if content is None:
            continue
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    orig = root / "03_Purchasing/Northline/inv_NL-26-1107.txt"
    copy = root / "03_Purchasing/Northline/inv_NL-26-1107 (copy).txt"
    copy.write_text(orig.read_text(encoding="utf-8"), encoding="utf-8")
    return root

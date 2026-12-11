import io
import zipfile

from backend.app.services.threemf_parser import parse_3mf_bytes, parse_slice_info_xml


SAMPLE_SLICE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="index" value="1"/>
    <filament id="1" type="PLA" color="#FFFFFF" used_m="16.25" used_g="48.20" tray_info_idx="GFA00"/>
    <filament id="2" type="PETG-HF" color="#F97316" used_m="4.10" used_g="12.40" tray_info_idx="GFG02"/>
    <filament id="3" type="PLA" color="#000000" used_m="0.0" used_g="0.0"/>
  </plate>
  <plate>
    <metadata key="index" value="2"/>
    <filament id="1" type="ABS" color="#111111" used_m="10.0" used_g="25.0"/>
  </plate>
</config>
"""


def test_parse_slice_info_xml_plate_1():
    filaments = parse_slice_info_xml(SAMPLE_SLICE_XML, plate_index=1)
    assert len(filaments) == 2
    assert filaments[0].virtual_id == 1
    assert filaments[0].material == "PLA"
    assert filaments[0].color_hex == "#FFFFFF"
    assert filaments[0].used_grams == 48.2
    assert filaments[0].used_mm == 16250.0
    assert filaments[1].virtual_id == 2
    assert filaments[1].used_grams == 12.4


def test_parse_slice_info_xml_plate_2():
    filaments = parse_slice_info_xml(SAMPLE_SLICE_XML, plate_index=2)
    assert len(filaments) == 1
    assert filaments[0].material == "ABS"
    assert filaments[0].used_grams == 25.0


def test_parse_3mf_zip_with_thumbnail():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Metadata/slice_info.config", SAMPLE_SLICE_XML)
        zf.writestr("Metadata/plate_1.png", b"\x89PNG\r\n\x1a\nFAKEPNG")

    meta = parse_3mf_bytes(buf.getvalue(), filename="Gridfinity.3mf", plate_index=1)
    assert meta.filename == "Gridfinity.3mf"
    assert len(meta.filaments) == 2
    assert meta.total_grams == 60.6
    assert meta.thumbnail_base64.startswith("data:image/png;base64,")

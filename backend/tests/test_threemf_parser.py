import io
import zipfile

from backend.app.services.threemf_parser import (
    parse_3mf_bytes,
    parse_gcode_layer_fractions,
    parse_slice_info_xml,
)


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


def test_parse_gcode_layer_fractions_and_3mf_integration():
    gcode = """
M83 ; relative extrusion
M620 S0A
T0
; layer num/total_layer_count: 1/4
G1 X10 Y10 E10.0
G1 E-0.8 ; retract
G1 X20 Y20
G1 E0.8 ; unretract
G1 X30 Y30 E10.0
; layer num/total_layer_count: 2/4
G1 X40 Y40 E20.0
; layer num/total_layer_count: 3/4
M620 S1A
T1
G1 X50 Y50 E10.0
; layer num/total_layer_count: 4/4
G1 X60 Y60 E30.0
"""
    fractions = parse_gcode_layer_fractions(gcode.splitlines())
    # Filament 1 (T0): 20mm on L1, +20mm on L2 (40mm total) -> 0.5 at L1, 1.0 at L2..L4
    assert fractions[1] == [0.0, 0.5, 1.0, 1.0, 1.0]
    # Filament 2 (T1): 0mm on L1..L2, 10mm on L3, +30mm on L4 (40mm total) -> 0.0, 0.0, 0.0, 0.25, 1.0
    assert fractions[2] == [0.0, 0.0, 0.0, 0.25, 1.0]

    # Verify parse_3mf_bytes automatically parses Metadata/plate_1.gcode
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Metadata/slice_info.config", SAMPLE_SLICE_XML)
        zf.writestr("Metadata/plate_1.gcode", gcode.encode("utf-8"))

    meta = parse_3mf_bytes(buf.getvalue(), filename="Multicolor.3mf", plate_index=1)
    assert meta.per_layer_fractions[1] == [0.0, 0.5, 1.0, 1.0, 1.0]
    assert meta.per_layer_fractions[2] == [0.0, 0.0, 0.0, 0.25, 1.0]

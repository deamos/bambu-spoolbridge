import base64
import ftplib
import io
import logging
import re
import ssl
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .spoolman import normalize_hex_color

logger = logging.getLogger(__name__)


@dataclass
class SliceFilamentUsage:
    virtual_id: int
    material: str
    color_hex: str
    used_grams: float
    used_mm: float
    tray_info_idx: str = ""
    global_tray_id: Optional[int] = None
    ams_id: Optional[int] = None
    slot_id: Optional[int] = None


@dataclass
class ThreeMFMetadata:
    filename: str
    filaments: list[SliceFilamentUsage] = field(default_factory=list)
    thumbnail_base64: str = ""
    total_grams: float = 0.0
    total_mm: float = 0.0
    # Maps 1-based virtual filament id -> cumulative usage fraction [0.0..1.0] indexed by layer_num (0..N)
    per_layer_fractions: dict[int, list[float]] = field(default_factory=dict)


_LAYER_NUM_RE = re.compile(r"^;\s*layer num/total_layer_count:\s*(\d+)", re.IGNORECASE)
_CURA_LAYER_RE = re.compile(r"^;\s*LAYER:(\d+)", re.IGNORECASE)
_M620_RE = re.compile(r"^M620\s+S(\d+)", re.IGNORECASE)
_TOOL_RE = re.compile(r"^T(\d+)(?:\s|$)")
_E_PARAM_RE = re.compile(r"\bE([-+]?\d*\.?\d+)")


def parse_gcode_layer_fractions(lines: Iterable[str]) -> dict[int, list[float]]:
    """
    Scan Bambu Studio / Orca Slicer G-code lines and return per-filament cumulative
    usage fractions indexed by 1-based layer number:
        {virtual_filament_id: [0.0, frac_layer_1, frac_layer_2, ..., 1.0]}
    Returns an empty dict if no extrusion or layers are detected.
    """
    current_layer = 0
    saw_explicit_layer = False
    current_fid = 1
    relative_e = True  # Bambu Studio / Orca Slicer default (M83)
    last_abs_e = 0.0

    cumulative_e: dict[int, float] = {}
    layer_snapshots: dict[int, dict[int, float]] = {}

    def _snapshot(layer_idx: int) -> None:
        if layer_idx <= 0:
            return
        layer_snapshots[layer_idx] = {fid: max(0.0, val) for fid, val in cumulative_e.items()}

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith(";"):
            m_layer = _LAYER_NUM_RE.match(line)
            if m_layer:
                new_layer = int(m_layer.group(1))
                if new_layer != current_layer:
                    if current_layer > 0:
                        _snapshot(current_layer)
                    current_layer = new_layer
                saw_explicit_layer = True
                continue

            if line.startswith("; CHANGE_LAYER") and not saw_explicit_layer:
                if current_layer > 0:
                    _snapshot(current_layer)
                current_layer += 1
                continue

            m_cura = _CURA_LAYER_RE.match(line)
            if m_cura and not saw_explicit_layer:
                new_layer = int(m_cura.group(1)) + 1
                if new_layer != current_layer:
                    if current_layer > 0:
                        _snapshot(current_layer)
                    current_layer = new_layer
                continue

            continue

        # Strip inline comment
        semi = line.find(";")
        if semi != -1:
            line = line[:semi].strip()
            if not line:
                continue

        # Extrusion mode switches
        if line.startswith("M83"):
            relative_e = True
            continue
        if line.startswith("M82"):
            relative_e = False
            continue
        if line.startswith("G92"):
            m_e = _E_PARAM_RE.search(line)
            if m_e:
                try:
                    last_abs_e = float(m_e.group(1))
                except ValueError:
                    pass
            continue

        # Filament / tool changes
        if line.startswith("M620"):
            m_620 = _M620_RE.match(line)
            if m_620:
                idx = int(m_620.group(1))
                if 0 <= idx < 64:
                    current_fid = idx + 1
            continue

        if line.startswith("T") and len(line) >= 2 and line[1].isdigit():
            m_t = _TOOL_RE.match(line)
            if m_t:
                idx = int(m_t.group(1))
                if 0 <= idx < 64:
                    current_fid = idx + 1
            continue

        # Extrusion moves (G0/G1/G2/G3 with E parameter)
        if line[0] == "G" and len(line) >= 3 and line[1] in ("0", "1", "2", "3") and "E" in line:
            m_e = _E_PARAM_RE.search(line)
            if not m_e:
                continue
            try:
                e_val = float(m_e.group(1))
            except ValueError:
                continue
            if relative_e:
                delta = e_val
            else:
                delta = e_val - last_abs_e
                last_abs_e = e_val
            cumulative_e[current_fid] = cumulative_e.get(current_fid, 0.0) + delta

    if current_layer > 0:
        _snapshot(current_layer)

    if not layer_snapshots or not cumulative_e:
        return {}

    max_layer = max(layer_snapshots.keys())
    all_fids = [fid for fid, total in cumulative_e.items() if total > 0.0]
    if not all_fids or max_layer <= 0:
        return {}

    fractions: dict[int, list[float]] = {}
    for fid in all_fids:
        final_total = max(0.0, cumulative_e.get(fid, 0.0))
        if final_total <= 0.0:
            continue
        curve = [0.0] * (max_layer + 1)
        last_val = 0.0
        for layer_idx in range(1, max_layer + 1):
            snap = layer_snapshots.get(layer_idx)
            if snap is not None and fid in snap:
                last_val = snap[fid]
            curve[layer_idx] = round(max(0.0, min(1.0, last_val / final_total)), 5)
        curve[max_layer] = 1.0
        fractions[fid] = curve

    return fractions


class ImplicitTLSFTPS(ftplib.FTP_TLS):
    """
    Implicit FTPS client (port 990) with TLS session reuse required by Bambu Lab printers.
    """

    def __init__(self, *args, **kwargs):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        kwargs["context"] = ctx
        super().__init__(*args, **kwargs)

    def connect(self, host: str = "", port: int = 990, timeout: float = 15.0, source_address=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock = self._create_socket(timeout, source_address)
        self.af = self.sock.family
        self.sock = self.context.wrap_socket(self.sock, server_hostname=self.host)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=self.sock.session,  # Reuse control-channel TLS session
            )
        return conn, size


def parse_slice_info_xml(xml_bytes: bytes, plate_index: Optional[int] = None) -> list[SliceFilamentUsage]:
    """Parse Bambu Studio / Orca Slicer `Metadata/slice_info.config` XML for filament weights and lengths."""
    root = ET.fromstring(xml_bytes)
    plates = root.findall(".//plate")
    selected_plate = None

    if plates:
        if plate_index is not None:
            for plate in plates:
                for meta in plate.findall("metadata"):
                    if meta.attrib.get("key") == "index" and str(meta.attrib.get("value")) == str(plate_index):
                        selected_plate = plate
                        break
                if selected_plate is not None:
                    break
        if selected_plate is None:
            selected_plate = plates[0]
        filament_nodes = selected_plate.findall("filament")
    else:
        filament_nodes = root.findall(".//filament")

    usages: list[SliceFilamentUsage] = []
    for idx, node in enumerate(filament_nodes):
        raw_id = node.attrib.get("id")
        try:
            virtual_id = int(raw_id) if raw_id is not None else idx + 1
        except ValueError:
            virtual_id = idx + 1

        used_g = float(node.attrib.get("used_g") or 0.0)
        # Bambu Studio stores `used_m` in meters; convert to mm for uniform length math
        used_m = float(node.attrib.get("used_m") or 0.0)
        used_mm = round(used_m * 1000.0, 2)

        if used_g <= 0 and used_mm <= 0:
            continue

        usages.append(
            SliceFilamentUsage(
                virtual_id=virtual_id,
                material=node.attrib.get("type") or "PLA",
                color_hex=normalize_hex_color(node.attrib.get("color")),
                used_grams=round(used_g, 3),
                used_mm=used_mm,
                tray_info_idx=node.attrib.get("tray_info_idx") or "",
            )
        )
    return usages


def parse_3mf_bytes(data: bytes, filename: str = "model.3mf", plate_index: Optional[int] = None) -> ThreeMFMetadata:
    """Extract per-filament usage and plate preview PNG from a Bambu `.3mf` ZIP archive."""
    meta = ThreeMFMetadata(filename=filename)
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        names = zf.namelist()
        if "Metadata/slice_info.config" in names:
            xml_bytes = zf.read("Metadata/slice_info.config")
            meta.filaments = parse_slice_info_xml(xml_bytes, plate_index=plate_index)
            meta.total_grams = round(sum(f.used_grams for f in meta.filaments), 3)
            meta.total_mm = round(sum(f.used_mm for f in meta.filaments), 2)

        # Pick best plate thumbnail PNG if available
        thumb_candidates = []
        if plate_index is not None:
            thumb_candidates.append(f"Metadata/plate_{plate_index}.png")
        thumb_candidates.extend(
            [
                "Metadata/plate_1.png",
                "Metadata/thumbnail.png",
            ]
        )
        for name in names:
            if name.startswith("Metadata/plate_") and name.endswith(".png") and "small" not in name and "no_light" not in name:
                if name not in thumb_candidates:
                    thumb_candidates.append(name)

        for candidate in thumb_candidates:
            if candidate in names:
                png_bytes = zf.read(candidate)
                meta.thumbnail_base64 = f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}"
                break

        # Parse plate G-code for exact per-layer cumulative filament curves
        gcode_candidates = []
        if plate_index is not None:
            gcode_candidates.append(f"Metadata/plate_{plate_index}.gcode")
        gcode_candidates.append("Metadata/plate_1.gcode")
        for name in names:
            if name.startswith("Metadata/plate_") and name.endswith(".gcode") and name not in gcode_candidates:
                gcode_candidates.append(name)

        for candidate in gcode_candidates:
            if candidate in names:
                try:
                    with zf.open(candidate, "r") as gcode_stream:
                        text_stream = io.TextIOWrapper(gcode_stream, encoding="utf-8", errors="ignore")
                        meta.per_layer_fractions = parse_gcode_layer_fractions(text_stream)
                except Exception as exc:
                    logger.warning("Failed to parse G-code %s for per-layer tracking: %s", candidate, exc)
                break

    return meta


def fetch_3mf_from_printer(
    ip_address: str,
    access_code: str,
    remote_filename: str,
    plate_index: Optional[int] = None,
    timeout: float = 15.0,
) -> Optional[ThreeMFMetadata]:
    """Download the active `.3mf` file from a Bambu printer via local implicit FTPS (:990) and parse it."""
    if not remote_filename:
        return None

    clean_name = remote_filename.lstrip("/")
    candidate_paths = [
        f"/{clean_name}",
        f"/cache/{clean_name}",
        f"/model/{clean_name}",
    ]
    if not clean_name.endswith(".3mf") and ".gcode.3mf" not in clean_name:
        candidate_paths.append(f"/cache/{clean_name}.3mf")

    ftps = ImplicitTLSFTPS()
    try:
        ftps.connect(host=ip_address, port=990, timeout=timeout)
        ftps.login(user="bblp", passwd=access_code)
        ftps.prot_p()

        for path in candidate_paths:
            buf = io.BytesIO()
            try:
                ftps.retrbinary(f"RETR {path}", buf.write)
                raw = buf.getvalue()
                if raw:
                    return parse_3mf_bytes(raw, filename=clean_name, plate_index=plate_index)
            except ftplib.error_perm:
                continue
        logger.info("3MF file %s not found on printer %s FTPS", remote_filename, ip_address)
        return None
    except Exception as exc:
        logger.warning("FTPS fetch failed for %s on %s: %s", remote_filename, ip_address, exc)
        return None
    finally:
        try:
            ftps.quit()
        except Exception:
            pass

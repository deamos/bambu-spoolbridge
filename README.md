# Bambu SpoolBridge (`Bambu Lab × Spoolman`)

A modern, self-hosted, Dockerized filament monitor and inventory bridge connecting **Bambu Lab 3D printers** (X1, P1, A1, H2, and H3 series) with **Spoolman**.

## Key Features

- **Dynamic Multi-AMS Support (1 to 24+ Spools):** Auto-discovers any combination of connected **AMS**, **AMS Lite**, **AMS 2 Pro** (4-slot), **AMS HT** (1-slot dryer), and **External Spool (`vt_tray`)** units via local MQTT with zero hardcoded 4-slot limits. Switch between **Grouped by AMS** and **Compact Grid** views.
- **LAN Mode & Bambu Cloud Support:** Connect via local LAN MQTT (`:8883`) + FTPS (`:990`) **or** sign in to your **Bambu Cloud** account (Global or China, with email verification / 2FA support) to auto-discover bound printers, stream real-time Cloud MQTT telemetry, and fetch cloud print task weights & thumbnails without enabling LAN-Only mode.
- **4-Layer Spool Swap Protection:**
  1. **Official Bambu RFID (`tray_uuid`) Auto-Link:** Automatically saves `bambu_tray_uuid` into Spoolman extra fields so official rolls are recognized instantly in any AMS slot—and unlinks the old spool if an unknown tag is inserted.
  2. **Non-RFID / Third-Party Swap Detection:** Monitors `tray_exist_bits` physical remove/reinsert transitions, material/color changes, and remaining-weight jumps, surfacing a **Smart Match** modal ranked by material + CIE Lab color similarity.
  3. **Mid-Print AMS Auto-Refill Splitting:** Detects `tray_now` failover to a backup spool mid-print and splits filament deductions accurately across both Spoolman spools.
  4. **Retroactive Print History Reassignment:** Click **Reassign / Adjust** on any job in Print History to refund the wrongly mapped spool (`PATCH used_weight`), optionally recalculate grams from extruded length using the correct spool's density, charge the right spool (`PUT /use`) with automatic rollback safety, and optionally update the live AMS slot.

---

## Screenshots

### Dashboard & Live Multi-Spool Tracking
![Dashboard showing dynamically discovered AMS slots and active multi-spool print job](docs/screenshots/dashboard.png)

### Print History & Usage Ledger
![Print History showing tracked jobs, per-filament Spoolman deductions, and Reassign/Adjust controls](docs/screenshots/print-history.png)

### Spoolman Inventory with Mounted Indicators
![Spoolman Inventory showing active spools, remaining weights, and mounted AMS slot badges](docs/screenshots/spoolman-inventory.png)

### Add Printer (LAN Mode & Bambu Cloud Auto-Discovery)
<p align="center">
  <img src="docs/screenshots/add-printer-cloud.png" alt="Add Bambu Lab Printer modal with LAN Mode and Bambu Cloud auto-discovery" width="460" />
</p>

---

## Quick Start with Docker

```bash
docker compose up -d --build
```

Then open **http://localhost:8080**:
1. Go to **Settings** and enter your Spoolman URL (e.g., `http://192.168.1.100:7912`).
2. Click **+ Add Printer** and enter your Bambu printer's LAN IP, Serial Number, and 8-character LAN Access Code (found under *Settings → Network* on the printer touchscreen).
3. Want to preview the dynamic multi-AMS UI immediately? Click **Load 10-Spool Demo** on the Dashboard to inspect a simulated 2× AMS 2 Pro + AMS HT + External Spool setup.

---

## Local Development

### Backend (Python 3.12+)
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

### Frontend (Node 20+)
```bash
cd frontend
npm install
npm run dev
```

### Running Tests
```bash
pytest backend/tests
```

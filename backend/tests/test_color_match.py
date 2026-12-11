from backend.app.services.color_match import color_similarity_percent, rank_spool_recommendations


def test_color_similarity_exact_and_distant():
    assert color_similarity_percent("#F97316", "#F97316") == 100.0
    close = color_similarity_percent("#F97316", "#FB7B1E")
    far = color_similarity_percent("#F97316", "#0000FF")
    assert close > 90.0
    assert far < 40.0


def test_rank_recommendations_rfid_and_color_material():
    spools = [
        {
            "id": 10,
            "remaining_weight": 500.0,
            "initial_weight": 1000.0,
            "filament": {"name": "Blue PLA", "material": "PLA", "color_hex": "2563EB", "density": 1.24, "diameter": 1.75},
            "extra": {},
        },
        {
            "id": 27,
            "remaining_weight": 985.0,
            "initial_weight": 1000.0,
            "filament": {"name": "Orange PETG-HF", "material": "PETG-HF", "color_hex": "F97316", "density": 1.27, "diameter": 1.75, "vendor": {"name": "Bambu Lab"}},
            "extra": {"bambu_tray_uuid": '"4F8A9C2D1100000000000000000092C1"'},
        },
        {
            "id": 34,
            "remaining_weight": 640.0,
            "initial_weight": 1000.0,
            "filament": {"name": "Prusa Orange PETG", "material": "PETG", "color_hex": "F97418", "density": 1.27, "diameter": 1.75, "vendor": {"name": "Prusament"}},
            "extra": {},
        },
    ]

    # Exact RFID match wins with 100.0
    rfid_ranked = rank_spool_recommendations(
        spools,
        detected_material="PETG-HF",
        detected_color="#F97316",
        detected_tray_uuid="4F8A9C2D1100000000000000000092C1",
    )
    assert rfid_ranked[0].spool_id == 27
    assert rfid_ranked[0].score == 100.0
    assert rfid_ranked[0].match_label == "Exact RFID Match"

    # Non-RFID still ranks matching material + orange above blue PLA
    non_rfid_ranked = rank_spool_recommendations(
        spools,
        detected_material="PETG",
        detected_color="#F97316",
    )
    assert non_rfid_ranked[0].spool_id in (27, 34)
    assert non_rfid_ranked[-1].spool_id == 10

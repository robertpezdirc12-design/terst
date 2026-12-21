SL_EXPLANATION = (
    "Vsota odprtih neobračunanih ukrepov. Dejanska izguba zaključenih "
    "projektov in kazalniki tveganja niso vključeni."
)
EN_EXPLANATION = (
    "Sum of open unbilled actions. Actual loss on completed projects and "
    "risk indicators are not included."
)


def test_billing_today_explanation_is_localized_on_scanner_dashboard_and_home(seeded_client):
    for path in ("/analysis/", "/dashboard/", "/"):
        sl_body = seeded_client.get(f"{path}?lang=sl").get_data(as_text=True)
        en_body = seeded_client.get(f"{path}?lang=en").get_data(as_text=True)
        assert SL_EXPLANATION in sl_body
        assert EN_EXPLANATION in en_body
        assert "Sum of open actions in the Actual loss and Unbilled queues" not in en_body
        if path != "/":
            assert "Za obračun danes" in sl_body
            assert "11 odprtih ukrepov" in sl_body
            assert "To bill today" in en_body
            assert "11 open actions" in en_body
            assert "Za obračun danes" not in en_body
            assert "11 odprtih ukrepov" not in en_body


def test_billing_today_amounts_and_queue_counts_remain_unchanged(seeded_client):
    scanner = seeded_client.get("/analysis/?lang=sl").get_data(as_text=True)
    dashboard = seeded_client.get("/dashboard/?lang=sl").get_data(as_text=True)

    assert "550 €" in scanner
    assert "2.965 €" in scanner
    assert 'Kazalniki tveganja <span class="action-count">16</span>' in scanner
    assert "2.965 €" in dashboard
    assert "11 odprtih ukrepov" in dashboard

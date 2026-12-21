def test_footer_shows_markec_credit(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Made by Markec" in response.get_data(as_text=True)

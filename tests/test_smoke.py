def test_home_page_renders(client, make_service):
    make_service()
    assert client.get("/").status_code == 200

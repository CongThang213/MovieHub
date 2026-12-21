from scripts.seed import DEMO_USER1_EMAIL, user_id
from tests.conftest import sql


def make_review():
    sql(
        "INSERT INTO film_reviews(id,film_id,author_id,rating,content,created_at) "
        "VALUES ('rev-1','film-1',%s,4,'good',now())",
        (user_id(DEMO_USER1_EMAIL),),
    )
    return "rev-1"


def exists():
    return sql("SELECT content FROM film_reviews WHERE id='rev-1'")


async def test_other_customer_cannot_edit_or_delete_a_review(client, user2):
    rid = make_review()
    r = await client.patch(f"/film-reviews/{rid}", json={"content": "hacked"}, headers=user2)
    assert r.status_code == 403
    assert (await client.delete(f"/film-reviews/{rid}", headers=user2)).status_code == 403
    assert exists() == [("good",)]


async def test_owner_can_edit_and_delete(client, user1):
    rid = make_review()
    r = await client.patch(f"/film-reviews/{rid}", json={"content": "better"}, headers=user1)
    assert r.status_code == 200
    assert exists() == [("better",)]
    assert (await client.delete(f"/film-reviews/{rid}", headers=user1)).status_code == 204
    assert exists() == []


async def test_admin_can_delete_but_not_edit_a_customers_review(client, admin):
    rid = make_review()
    assert (await client.patch(f"/film-reviews/{rid}", json={"content": "x"}, headers=admin)).status_code == 403
    assert (await client.delete(f"/film-reviews/{rid}", headers=admin)).status_code == 204


async def test_review_requires_authentication(client):
    rid = make_review()
    assert (await client.patch(f"/film-reviews/{rid}", json={"content": "x"})).status_code == 401
    assert (await client.delete(f"/film-reviews/{rid}")).status_code == 401

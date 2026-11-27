import os
os.environ["DATABASE_URL"] = "sqlite:///:memory:"     # set before importing app
import pytest
from datetime import date
from app import app, db, Expense, total_spent, category_totals, monthly_totals


@pytest.fixture
def client():
    app.config.update(TESTING=True, WTF_CSRF_ENABLED=False,
                      SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.drop_all()


def signup_login(c):
    c.post("/register", data={"username": "bob", "email": "b@x.com",
                              "password": "secret1", "confirm": "secret1"})
    return c.post("/login", data={"email": "b@x.com", "password": "secret1"},
                  follow_redirects=True)


def test_dashboard_requires_login(client):
    assert client.get("/dashboard").status_code == 302


def test_register_login(client):
    assert b"Expenses" in signup_login(client).data


def test_expense_crud(client):
    signup_login(client)
    client.post("/expense/add", data={"title": "Lunch", "amount": "12.50",
                                      "category": "Food", "date": "2026-01-05"})
    assert b"Lunch" in client.get("/dashboard").data
    client.post("/expense/1/edit", data={"title": "Dinner", "amount": "20",
                                         "category": "Food", "date": "2026-01-05"})
    assert b"Dinner" in client.get("/dashboard").data
    client.post("/expense/1/delete")
    assert b"Dinner" not in client.get("/dashboard").data


def test_invalid_amount_rejected(client):
    signup_login(client)
    r = client.post("/expense/add", data={"title": "x", "amount": "-5",
                                          "category": "Food", "date": "2026-01-05"})
    assert b"Add Expense" in r.data


def test_analytics_helpers():
    xs = [Expense(amount=10, category="Food", date=date(2026, 1, 1)),
          Expense(amount=5, category="Food", date=date(2026, 2, 1))]
    assert total_spent(xs) == 15
    assert category_totals(xs) == {"Food": 15}
    assert monthly_totals(xs) == {"2026-01": 10, "2026-02": 5}
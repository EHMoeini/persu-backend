from __future__ import annotations

from decimal import Decimal

from rest_framework.test import APITestCase

from apps.resources.models import Facility


class FacilityFilterTests(APITestCase):
    def setUp(self):
        self.football = Facility.objects.create(
            name="زمین فوتبال المپیک",
            category="Football",
            type="چمن مصنوعی",
            city="تهران",
            sports=["فوتبال", "فوتسال"],
            price=Decimal("450000.00"),
            rating=Decimal("4.8"),
            availability=True,
            picture="https://cdn.example.test/football.jpg",
            image_url="https://cdn.example.test/football-large.jpg",
        )
        self.pool = Facility.objects.create(
            name="استخر قهرمانی",
            category="Swimming",
            type="استخر سرپوشیده",
            city="تهران",
            sports=["شنا"],
            price=Decimal("320000.00"),
            rating=Decimal("4.2"),
            availability=False,
            picture="https://cdn.example.test/pool.jpg",
        )
        self.tennis = Facility.objects.create(
            name="زمین تنیس شمال",
            category="Racket Sports",
            type="زمین تنیس",
            city="مشهد",
            sports=["تنیس"],
            price=Decimal("580000.00"),
            rating=Decimal("4.6"),
            availability=True,
        )
        self.basketball = Facility.objects.create(
            name="سالن بسکتبال غرب",
            category="Basketball",
            type="زمین بسکتبال",
            city="تهران",
            sports=["بسکتبال"],
            price=Decimal("610000.00"),
            rating=Decimal("3.9"),
            availability=True,
        )

    def names(self, params: dict) -> list[str]:
        response = self.client.get("/api/facilities", params)
        self.assertEqual(response.status_code, 200, response.content)
        return [item["name"] for item in response.json()["results"]]

    def test_category_and_sport_family_filters(self):
        self.assertEqual(self.names({"category": "Football"}), [self.football.name])
        self.assertEqual(self.names({"sport": "football"}), [self.football.name])
        self.assertEqual(self.names({"sport": "paddle"}), [self.tennis.name])
        self.assertEqual(self.names({"sport": "basketball"}), [self.basketball.name])
        self.assertEqual(self.names({"sport": "pool"}), [self.pool.name])
        self.assertEqual(self.names({"sport": "شنا"}), [self.pool.name])

    def test_rating_price_and_availability_filters(self):
        self.assertEqual(
            set(self.names({"min_rating": "4.5"})),
            {self.football.name, self.tennis.name},
        )
        self.assertEqual(
            set(self.names({"max_price": "450000"})),
            {self.football.name, self.pool.name},
        )
        self.assertEqual(
            set(self.names({"available": "true"})),
            {self.football.name, self.tennis.name, self.basketball.name},
        )
        self.assertEqual(self.names({"available": "false"}), [self.pool.name])

    def test_filters_combine_before_pagination(self):
        response = self.client.get(
            "/api/facilities",
            {
                "city": "تهران",
                "sport": "football",
                "available": "true",
                "page_size": 1,
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["results"][0]["name"], self.football.name)

    def test_ordering(self):
        self.assertEqual(
            self.names({"ordering": "price"}),
            [self.pool.name, self.football.name, self.tennis.name, self.basketball.name],
        )
        self.assertEqual(
            self.names({"ordering": "-price"}),
            [self.basketball.name, self.tennis.name, self.football.name, self.pool.name],
        )
        self.assertEqual(
            self.names({"ordering": "-rating"}),
            [self.football.name, self.tennis.name, self.pool.name, self.basketball.name],
        )

    def test_ordering_can_override_relevance(self):
        self.assertEqual(
            self.names({"q": "زمین", "ordering": "-price"}),
            [self.basketball.name, self.tennis.name, self.football.name],
        )

    def test_invalid_filters_return_validation_errors(self):
        for params in (
            {"min_rating": "not-a-number"},
            {"min_rating": "9"},
            {"available": "not-a-boolean"},
            {"ordering": "recent"},
        ):
            with self.subTest(params=params):
                response = self.client.get("/api/facilities", params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()["error"]["code"],
                    "validation_error",
                )

    def test_detail_exposes_typed_gallery_and_sports(self):
        response = self.client.get(f"/api/facilities/{self.football.id}")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["sports"], ["فوتبال", "فوتسال"])
        self.assertEqual(payload["amenities"], [])
        self.assertEqual(
            payload["images"],
            [
                "https://cdn.example.test/football.jpg",
                "https://cdn.example.test/football-large.jpg",
            ],
        )

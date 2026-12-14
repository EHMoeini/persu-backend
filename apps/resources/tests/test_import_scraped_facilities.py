from __future__ import annotations

import json
import uuid
from io import StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.core.management import call_command
from rest_framework.test import APITestCase

from apps.resources.models import Facility


class ImportScrapedFacilitiesCommandTests(APITestCase):
    def test_if_empty_skips_when_the_database_already_has_facilities(self):
        existing = Facility.objects.create(name="Existing facility")
        output = StringIO()

        call_command(
            "import_scraped_facilities",
            if_empty=True,
            stdout=output,
        )

        self.assertIn("skipping scraped import", output.getvalue())
        self.assertEqual(Facility.objects.count(), 1)
        self.assertTrue(Facility.objects.filter(pk=existing.pk).exists())

    def test_imports_a_fixture_when_the_database_is_empty(self):
        facility_id = uuid.uuid4()
        fixture = [
            {
                "model": "resources.facility",
                "pk": str(facility_id),
                "fields": {
                    "name": "Imported facility",
                    "type": "Sports Hall",
                    "price_irr": 1_000_000,
                },
            }
        ]
        path = Path(self._temp_fixture(fixture))
        output = StringIO()

        call_command(
            "import_scraped_facilities",
            file=str(path),
            if_empty=True,
            stdout=output,
        )

        self.assertIn("Imported 1 scraped facilities", output.getvalue())
        imported = Facility.objects.get(pk=facility_id)
        self.assertEqual(imported.name, "Imported facility")
        self.assertEqual(imported.price, 100_000)
        self.assertTrue(imported.availability)

    def test_deduplicates_duplicate_pks_keeping_latest_values(self):
        facility_id = uuid.uuid4()
        fixture = [
            {
                "model": "resources.facility",
                "pk": str(facility_id),
                "fields": {
                    "name": "Initial facility",
                    "type": "Sports Hall",
                    "price_irr": 1_000_000,
                },
            },
            {
                "model": "resources.facility",
                "pk": facility_id.hex.upper(),
                "fields": {
                    "name": "Latest facility",
                    "type": "Swimming Pool",
                    "price_irr": 2_500_000,
                },
            },
        ]
        path = Path(self._temp_fixture(fixture))
        output = StringIO()

        call_command(
            "import_scraped_facilities",
            file=str(path),
            if_empty=True,
            stdout=output,
        )

        self.assertIn("Imported 1 scraped facilities", output.getvalue())
        self.assertEqual(Facility.objects.count(), 1)
        imported = Facility.objects.get(pk=facility_id)
        self.assertEqual(imported.name, "Latest facility")
        self.assertEqual(imported.type, "Swimming Pool")
        self.assertEqual(imported.price, 250_000)

    def _temp_fixture(self, data) -> str:
        # Use a temporary file without requiring a pytest fixture.
        handle = NamedTemporaryFile(
            mode="w",
            suffix=".json",
            delete=False,
            encoding="utf-8",
        )
        with handle:
            json.dump(data, handle, ensure_ascii=False)
        self.addCleanup(Path(handle.name).unlink, missing_ok=True)
        return handle.name

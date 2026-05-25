from db.models import InstitutionBrand, BrandKitVersion, BrandAsset
from db.session import SessionLocal


def test_brand_tables_present():
    """Migration 0009 must create the three branding tables."""
    with SessionLocal() as s:
        assert s.query(InstitutionBrand).count() == 0
        assert s.query(BrandKitVersion).count() == 0
        assert s.query(BrandAsset).count() == 0


def test_can_insert_minimal_version_and_pointer():
    with SessionLocal() as s:
        v = BrandKitVersion(
            source_url="https://example.edu",
            raw_kit={"primary": "#000000"},
            applied_kit={"primary": "#000000"},
            contrast_report={},
        )
        s.add(v)
        s.flush()
        brand = InstitutionBrand(id=1, active_version_id=v.id)
        s.add(brand)
        s.commit()
        assert brand.active_version_id == v.id

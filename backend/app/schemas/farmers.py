"""Farmer request DTOs."""
from typing import List, Optional
from datetime import date
from decimal import Decimal
from pydantic import BaseModel, Field
from .lands import LandDetailIn
from .assets import AssetDetailIn

__all__ = ["FarmerIn", "FarmerUpdateIn", "FarmerPasswordResetIn"]


class FarmerIn(BaseModel):
    first_name: str
    middle_name: Optional[str] = ""
    last_name: str
    gender: str
    date_of_birth: Optional[date] = None
    mobile_no: str
    # WRITE-ONLY: the raw 12 digits go in here and are immediately converted to
    # aadhaar_last4/aadhaar_hash/aadhaar_enc. Responses never echo this field back —
    # they carry `aadhaar_masked` instead. Validated by app/core/aadhaar.normalize_aadhaar
    # in the router (not here) so create and update share one error message.
    aadhaar_no: Optional[str] = None
    pan_no: Optional[str] = None
    photo_path: Optional[str] = None
    is_pwd: bool = False
    education_level_id: Optional[str] = None
    farmer_type: Optional[str] = None
    experience_years: int = 0
    caste_id: Optional[str] = None
    religion_id: Optional[str] = None
    family_member_male: int = 0
    family_member_female: int = 0
    # Head of the family. Mandatory: this is the key that makes families countable.
    # `head_aadhaar_no` is WRITE-ONLY like `aadhaar_no` above — the digits are hashed to a
    # blind index and reduced to last-4, then discarded. No reversible copy is kept, because
    # the head is a third party who was not present at registration. When head_relation is
    # "Self" the router derives both from the farmer's own Aadhaar, so it need not be retyped.
    head_name: str
    head_relation: str
    head_aadhaar_no: Optional[str] = None
    individual_income_annual: Optional[Decimal] = None
    household_income_annual: Optional[Decimal] = None
    income_proof_path: Optional[str] = None
    district_id: str
    seri_circle_id: str
    village_name: str
    gaon_panchayat: Optional[str] = ""
    development_block: Optional[str] = ""
    post_office: Optional[str] = ""
    pin_code: Optional[str] = ""
    stap_ids: List[str] = Field(default_factory=list)
    experience_activity_ids: List[str] = Field(default_factory=list)
    account_number: Optional[str] = None
    bank_name: Optional[str] = None
    branch_name: Optional[str] = None
    ifsc_code: Optional[str] = None
    passbook_path: Optional[str] = None
    lands: List[LandDetailIn] = Field(default_factory=list)
    assets: List[AssetDetailIn] = Field(default_factory=list)


class FarmerUpdateIn(BaseModel):
    first_name: Optional[str] = None
    middle_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None
    date_of_birth: Optional[date] = None
    mobile_no: Optional[str] = None
    aadhaar_no: Optional[str] = None
    pan_no: Optional[str] = None
    photo_path: Optional[str] = None
    is_pwd: Optional[bool] = None
    education_level_id: Optional[str] = None
    farmer_type: Optional[str] = None
    experience_years: Optional[int] = None
    caste_id: Optional[str] = None
    religion_id: Optional[str] = None
    family_member_male: Optional[int] = None
    family_member_female: Optional[int] = None
    # Absent / None / "" all mean "leave unchanged", matching how aadhaar_no already behaves —
    # the edit form round-trips a masked placeholder, which must never overwrite the stored hash.
    head_name: Optional[str] = None
    head_relation: Optional[str] = None
    head_aadhaar_no: Optional[str] = None
    individual_income_annual: Optional[Decimal] = None
    household_income_annual: Optional[Decimal] = None
    income_proof_path: Optional[str] = None
    seri_circle_id: Optional[str] = None
    village_name: Optional[str] = None
    gaon_panchayat: Optional[str] = None
    development_block: Optional[str] = None
    post_office: Optional[str] = None
    pin_code: Optional[str] = None
    stap_ids: Optional[List[str]] = None
    experience_activity_ids: Optional[List[str]] = None
    account_number: Optional[str] = None
    bank_name: Optional[str] = None
    branch_name: Optional[str] = None
    ifsc_code: Optional[str] = None
    passbook_path: Optional[str] = None


class FarmerPasswordResetIn(BaseModel):
    password: str

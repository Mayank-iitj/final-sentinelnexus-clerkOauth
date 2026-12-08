from __future__ import annotations

import hashlib
import hmac
import urllib.parse
import uuid
from datetime import datetime, timezone

import starlette.status as http_status
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from loguru import logger
from pymongo.database import Database

from app.api.v1.deps import get_current_user, get_db
from app.core.config import get_settings
from app.core.rate_limit import safe_rate_limiter
from app.db.repositories import find_one_doc, insert_doc, update_one_doc
from app.models.payment import Payment
from app.models.user import User

router = APIRouter(prefix="/payments", tags=["payments"])
settings = get_settings()

PLAN_PRICES = {
    "pro": 29.0,
    "enterprise": 99.0,
}


@router.post("/payu/hash", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
def generate_payu_hash(
    amount: float,
    productinfo: str,
    db: Database = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate PayU payment hash for authenticated user with server-side plan verification."""
    plan_key = productinfo.strip().lower()
    if plan_key not in PLAN_PRICES:
        raise HTTPException(status_code=400, detail="Unsupported subscription plan")
    expected_amount = PLAN_PRICES[plan_key]
    if abs(float(amount) - expected_amount) > 0.01:
        raise HTTPException(status_code=400, detail="Amount does not match authoritative plan price")

    try:
        txnid = str(uuid.uuid4())
        payment = Payment(
            transaction_id=txnid,
            user_id=current_user.id,
            amount=expected_amount,
            product_info=plan_key,
            status="PENDING",
        )
        insert_doc(db, "payments", payment)

        firstname = current_user.username or current_user.email.split("@")[0]
        email = current_user.email

        hash_sequence = (
            f"{settings.PAYU_MERCHANT_KEY}|{txnid}|{expected_amount}|{plan_key}|"
            f"{firstname}|{email}|||||||||||{settings.PAYU_MERCHANT_SALT}"
        )
        hash_value = hashlib.sha512(hash_sequence.encode("utf-8")).hexdigest()

        return {
            "key": settings.PAYU_MERCHANT_KEY,
            "txnid": txnid,
            "amount": expected_amount,
            "productinfo": plan_key,
            "firstname": firstname,
            "email": email,
            "hash": hash_value,
            "payu_url": settings.active_payu_url,
            "surl": f"{settings.BACKEND_BASE_URL}/api/v1/payments/payu/success",
            "furl": f"{settings.BACKEND_BASE_URL}/api/v1/payments/payu/failure",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to generate PayU hash: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Payment initialization failed")


@router.post("/payu/success", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
async def payu_success(request: Request, db: Database = Depends(get_db)):
    form_data = await request.form()

    status_val = str(form_data.get("status") or "")
    txnid = str(form_data.get("txnid") or "")
    amount = str(form_data.get("amount") or "")
    productinfo = str(form_data.get("productinfo") or "")
    firstname = str(form_data.get("firstname") or "")
    email = str(form_data.get("email") or "")
    received_hash = str(form_data.get("hash") or "")

    safe_txn = urllib.parse.quote(txnid, safe="")

    hash_sequence = (
        f"{settings.PAYU_MERCHANT_SALT}|{status_val}|||||||||||{email}|{firstname}|"
        f"{productinfo}|{amount}|{txnid}|{settings.PAYU_MERCHANT_KEY}"
    )
    expected_hash = hashlib.sha512(hash_sequence.encode("utf-8")).hexdigest()

    if not received_hash or not hmac.compare_digest(received_hash.lower(), expected_hash.lower()):
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=invalid_hash",
            status_code=http_status.HTTP_303_SEE_OTHER,
        )

    if status_val.strip().lower() != "success":
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=payment_not_successful",
            status_code=http_status.HTTP_303_SEE_OTHER,
        )

    payment = find_one_doc(db, "payments", Payment, {"transaction_id": txnid})
    if not payment:
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=payment_not_found",
            status_code=http_status.HTTP_303_SEE_OTHER,
        )

    if payment.status != "PENDING":
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=already_processed",
            status_code=http_status.HTTP_303_SEE_OTHER,
        )

    try:
        paid_amount = float(amount)
    except ValueError:
        paid_amount = -1.0

    if abs(paid_amount - float(payment.amount)) > 0.01 or productinfo.strip().lower() != (payment.product_info or "").lower():
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=amount_mismatch",
            status_code=http_status.HTTP_303_SEE_OTHER,
        )

    # Atomic state transition prevents concurrent replay races
    claimed = db["payments"].find_one_and_update(
        {"transaction_id": txnid, "status": "PENDING"},
        {"$set": {"status": "SUCCESS", "updated_at": datetime.now(timezone.utc)}},
    )
    if not claimed:
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=already_processed",
            status_code=http_status.HTTP_303_SEE_OTHER,
        )

    user = find_one_doc(db, "users", User, {"id": payment.user_id})
    if user and payment.product_info in PLAN_PRICES:
        update_one_doc(db, "users", {"id": user.id}, {"subscription_tier": payment.product_info})

    safe_plan = urllib.parse.quote(payment.product_info or "", safe="")
    return RedirectResponse(
        url=f"{settings.FRONTEND_BASE_URL}/payment/success?txnid={safe_txn}&plan={safe_plan}",
        status_code=http_status.HTTP_303_SEE_OTHER,
    )


@router.post("/payu/failure", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
async def payu_failure(request: Request, db: Database = Depends(get_db)):
    form_data = await request.form()
    txnid = str(form_data.get("txnid") or "")
    safe_txn = urllib.parse.quote(txnid, safe="")

    update_one_doc(
        db,
        "payments",
        {"transaction_id": txnid, "status": "PENDING"},
        {"status": "FAILED", "updated_at": datetime.now(timezone.utc)},
    )
    return RedirectResponse(
        url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}",
        status_code=http_status.HTTP_303_SEE_OTHER,
    )

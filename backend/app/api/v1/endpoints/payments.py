from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from app.api.v1.deps import get_db, get_current_user
from app.core.rate_limit import safe_rate_limiter
from app.models.user import User
from app.models.payment import Payment
from app.core.config import get_settings
from loguru import logger
import hashlib
import hmac
import urllib.parse
import uuid
import starlette.status as http_status

router = APIRouter(prefix="/payments", tags=["payments"])
settings = get_settings()

# Server-authoritative plan pricing (INR / USD test amounts)
PLAN_PRICES = {
    "pro": 29.0,
    "enterprise": 99.0,
}


@router.post("/payu/hash", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
def generate_payu_hash(
    amount: float,
    productinfo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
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
            status="PENDING"
        )
        db.add(payment)
        db.commit()

        firstname = current_user.username or current_user.email.split("@")[0]
        email = current_user.email

        hash_sequence = f"{settings.PAYU_MERCHANT_KEY}|{txnid}|{expected_amount}|{plan_key}|{firstname}|{email}|||||||||||{settings.PAYU_MERCHANT_SALT}"
        hash_value = hashlib.sha512(hash_sequence.encode("utf-8")).hexdigest()

        logger.info(f"Generated PayU hash for user={email}, txnid={txnid}, plan={plan_key}")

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
            "furl": f"{settings.BACKEND_BASE_URL}/api/v1/payments/payu/failure"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to generate PayU hash: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(status_code=500, detail="Payment initialization failed")


@router.post("/payu/success", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
async def payu_success(request: Request, db: Session = Depends(get_db)):
    form_data = await request.form()

    status_val = str(form_data.get("status") or "")
    txnid = str(form_data.get("txnid") or "")
    amount = str(form_data.get("amount") or "")
    productinfo = str(form_data.get("productinfo") or "")
    firstname = str(form_data.get("firstname") or "")
    email = str(form_data.get("email") or "")
    received_hash = str(form_data.get("hash") or "")

    safe_txn = urllib.parse.quote(txnid, safe="")

    hash_sequence = f"{settings.PAYU_MERCHANT_SALT}|{status_val}|||||||||||{email}|{firstname}|{productinfo}|{amount}|{txnid}|{settings.PAYU_MERCHANT_KEY}"
    expected_hash = hashlib.sha512(hash_sequence.encode("utf-8")).hexdigest()

    if not received_hash or not hmac.compare_digest(received_hash.lower(), expected_hash.lower()):
        logger.warning(f"PayU hash mismatch for txnid={txnid}")
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=invalid_hash",
            status_code=http_status.HTTP_303_SEE_OTHER
        )

    if status_val.strip().lower() != "success":
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=payment_not_successful",
            status_code=http_status.HTTP_303_SEE_OTHER
        )

    payment = db.query(Payment).filter(Payment.transaction_id == txnid).first()
    if not payment:
        logger.warning(f"Payment not found for txnid={txnid}")
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=payment_not_found",
            status_code=http_status.HTTP_303_SEE_OTHER
        )

    if payment.status != "PENDING":
        logger.warning(f"PayU replay attempt or non-pending txnid={txnid}")
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=already_processed",
            status_code=http_status.HTTP_303_SEE_OTHER
        )

    try:
        paid_amount = float(amount)
    except ValueError:
        paid_amount = -1.0

    if abs(paid_amount - float(payment.amount)) > 0.01 or productinfo.strip().lower() != (payment.product_info or "").lower():
        logger.warning(f"PayU amount/plan mismatch for txnid={txnid}")
        return RedirectResponse(
            url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}&error=amount_mismatch",
            status_code=http_status.HTTP_303_SEE_OTHER
        )

    payment.status = "SUCCESS"

    user = db.query(User).filter(User.id == payment.user_id).first()
    if user and payment.product_info in PLAN_PRICES:
        user.subscription_tier = payment.product_info
        logger.info(f"Upgraded user {user.email} to {payment.product_info} tier")

    db.commit()

    safe_plan = urllib.parse.quote(payment.product_info or "", safe="")
    return RedirectResponse(
        url=f"{settings.FRONTEND_BASE_URL}/payment/success?txnid={safe_txn}&plan={safe_plan}",
        status_code=http_status.HTTP_303_SEE_OTHER
    )


@router.post("/payu/failure", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
async def payu_failure(request: Request, db: Session = Depends(get_db)):
    form_data = await request.form()
    txnid = str(form_data.get("txnid") or "")
    safe_txn = urllib.parse.quote(txnid, safe="")

    logger.warning(f"PayU failure callback: txnid={txnid}")

    payment = db.query(Payment).filter(Payment.transaction_id == txnid).first()
    if payment and payment.status == "PENDING":
        payment.status = "FAILED"
        db.commit()

    return RedirectResponse(
        url=f"{settings.FRONTEND_BASE_URL}/payment/failure?txnid={safe_txn}",
        status_code=http_status.HTTP_303_SEE_OTHER
    )

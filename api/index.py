from abc import ABC, abstractmethod
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi import Depends, HTTPException, status
from fastapi import FastAPI, Request, HTTPException
from fastapi import HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from pydantic import BaseModel, EmailStr, Field
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool
from typing import Any, Dict, Optional
from typing import AsyncGenerator
from typing import Dict, Any
from typing import Dict, Any, List
from typing import Dict, Any, Optional, Tuple
from typing import List
from typing import List, Optional, Dict, Any
from typing import Tuple
from uuid import UUID
import asyncio
import hashlib
import hmac
import httpx
import json
import jwt
import os
import random
import secrets
import shutil
import time
import urllib.parse
import uuid

# ===== db/session =====


def _build_url():
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    return URL.create(
        "postgresql+asyncpg",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.environ["DB_HOST"],
        port=int(os.getenv("DB_PORT", "6543")),
        database=os.getenv("DB_NAME", "postgres"),
    )


# Supabase transaction pooler (pgbouncer): no prepared-statement cache, no local pool.
engine = create_async_engine(
    _build_url(),
    poolclass=NullPool,
    connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0},
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


# ===== core/security =====



ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
bearer_scheme = HTTPBearer()

JWT_SECRET = os.getenv("JWT_SECRET_KEY", "dev-secret-change-in-production-64-chars-minimum")
JWT_ALGO = "HS256"


def hash_password(plain_password: str) -> str:
    return ph.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return ph.verify(hashed_password, plain_password)
    except VerifyMismatchError:
        return False


def create_access_token(user_id: UUID, role: str, expires_minutes: int = 60) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


def generate_secure_token() -> str:
    return secrets.token_urlsafe(32)


async def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALGO])
        user_id = payload.get("sub")
        if not user_id:
            raise ValueError("Invalid token subject")
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="جلسة الدخول غير صالحة أو منتهية")

    res = await db.execute(
        text("""
            SELECT u.*, COALESCE(sp.slug, 'free') AS plan_slug
            FROM users u
            LEFT JOIN user_subscriptions us ON us.user_id = u.id AND us.status = 'active'
            LEFT JOIN subscription_plans sp ON sp.id = us.plan_id
            WHERE u.id = :uid
        """),
        {"uid": user_id},
    )
    user = res.mappings().first()
    if not user or not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="الحساب موقوف أو غير موجود")
    return dict(user)


def require_admin_permission(required_perm: Optional[str] = None):
    async def dependency(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        role = current_user["role"]
        if role == "SUPER_ADMIN":
            return current_user
        if role != "ADMIN":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="صلاحيات إدارية مطلوبة")
        if required_perm:
            perms: List[str] = current_user.get("custom_permissions") or []
            if required_perm not in perms:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"لا تملك صلاحية ({required_perm}) لتنفيذ هذا الإجراء",
                )
        return current_user

    return dependency


# ===== core/credit_engine =====


class CreditEngine:
    @staticmethod
    async def hold_credits(
        db: AsyncSession,
        user_id: UUID,
        job_id: UUID,
        amount: int,
        description: str = "حجز رصيد لتنفيذ مهمة ذكاء اصطناعي",
    ) -> int:
        if amount <= 0:
            return 0

        result = await db.execute(
            text("""
                SELECT credit_balance, reserved_credits, is_active
                FROM users
                WHERE id = :uid
                FOR UPDATE
            """),
            {"uid": str(user_id)},
        )
        user = result.mappings().first()

        if not user or not user["is_active"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="الحساب غير نشط أو غير موجود")

        available = user["credit_balance"] - user["reserved_credits"]
        if available < amount:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"الرصيد المتاح ({available}) غير كافٍ. المطلوب ({amount}) نقطة.",
            )

        new_reserved = user["reserved_credits"] + amount
        await db.execute(
            text("UPDATE users SET reserved_credits = :res, updated_at = NOW() WHERE id = :uid"),
            {"res": new_reserved, "uid": str(user_id)},
        )

        await db.execute(
            text("""
                INSERT INTO credit_ledger (user_id, job_id, tx_type, amount, balance_after, description)
                VALUES (:uid, :jid, 'JOB_HOLD', :amt, :bal, :desc)
            """),
            {
                "uid": str(user_id),
                "jid": str(job_id),
                "amt": -amount,
                "bal": user["credit_balance"] - new_reserved,
                "desc": description,
            },
        )
        await db.commit()
        return amount

    @staticmethod
    async def settle_credits(
        db: AsyncSession,
        user_id: UUID,
        job_id: UUID,
        held_amount: int,
        actual_used: int,
    ) -> None:
        result = await db.execute(
            text("SELECT credit_balance, reserved_credits FROM users WHERE id = :uid FOR UPDATE"),
            {"uid": str(user_id)},
        )
        user = result.mappings().first()
        if not user:
            return

        actual_deduct = min(held_amount, max(0, actual_used))
        new_balance = max(0, user["credit_balance"] - actual_deduct)
        new_reserved = max(0, user["reserved_credits"] - held_amount)

        await db.execute(
            text("""
                UPDATE users
                SET credit_balance = :bal, reserved_credits = :res, updated_at = NOW()
                WHERE id = :uid
            """),
            {"bal": new_balance, "res": new_reserved, "uid": str(user_id)},
        )

        await db.execute(
            text("""
                INSERT INTO credit_ledger (user_id, job_id, tx_type, amount, balance_after, description)
                VALUES (:uid, :jid, 'JOB_COMMIT', :amt, :bal, 'تسوية تكلفة المهمة المنفذة')
            """),
            {
                "uid": str(user_id),
                "jid": str(job_id),
                "amt": -actual_deduct,
                "bal": new_balance,
            },
        )

        refund_amount = held_amount - actual_deduct
        if refund_amount > 0:
            await db.execute(
                text("""
                    INSERT INTO credit_ledger (user_id, job_id, tx_type, amount, balance_after, description)
                    VALUES (:uid, :jid, 'JOB_REFUND', :amt, :bal, 'استرجاع الرصيد المتبقي تلقائيًا')
                """),
                {
                    "uid": str(user_id),
                    "jid": str(job_id),
                    "amt": refund_amount,
                    "bal": new_balance,
                },
            )
        await db.commit()


# ===== core/storage =====


class SecureMediaStorage:
    """Stores generated media inside Postgres (no R2 / S3 on the free, card-free deploy)."""

    ALLOWED_MIME_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}

    async def upload_bytes(self, data: bytes, user_id: str, job_id: str, mime_type: str) -> Tuple[str, str]:
        if mime_type not in self.ALLOWED_MIME_TYPES:
            raise ValueError(f"نوع الملف غير مدعوم: {mime_type}")
        key = uuid.uuid4().hex
        async with AsyncSessionLocal() as db:
            await db.execute(
                text("INSERT INTO media_blobs (id, user_id, mime_type, data) VALUES (:i, :u, :m, :d)"),
                {"i": key, "u": user_id, "m": mime_type, "d": data},
            )
            await db.commit()
        return key, f"/api/v1/media/{key}"

    def create_presigned_upload(self, *a, **k):
        raise ValueError("رفع الملفات غير متاح في النسخة المجانية")


# ===== core/aioredis_shim =====
"""Tiny in-process stand-in for redis (no Redis in the free serverless deploy)."""


class _Client:
    _kv = {}

    async def setex(self, key, ttl, value):
        self._kv[key] = (value, time.time() + ttl)

    async def incr(self, key):
        v = int(self._kv.get(key, (0, 0))[0]) + 1
        self._kv[key] = (v, time.time() + 60)
        return v

    async def expire(self, key, ttl):
        return True

    async def llen(self, key):
        return 0

    async def publish(self, *a, **k):
        return 0

    async def aclose(self):
        return None


def _shim_from_url(*a, **k):
    return _Client()


Redis = _Client



class _AioredisNS:
    from_url = staticmethod(_shim_from_url)
    Redis = _Client


aioredis = _AioredisNS()

# ===== services/ai_router =====


class MultiModelRouter:
    PLAN_RANK = {"free": 1, "basic": 2, "pro": 3, "premium": 4}

    @classmethod
    async def select_model(
        cls,
        db: AsyncSession,
        capability: str,
        user_plan_slug: str = "free",
        prefer_speed: bool = False,
    ) -> Dict[str, Any]:
        user_rank = cls.PLAN_RANK.get(user_plan_slug, 1)
        order_col = "speed_score DESC" if prefer_speed else "quality_score DESC"

        result = await db.execute(
            text(f"""
                SELECT * FROM ai_models_registry
                WHERE capability = :cap AND is_active = TRUE
                ORDER BY {order_col}
            """),
            {"cap": capability},
        )
        models = result.mappings().all()

        for m in models:
            if cls.PLAN_RANK.get(m["min_plan_slug"], 1) <= user_rank:
                return dict(m)

        raise ValueError(f"لا يوجد نموذج نشط متاح لقدرة ({capability}) ضمن باقتك الحالية.")

    @staticmethod
    async def invoke_llm(
        prompt: str,
        system_prompt: str,
        json_mode: bool = False,
        model_name: Optional[str] = None,
    ) -> str:
        # Free no-key OpenAI-compatible endpoint by default (Pollinations). Override with LLM_* env vars.
        base_url = os.getenv("LLM_API_BASE_URL", "https://text.pollinations.ai/openai")
        api_key = os.getenv("LLM_API_KEY", "")
        target_model = model_name or os.getenv("DEFAULT_CHAT_MODEL", "openai")
        sys_p = system_prompt
        if json_mode:
            sys_p += "\n\nRespond with ONE valid JSON object only. No markdown fences, no commentary."
        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": [
                {"role": "system", "content": sys_p},
                {"role": "user", "content": prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        last_err = None
        for _ in range(2):
            try:
                async with httpx.AsyncClient(timeout=40.0) as client:
                    _u = base_url.rstrip("/")
                    if "pollinations.ai" not in _u and not _u.endswith("/chat/completions"):
                        _u += "/chat/completions"
                    resp = await client.post(_u, headers=headers, json=payload)
                    resp.raise_for_status()
                    out = resp.json()["choices"][0]["message"]["content"]
                if json_mode:
                    out = out.strip()
                    if out.startswith("```"):
                        out = out.strip("`")
                        if out.lower().startswith("json"):
                            out = out[4:]
                    a, b = out.find("{"), out.rfind("}")
                    if a != -1 and b != -1:
                        out = out[a:b + 1]
                return out
            except Exception as e:  # noqa
                last_err = e
        raise RuntimeError(f"LLM request failed: {last_err}")


# ===== services/image_studio =====

ASPECT_RATIOS: Dict[str, Tuple[int, int]] = {
    "1:1": (1024, 1024),
    "16:9": (1024, 576),
    "9:16": (576, 1024),
    "4:5": (832, 1040),
    "3:2": (1024, 683),
}


class ImageStudioService:
    """Free image generation through Pollinations (rate limited, watermark possible)."""

    def __init__(self):
        self.storage = SecureMediaStorage()

    async def _enhance_visual_prompt(self, user_prompt: str, style: str, lighting: str) -> str:
        try:
            return (await MultiModelRouter.invoke_llm(
                prompt=f"Request: {user_prompt} | Style: {style} | Lighting: {lighting}",
                system_prompt=(
                    "Convert the request into one detailed English image-generation prompt under 60 words. "
                    "Output ONLY the prompt text."
                ),
            )).strip()[:600]
        except Exception:
            return f"{user_prompt}, {style}, {lighting}"

    async def generate_image(
        self,
        user_id: str,
        job_id: str,
        prompt: str,
        aspect_ratio: str = "1:1",
        style: str = "commercial photorealistic",
        lighting: str = "studio softbox",
        reference_image_bytes: Optional[bytes] = None,
        denoise: float = 0.65,
        seed: Optional[int] = None,
        on_progress: Optional[Any] = None,
    ) -> Dict[str, Any]:
        width, height = ASPECT_RATIOS.get(aspect_ratio, (1024, 1024))
        final_prompt = await self._enhance_visual_prompt(prompt, style, lighting)
        active_seed = seed if seed is not None else random.randint(1, 2**31 - 1)
        url = (
            "https://image.pollinations.ai/prompt/" + urllib.parse.quote(final_prompt, safe="")
            + f"?width={width}&height={height}&seed={active_seed}&model=flux&nologo=true"
        )
        async with httpx.AsyncClient(timeout=50.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0]
            if not ctype.startswith("image/"):
                raise RuntimeError("مزود الصور المجاني رد برد غير صالح، حاول مرة أخرى بعد قليل")
            data = resp.content
        mime = ctype if ctype in SecureMediaStorage.ALLOWED_MIME_TYPES else "image/jpeg"
        key, link = await self.storage.upload_bytes(data, user_id, job_id, mime)
        return {
            "type": "image",
            "storage_key": key,
            "url": link,
            "filename": f"studio_{job_id[:8]}.jpg",
            "dimensions": f"{width}x{height}",
            "seed": active_seed,
        }


# ===== services/video_studio =====
class VideoStudioService:
    async def produce_multi_scene_video(self, *a, **k):
        raise RuntimeError("توليد الفيديو غير متاح في النسخة المجانية: لا يوجد API فيديو مجاني.")


# ===== services/payment_service =====


class PaymentGatewayAdapter(ABC):
    @abstractmethod
    async def create_checkout(
        self,
        user_id: str,
        user_email: str,
        plan_slug: str,
        billing_cycle: str,
        amount_usd: float,
        success_url: str,
        cancel_url: str,
    ) -> Dict[str, Any]:
        pass


class StripeGatewayAdapter(PaymentGatewayAdapter):
    async def create_checkout(
        self,
        user_id: str,
        user_email: str,
        plan_slug: str,
        billing_cycle: str,
        amount_usd: float,
        success_url: str,
        cancel_url: str,
    ) -> Dict[str, Any]:
        stripe_key = os.environ["STRIPE_SECRET_KEY"]
        interval = "year" if billing_cycle == "yearly" else "month"
        unit_amount_cents = int(round(amount_usd * 100))

        async with httpx.AsyncClient(timeout=30.0) as client:
            res = await client.post(
                "https://api.stripe.com/v1/checkout/sessions",
                auth=(stripe_key, ""),
                data={
                    "mode": "subscription",
                    "customer_email": user_email,
                    "success_url": success_url,
                    "cancel_url": cancel_url,
                    "metadata[user_id]": user_id,
                    "metadata[plan_slug]": plan_slug,
                    "metadata[billing_cycle]": billing_cycle,
                    "line_items[0][quantity]": "1",
                    "line_items[0][price_data][currency]": "usd",
                    "line_items[0][price_data][unit_amount]": str(unit_amount_cents),
                    "line_items[0][price_data][recurring][interval]": interval,
                    "line_items[0][price_data][product_data][name]": f"AI Platform - {plan_slug.upper()} ({billing_cycle})",
                },
            )
            res.raise_for_status()
            data = res.json()
            return {"provider": "stripe", "checkout_url": data["url"], "session_id": data["id"]}


class MoyasarGatewayAdapter(PaymentGatewayAdapter):
    async def create_checkout(
        self,
        user_id: str,
        user_email: str,
        plan_slug: str,
        billing_cycle: str,
        amount_usd: float,
        success_url: str,
        cancel_url: str,
    ) -> Dict[str, Any]:
        moyasar_key = os.environ["MOYASAR_SECRET_KEY"]
        sar_rate = float(os.getenv("USD_TO_SAR_RATE", "3.75"))
        amount_halalas = int(round(amount_usd * sar_rate * 100))

        async with httpx.AsyncClient(timeout=30.0) as client:
            res = await client.post(
                "https://api.moyasar.com/v1/invoices",
                auth=(moyasar_key, ""),
                json={
                    "amount": amount_halalas,
                    "currency": "SAR",
                    "description": f"AI Platform Subscription - {plan_slug} ({billing_cycle})",
                    "callback_url": success_url,
                    "metadata": {
                        "user_id": user_id,
                        "plan_slug": plan_slug,
                        "billing_cycle": billing_cycle,
                        "amount_usd": str(amount_usd),
                    },
                },
            )
            res.raise_for_status()
            data = res.json()
            return {"provider": "moyasar", "checkout_url": data["url"], "session_id": data["id"]}


class PaymentGatewayFactory:
    _PROVIDERS = {
        "stripe": StripeGatewayAdapter(),
        "moyasar": MoyasarGatewayAdapter(),
    }

    @classmethod
    def get_provider(cls, provider_name: str) -> PaymentGatewayAdapter:
        adapter = cls._PROVIDERS.get(provider_name.lower())
        if not adapter:
            raise ValueError(f"بوابة الدفع ({provider_name}) غير مدعومة")
        return adapter

    @staticmethod
    def verify_stripe_signature(payload_bytes: bytes, sig_header: str) -> bool:
        secret = os.environ["STRIPE_WEBHOOK_SECRET"]
        parts = dict(item.split("=", 1) for item in sig_header.split(",") if "=" in item)
        timestamp = parts.get("t", "")
        v1_sig = parts.get("v1", "")
        signed_payload = f"{timestamp}.".encode("utf-8") + payload_bytes
        expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, v1_sig)


# ===== agents/orchestrator =====



def _extract_json_obj(raw: str) -> Dict[str, Any]:
    """Tolerant JSON extraction: models sometimes wrap JSON in prose or fences."""
    if not raw:
        raise ValueError("empty plan")
    s = raw.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s[:4].lower() == "json":
            s = s[4:]
    a, b = s.find("{"), s.rfind("}")
    if a == -1 or b == -1:
        raise ValueError("no json object in plan")
    return json.loads(s[a:b + 1])


def _fallback_plan(user_prompt: str) -> Dict[str, Any]:
    low = user_prompt.lower()
    wants_image = ("[mode: image]" in low) or ("[mode: auto]" not in low and ("صورة" in user_prompt or "image" in low or "picture" in low))
    tool = "generate_image" if wants_image else "write_script"
    return {
        "intent_summary": user_prompt[:80],
        "category": "image_studio" if wants_image else "agent_workflow",
        "steps": [{"step_id": 1, "tool": tool, "title_ar": "تنفيذ", "params": {"prompt": user_prompt}, "estimated_credits": 1}],
    }


PLANNER_SYSTEM_PROMPT = """
You are an Autonomous AI Task Orchestrator. Analyze the user's request (Arabic or English) and attached media.
Decompose the goal into an ordered JSON execution plan using ONLY these verified tools:
- "write_script": Write text, ad script, answer, plan, or code/documents.
- "generate_image": Text-to-Image generation.

Use at most 3 steps. Do NOT use any other tool (video, audio and image editing are not available).
For a plain question or chat message use a single "write_script" step.
Return strictly valid JSON:
{
  "intent_summary": "short Arabic summary",
  "category": "chat | image_studio | video_studio | agent_workflow | code_doc",
  "steps": [
    {
      "step_id": 1,
      "tool": "tool_name",
      "title_ar": "عنوان الخطوة بالعربية",
      "params": {"prompt": "...", "duration": 5, "aspect_ratio": "9:16"},
      "estimated_credits": 5
    }
  ]
}
"""


class AgentOrchestrator:
    def __init__(self, redis_client: aioredis.Redis):
        self.redis = redis_client

    async def create_and_validate_plan(
        self,
        db: AsyncSession,
        user_id: UUID,
        conversation_id: UUID,
        user_prompt: str,
        attachments: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        planner_input = f"User Prompt: {user_prompt}\nAttachments: {json.dumps(attachments)}"
        raw_plan = await MultiModelRouter.invoke_llm(
            prompt=planner_input,
            system_prompt=PLANNER_SYSTEM_PROMPT,
            json_mode=True,
        )
        try:
            plan_data = _extract_json_obj(raw_plan)
        except Exception:
            plan_data = _fallback_plan(user_prompt)
        steps = plan_data.get("steps", [])
        total_estimated_credits = sum(int(s.get("estimated_credits", 1)) for s in steps)

        res = await db.execute(
            text("""
                INSERT INTO jobs (user_id, conversation_id, task_category, prompt, execution_plan, status, estimated_credits)
                VALUES (:uid, :cid, :cat, :prompt, CAST(:plan AS jsonb), 'QUEUED', :est)
                RETURNING id
            """),
            {
                "uid": str(user_id),
                "cid": str(conversation_id),
                "cat": plan_data.get("category", "agent_workflow"),
                "prompt": user_prompt,
                "plan": json.dumps(steps, ensure_ascii=False),
                "est": total_estimated_credits,
            },
        )
        job_id = res.scalar_one()

        await CreditEngine.hold_credits(
            db=db,
            user_id=user_id,
            job_id=job_id,
            amount=total_estimated_credits,
            description=f"تنفيذ مهمة: {plan_data.get('intent_summary', 'مهمة ذكية')}",
        )

        return {
            "job_id": str(job_id),
            "intent_summary": plan_data.get("intent_summary"),
            "steps": steps,
            "estimated_credits": total_estimated_credits,
        }


# ===== worker/agent_executor =====



async def run_job_inline(job_id_str: str) -> Dict[str, Any]:
    """Runs the whole job inside the web request (no Celery / Redis on the free serverless deploy)."""
    image_studio = ImageStudioService()
    video_studio = VideoStudioService()
    out: Dict[str, Any] = {"job_id": job_id_str, "status": "FAILED", "summary": "", "artifacts": []}

    async with AsyncSessionLocal() as db:
        res = await db.execute(text("SELECT * FROM jobs WHERE id = :jid"), {"jid": job_id_str})
        job = res.mappings().first()
        if not job:
            out["summary"] = "المهمة غير موجودة"
            return out

        user_id = str(job["user_id"])
        steps: List[Dict[str, Any]] = job["execution_plan"]
        held_credits = int(job["estimated_credits"])
        used = 0
        ctx: Dict[str, Any] = {"prompt": job["prompt"]}

        await db.execute(text("UPDATE jobs SET status = 'RUNNING', started_at = NOW() WHERE id = :jid"), {"jid": job_id_str})
        await db.commit()

        try:
            for idx, step in enumerate(steps):
                tool = step.get("tool")
                params = step.get("params", {}) or {}
                step_cost = int(step.get("estimated_credits", 1))
                for attempt in range(2):
                    try:
                        if tool == "write_script":
                            ctx["script"] = await MultiModelRouter.invoke_llm(
                                prompt=f"Goal: {job['prompt']}\nParams: {json.dumps(params, ensure_ascii=False)}",
                                system_prompt="أنت مساعد ذكي ومحترف. أجب بنفس لغة المستخدم بدقة ووضوح.",
                            )
                        elif tool == "generate_image":
                            art = await image_studio.generate_image(
                                user_id=user_id,
                                job_id=job_id_str,
                                prompt=params.get("prompt", job["prompt"]),
                                aspect_ratio=params.get("aspect_ratio", "1:1"),
                                style=params.get("style", "commercial photorealistic"),
                            )
                            out["artifacts"].append(art)
                        elif tool == "generate_video":
                            await video_studio.produce_multi_scene_video()
                        else:
                            raise RuntimeError(f"الأداة غير متاحة: {tool}")
                        used += step_cost
                        break
                    except Exception:
                        if attempt == 1:
                            raise
                        await asyncio.sleep(2)

            await CreditEngine.settle_credits(
                db=db, user_id=UUID(user_id), job_id=UUID(job_id_str), held_amount=held_credits, actual_used=used
            )
            summary = ctx.get("script") or "تم تنفيذ المهمة."
            await db.execute(
                text("UPDATE jobs SET status='COMPLETED', progress_percent=100, actual_credits_charged=:u, completed_at=NOW() WHERE id=:jid"),
                {"u": used, "jid": job_id_str},
            )
            await db.commit()
            out.update(status="COMPLETED", summary=summary)
        except Exception as exc:
            await CreditEngine.settle_credits(
                db=db, user_id=UUID(user_id), job_id=UUID(job_id_str), held_amount=held_credits, actual_used=0
            )
            err = f"فشل التنفيذ وتم استرجاع الرصيد بالكامل: {str(exc)[:250]}"
            await db.execute(
                text("UPDATE jobs SET status='FAILED', error_message=:e, completed_at=NOW() WHERE id=:jid"),
                {"e": err, "jid": job_id_str},
            )
            await db.commit()
            out.update(status="FAILED", summary=err)
    return out


# ===== api/v1/auth_routes =====


auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication & Profile"])


class RegisterInput(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=150)
    preferred_lang: str = Field(default="ar", pattern="^(ar|en)$")


class LoginInput(BaseModel):
    email: EmailStr
    password: str


@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(body: RegisterInput, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(text("SELECT id FROM users WHERE email = :em"), {"em": body.email.lower()})
    if existing.first():
        raise HTTPException(status_code=400, detail="البريد الإلكتروني مسجل مسبقًا")

    plan_res = await db.execute(text("SELECT id, monthly_credits FROM subscription_plans WHERE slug = 'free'"))
    free_plan = plan_res.mappings().first()
    welcome_credits = int(free_plan["monthly_credits"]) if free_plan else 25

    user_res = await db.execute(
        text("""
            INSERT INTO users (email, password_hash, full_name, preferred_lang, credit_balance)
            VALUES (:em, :pw, :name, :lang, :creds)
            RETURNING id, role
        """),
        {
            "em": body.email.lower(),
            "pw": hash_password(body.password),
            "name": body.full_name,
            "lang": body.preferred_lang,
            "creds": welcome_credits,
        },
    )
    new_user = user_res.mappings().first()

    await db.execute(
        text("""
            INSERT INTO credit_ledger (user_id, tx_type, amount, balance_after, description)
            VALUES (:uid, 'SUBSCRIPTION_GRANT', :amt, :bal, 'رصيد الباقة المجانية الترحيبي')
        """),
        {"uid": str(new_user["id"]), "amt": welcome_credits, "bal": welcome_credits},
    )
    await db.commit()

    verify_token = generate_secure_token()
    redis_cli = aioredis.from_url(os.environ.get("REDIS_URL", ""))
    await redis_cli.setex(f"email_verify:{verify_token}", 86400, str(new_user["id"]))
    await redis_cli.aclose()

    access_token = create_access_token(new_user["id"], new_user["role"])
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "verification_required": True,
        "credits": welcome_credits,
    }


@auth_router.post("/login")
async def login_user(body: LoginInput, db: AsyncSession = Depends(get_db)):
    res = await db.execute(
        text("SELECT id, password_hash, role, is_active FROM users WHERE email = :em"),
        {"em": body.email.lower()},
    )
    user = res.mappings().first()
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="بيانات الدخول غير صحيحة")
    if not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="هذا الحساب موقوف من الإدارة")

    token = create_access_token(user["id"], user["role"])
    return {"access_token": token, "token_type": "bearer", "role": user["role"]}


@auth_router.get("/me/ledger")
async def get_profile_and_ledger(
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    ledger_res = await db.execute(
        text("""
            SELECT id, tx_type, amount, balance_after, description, created_at
            FROM credit_ledger
            WHERE user_id = :uid
            ORDER BY created_at DESC
            LIMIT 50
        """),
        {"uid": str(current_user["id"])},
    )
    return {
        "user": {
            "id": str(current_user["id"]),
            "email": current_user["email"],
            "full_name": current_user["full_name"],
            "role": current_user["role"],
            "plan": current_user["plan_slug"],
            "credit_balance": current_user["credit_balance"],
            "reserved_credits": current_user["reserved_credits"],
            "available_credits": current_user["credit_balance"] - current_user["reserved_credits"],
        },
        "transactions": [dict(r) for r in ledger_res.mappings().all()],
    }


# ===== api/v1/agent_routes =====


agent_router = APIRouter(prefix="/api/v1", tags=["Agent & Media Execution"])


class ExecuteRequest(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=4000)
    conversation_id: UUID | None = None
    mode: str = Field(default="auto", pattern="^(auto|image|video|code)$")
    attachments: list[dict] = Field(default_factory=list)


class PresignUploadRequest(BaseModel):
    mime_type: str


@agent_router.post("/media/upload-url")
async def get_presigned_upload_url(
    body: PresignUploadRequest,
    current_user=Depends(get_current_user),
):
    storage = SecureMediaStorage()
    try:
        return storage.create_presigned_upload(user_id=str(current_user["id"]), mime_type=body.mime_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@agent_router.post("/agent/execute")
async def execute_user_command(
    body: ExecuteRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    redis_cli = aioredis.from_url(os.environ.get("REDIS_URL", ""))
    orchestrator = AgentOrchestrator(redis_cli)

    try:
        conv_id = body.conversation_id
        if not conv_id:
            res = await db.execute(
                text("INSERT INTO conversations (user_id, title) VALUES (:uid, :title) RETURNING id"),
                {"uid": str(current_user["id"]), "title": body.prompt[:60]},
            )
            conv_id = res.scalar_one()

        await db.execute(
            text("INSERT INTO messages (conversation_id, role, content) VALUES (:cid, 'user', :content)"),
            {"cid": str(conv_id), "content": body.prompt},
        )
        await db.commit()

        plan = await orchestrator.create_and_validate_plan(
            db=db,
            user_id=current_user["id"],
            conversation_id=conv_id,
            user_prompt=f"[Mode: {body.mode}] {body.prompt}",
            attachments=body.attachments,
        )

        result = await run_job_inline(plan["job_id"])
        if result["status"] == "COMPLETED" and result["summary"]:
            await db.execute(
                text("INSERT INTO messages (conversation_id, role, content) VALUES (:cid, 'assistant', :content)"),
                {"cid": str(conv_id), "content": result["summary"]},
            )
            await db.commit()

        return {**plan, "conversation_id": str(conv_id), "result": result}
    finally:
        await redis_cli.aclose()


@agent_router.get("/media/{media_id}")
async def get_media(media_id: str, db: AsyncSession = Depends(get_db)):
    from fastapi.responses import Response
    if not media_id.isalnum() or len(media_id) > 40:
        raise HTTPException(status_code=404, detail="not found")
    res = await db.execute(text("SELECT mime_type, data FROM media_blobs WHERE id = :i"), {"i": media_id})
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="not found")
    return Response(content=bytes(row[1]), media_type=row[0], headers={"Cache-Control": "private, max-age=86400"})


# ===== api/v1/billing_routes =====


billing_router = APIRouter(prefix="/api/v1/billing", tags=["Subscriptions & Payments"])


class CheckoutRequest(BaseModel):
    plan_slug: str
    billing_cycle: str = "monthly"
    provider: str = "stripe"


@billing_router.get("/plans")
async def list_subscription_plans(db: AsyncSession = Depends(get_db)):
    res = await db.execute(
        text("SELECT * FROM subscription_plans WHERE is_active = TRUE ORDER BY price_monthly_usd ASC")
    )
    return [dict(p) for p in res.mappings().all()]


@billing_router.post("/checkout")
async def create_subscription_checkout(
    body: CheckoutRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    res = await db.execute(
        text("SELECT * FROM subscription_plans WHERE slug = :slug AND is_active = TRUE"),
        {"slug": body.plan_slug},
    )
    plan = res.mappings().first()
    if not plan:
        raise HTTPException(status_code=404, detail="الباقة المطلوبة غير متوفرة")

    price = float(plan["price_yearly_usd"] if body.billing_cycle == "yearly" else plan["price_monthly_usd"])
    if price <= 0:
        raise HTTPException(status_code=400, detail="هذه الباقة مجانية ولا تتطلب عملية دفع")

    frontend_url = os.getenv("FRONTEND_PUBLIC_URL", "http://localhost:3000")
    adapter = PaymentGatewayFactory.get_provider(body.provider)

    return await adapter.create_checkout(
        user_id=str(current_user["id"]),
        user_email=current_user["email"],
        plan_slug=body.plan_slug,
        billing_cycle=body.billing_cycle,
        amount_usd=price,
        success_url=f"{frontend_url}/billing/success",
        cancel_url=f"{frontend_url}/billing/cancel",
    )


async def _activate_paid_subscription(
    db: AsyncSession,
    provider: str,
    provider_tx_id: str,
    user_id: str,
    plan_slug: str,
    billing_cycle: str,
    amount_usd: float,
    raw_event: dict,
) -> None:
    dup = await db.execute(
        text("SELECT id FROM payment_transactions WHERE provider_tx_id = :tx"),
        {"tx": provider_tx_id},
    )
    if dup.first():
        return

    plan_res = await db.execute(text("SELECT * FROM subscription_plans WHERE slug = :s"), {"s": plan_slug})
    plan = plan_res.mappings().first()
    if not plan:
        return

    now = datetime.now(timezone.utc)
    period_days = 365 if billing_cycle == "yearly" else 30
    period_end = now + timedelta(days=period_days)
    granted_credits = int(plan["monthly_credits"]) * (12 if billing_cycle == "yearly" else 1)

    await db.execute(
        text("""
            INSERT INTO payment_transactions (user_id, provider, provider_tx_id, amount_usd, status, raw_payload)
            VALUES (:uid, :prov, :tx, :amt, 'succeeded', CAST(:raw AS jsonb))
        """),
        {
            "uid": user_id,
            "prov": provider,
            "tx": provider_tx_id,
            "amt": amount_usd,
            "raw": json.dumps(raw_event),
        },
    )

    await db.execute(
        text("UPDATE user_subscriptions SET status = 'canceled' WHERE user_id = :uid AND status = 'active'"),
        {"uid": user_id},
    )

    await db.execute(
        text("""
            INSERT INTO user_subscriptions (user_id, plan_id, provider, provider_subscription_id, billing_cycle, status, current_period_start, current_period_end)
            VALUES (:uid, :pid, :prov, :tx, :cycle, 'active', :start, :end)
        """),
        {
            "uid": user_id,
            "pid": str(plan["id"]),
            "prov": provider,
            "tx": provider_tx_id,
            "cycle": billing_cycle,
            "start": now,
            "end": period_end,
        },
    )

    u_res = await db.execute(
        text("UPDATE users SET credit_balance = credit_balance + :add WHERE id = :uid RETURNING credit_balance"),
        {"add": granted_credits, "uid": user_id},
    )
    new_bal = u_res.scalar_one()

    await db.execute(
        text("""
            INSERT INTO credit_ledger (user_id, tx_type, amount, balance_after, description)
            VALUES (:uid, 'SUBSCRIPTION_GRANT', :amt, :bal, :desc)
        """),
        {
            "uid": user_id,
            "amt": granted_credits,
            "bal": new_bal,
            "desc": f"تفعيل باقة {plan['name_ar']} ({billing_cycle})",
        },
    )
    await db.commit()


@billing_router.post("/webhooks/stripe")
async def stripe_webhook_handler(
    request: Request,
    stripe_signature: str = Header(default="", alias="Stripe-Signature"),
    db: AsyncSession = Depends(get_db),
):
    raw_body = await request.body()
    if not PaymentGatewayFactory.verify_stripe_signature(raw_body, stripe_signature):
        raise HTTPException(status_code=400, detail="Invalid Stripe signature")

    event = json.loads(raw_body)
    if event.get("type") == "checkout.session.completed":
        session = event["data"]["object"]
        meta = session.get("metadata", {})
        await _activate_paid_subscription(
            db=db,
            provider="stripe",
            provider_tx_id=session["id"],
            user_id=meta["user_id"],
            plan_slug=meta["plan_slug"],
            billing_cycle=meta.get("billing_cycle", "monthly"),
            amount_usd=float(session.get("amount_total", 0)) / 100.0,
            raw_event=event,
        )
    return {"received": True}


# ===== api/v1/admin_routes =====


admin_router = APIRouter(prefix="/api/v1/admin", tags=["Super Admin Control Plane"])


async def _write_audit_log(
    db: AsyncSession,
    actor_id: UUID,
    action: str,
    target_entity: str,
    target_id: str,
    before_state: dict | None,
    after_state: dict | None,
    ip: str | None,
):
    await db.execute(
        text("""
            INSERT INTO audit_logs (actor_id, action, target_entity, target_id, before_state, after_state, ip_address)
            VALUES (:actor, :act, :ent, :tid, CAST(:bef AS jsonb), CAST(:aft AS jsonb), CAST(:ip AS inet))
        """),
        {
            "actor": str(actor_id),
            "act": action,
            "ent": target_entity,
            "tid": target_id,
            "bef": json.dumps(before_state, default=str) if before_state else None,
            "aft": json.dumps(after_state, default=str) if after_state else None,
            "ip": ip,
        },
    )


@admin_router.get("/overview")
async def get_admin_dashboard_overview(
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_admin_permission("view_analytics")),
):
    stats_res = await db.execute(
        text("""
            SELECT
                (SELECT COUNT(*) FROM users) AS total_users,
                (SELECT COUNT(*) FROM user_subscriptions WHERE status = 'active') AS active_subscriptions,
                (SELECT COALESCE(SUM(amount_usd), 0) FROM payment_transactions WHERE status = 'succeeded') AS gross_revenue_usd,
                (SELECT COALESCE(SUM(actual_infra_cost_usd), 0) FROM jobs WHERE status = 'COMPLETED') AS total_ai_cost_usd,
                (SELECT COUNT(*) FROM jobs WHERE status = 'FAILED') AS failed_jobs_count
        """)
    )
    metrics = dict(stats_res.mappings().first())
    metrics["net_profit_usd"] = round(float(metrics["gross_revenue_usd"]) - float(metrics["total_ai_cost_usd"]), 4)

    redis_cli = aioredis.from_url(os.environ.get("REDIS_URL", ""))
    default_q_len = await redis_cli.llen("default")
    priority_q_len = await redis_cli.llen("high_priority")
    await redis_cli.aclose()

    disk = shutil.disk_usage("/")
    telemetry = {
        "cpu_percent": 0,
        "ram_percent": 0,
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "redis_default_queue": default_q_len,
        "redis_priority_queue": priority_q_len,
    }

    return {"metrics": metrics, "telemetry": telemetry}


class CreditAdjustmentInput(BaseModel):
    amount: int
    reason: str


@admin_router.post("/users/{target_user_id}/credits")
async def adjust_user_credits(
    target_user_id: UUID,
    body: CreditAdjustmentInput,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_admin_permission("manage_users")),
):
    res = await db.execute(
        text("SELECT credit_balance FROM users WHERE id = :uid FOR UPDATE"),
        {"uid": str(target_user_id)},
    )
    row = res.first()
    if not row:
        raise HTTPException(status_code=404, detail="المستخدم غير موجود")

    old_bal = int(row[0])
    new_bal = max(0, old_bal + body.amount)

    await db.execute(
        text("UPDATE users SET credit_balance = :nb WHERE id = :uid"),
        {"nb": new_bal, "uid": str(target_user_id)},
    )
    await db.execute(
        text("""
            INSERT INTO credit_ledger (user_id, tx_type, amount, balance_after, description)
            VALUES (:uid, 'ADMIN_ADJUSTMENT', :amt, :bal, :desc)
        """),
        {"uid": str(target_user_id), "amt": body.amount, "bal": new_bal, "desc": body.reason},
    )
    await _write_audit_log(
        db=db,
        actor_id=admin["id"],
        action="ADJUST_USER_CREDITS",
        target_entity="users",
        target_id=str(target_user_id),
        before_state={"credit_balance": old_bal},
        after_state={"credit_balance": new_bal, "reason": body.reason},
        ip=request.client.host if request.client else None,
    )
    await db.commit()
    return {"user_id": str(target_user_id), "new_balance": new_bal}


@admin_router.get("/audit-logs")
async def list_audit_logs(
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_admin_permission("view_audit")),
):
    res = await db.execute(
        text("""
            SELECT a.*, u.email AS actor_email
            FROM audit_logs a
            JOIN users u ON u.id = a.actor_id
            ORDER BY a.created_at DESC
            LIMIT 100
        """)
    )
    return [dict(r) for r in res.mappings().all()]


# ===== main =====


app = FastAPI(
    title="All-in-One Agentic AI Platform API",
    version="1.0.0",
    docs_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ALLOWED_ORIGINS", "*").split(","),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(Exception)
async def _debug_unhandled(request: Request, exc: Exception):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=500, content={"detail": "internal error"})


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    client_ip = request.client.host if request.client else "unknown"
    redis_url = os.getenv("REDIS_URL")
    if redis_url:
        redis_cli = aioredis.from_url(redis_url)
        try:
            bucket_key = f"rl:{client_ip}:{int(time.time() // 60)}"
            req_count = await redis_cli.incr(bucket_key)
            if req_count == 1:
                await redis_cli.expire(bucket_key, 60)
            if req_count > 120:
                raise HTTPException(status_code=429, detail="تجاوزت الحد المسموح من الطلبات في الدقيقة")
        finally:
            await redis_cli.aclose()

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    return response


app.include_router(auth_router)
app.include_router(agent_router)
app.include_router(billing_router)
app.include_router(admin_router)


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "all-in-one-ai-platform"}


_seeded = False


@app.middleware("http")
async def seed_admin_once(request: Request, call_next):
    """Creates the super admin from ADMIN_EMAIL / ADMIN_PASSWORD env vars on first request."""
    global _seeded
    if not _seeded:
        _seeded = True
        email, pw = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
        if email and pw:
            try:
                from sqlalchemy import text
                async with AsyncSessionLocal() as db:
                    r = await db.execute(text("SELECT id, password_hash FROM users WHERE email = :e"), {"e": email.lower()})
                    existing = r.mappings().first()
                    if existing:
                        try:
                            same = verify_password(pw, existing["password_hash"])
                        except Exception:
                            same = False
                        if not same:
                            await db.execute(
                                text("UPDATE users SET password_hash = :p, role = 'SUPER_ADMIN', is_active = TRUE WHERE email = :e"),
                                {"e": email.lower(), "p": hash_password(pw)},
                            )
                            await db.commit()
                    else:
                        await db.execute(
                            text("INSERT INTO users (email, password_hash, full_name, role, credit_balance, is_email_verified) VALUES (:e, :p, 'Super Admin', 'SUPER_ADMIN', 100000, TRUE)"),
                            {"e": email.lower(), "p": hash_password(pw)},
                        )
                        await db.commit()
            except Exception:
                _seeded = False
    return await call_next(request)


@app.get("/api/v1/health")
async def health_v1():
    return {"status": "healthy"}



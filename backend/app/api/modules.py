import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.models.provider_module import ProviderModule
from app.schemas.all_schemas import ModuleCreate, ModuleResponse, ModuleUpdate
from app.providers.registry import ProviderRegistry

router = APIRouter(prefix="/modules", tags=["Modules & AI Providers"])

@router.get("", response_model=List[ModuleResponse])
async def list_modules(db: AsyncSession = Depends(get_db)):
    """Returns all registered AI provider modules across all categories."""
    # Ensure builtins are seeded
    await ProviderRegistry.seed_builtin_modules(db)
    result = await db.execute(select(ProviderModule).order_by(ProviderModule.created_at))
    return result.scalars().all()

@router.post("", response_model=ModuleResponse)
async def create_module(data: ModuleCreate, db: AsyncSession = Depends(get_db)):
    """Creates a new custom AI provider module."""
    cat = data.category.lower()
    if cat not in ["image", "tts", "sfx", "llm"]:
        raise HTTPException(status_code=400, detail="Invalid category. Must be 'image', 'tts', 'sfx', or 'llm'")

    # If the user sets this new module to active, deactivate existing ones in this category
    if data.is_active:
        result = await db.execute(select(ProviderModule).where(ProviderModule.category == cat))
        for existing in result.scalars().all():
            existing.is_active = False

    module = ProviderModule(
        id=str(uuid.uuid4()),
        name=data.name.strip(),
        category=cat,
        provider_type=data.provider_type,
        endpoint=data.endpoint.strip() if data.endpoint else None,
        model_name=data.model_name.strip() if data.model_name else None,
        api_key=data.api_key.strip() if data.api_key else None,
        parameters=data.parameters,
        description=data.description or "",
        is_active=bool(data.is_active),
        is_builtin=False
    )
    db.add(module)
    await db.commit()
    await db.refresh(module)

    if module.is_active:
        ProviderRegistry.apply_module(module)

    return module

@router.post("/{id}/activate", response_model=ModuleResponse)
async def activate_module(id: str, db: AsyncSession = Depends(get_db)):
    """Activates the specified module and deactivates all others in its category."""
    result = await db.execute(select(ProviderModule).where(ProviderModule.id == id))
    module = result.scalar_one_or_none()
    if not module:
        raise HTTPException(status_code=404, detail="Module not found")

    # Deactivate other modules in this category
    cat_result = await db.execute(select(ProviderModule).where(ProviderModule.category == module.category))
    for m in cat_result.scalars().all():
        m.is_active = (m.id == module.id)

    module.is_active = True
    await db.commit()
    await db.refresh(module)

    # Immediately apply in memory
    ProviderRegistry.apply_module(module)

    return module

@router.patch("/{id}", response_model=ModuleResponse)
async def update_module(id: str, data: ModuleUpdate, db: AsyncSession = Depends(get_db)):
    """Updates configuration for a module (e.g. API key, endpoint, model name)."""
    result = await db.execute(select(ProviderModule).where(ProviderModule.id == id))
    module = result.scalar_one_or_none()
    if not module:
        raise HTTPException(status_code=404, detail="Module not found")

    if data.name is not None: module.name = data.name.strip()
    if data.endpoint is not None: module.endpoint = data.endpoint.strip() if data.endpoint else None
    if data.model_name is not None: module.model_name = data.model_name.strip() if data.model_name else None
    if data.api_key is not None: module.api_key = data.api_key.strip() if data.api_key else None
    if data.parameters is not None: module.parameters = data.parameters
    if data.description is not None: module.description = data.description
    if data.is_active is not None and data.is_active:
        cat_result = await db.execute(select(ProviderModule).where(ProviderModule.category == module.category))
        for m in cat_result.scalars().all():
            m.is_active = (m.id == module.id)
        module.is_active = True

    await db.commit()
    await db.refresh(module)

    if module.is_active:
        ProviderRegistry.apply_module(module)

    return module

@router.delete("/{id}")
async def delete_module(id: str, db: AsyncSession = Depends(get_db)):
    """Deletes a custom module. Built-in modules cannot be deleted."""
    result = await db.execute(select(ProviderModule).where(ProviderModule.id == id))
    module = result.scalar_one_or_none()
    if not module:
        raise HTTPException(status_code=404, detail="Module not found")

    if module.is_builtin:
        raise HTTPException(status_code=400, detail="Cannot delete built-in system modules. You can deactivate them instead.")

    was_active = module.is_active
    cat = module.category

    await db.delete(module)
    await db.commit()

    # If the deleted module was active, fall back to the built-in default for this category
    if was_active:
        fallback_result = await db.execute(
            select(ProviderModule)
            .where(ProviderModule.category == cat, ProviderModule.is_builtin == True)
        )
        fallback = fallback_result.scalars().first()
        if fallback:
            fallback.is_active = True
            await db.commit()
            ProviderRegistry.apply_module(fallback)

    return {"status": "deleted", "id": id}

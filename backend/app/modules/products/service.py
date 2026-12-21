import csv
import io
import logging
import re
from typing import List, Optional, Tuple, Dict, Any
from decimal import Decimal, ROUND_HALF_UP
import httpx
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from sqlalchemy import func, or_, and_

from app.modules.products.models import Product, ProductVariant, ProductCostHistory
from app.modules.orders.models import Order, OrderItem
from app.core.redis import get_cache, set_cache, delete_cache, delete_cache_prefix
from app.modules.products.schemas import (
    ProductCreate,
    ProductUpdate,
    ProductVariantCreate,
    ProductVariantUpdate,
    ProductCostUpdate,
    CostCoverageStats,
    BulkCostUploadRequest,
    BulkCostUploadResult,
    WooCommerceProductSyncRequest,
    WooCommerceProductSyncResponse,
    BulkMarginRuleRequest,
    BulkMarginRuleResponse,
    OrderCatalogBootstrapResponse,
)

logger = logging.getLogger("product_service")

WC_COGS_META_KEYS = (
    "_wc_cog_cost",
    "_alg_wc_cog_cost",
    "_purchase_price",
    "cost_price",
    "_cogs_value",
    "_cost",
    "cogs",
)


def _strip_html(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = re.sub(r"<[^>]+>", " ", str(raw))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:500] if cleaned else None


def _parse_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        cleaned = str(val).strip().replace(",", "")
        d = Decimal(cleaned)
        return d if d >= Decimal("0") else None
    except Exception:
        return None


def _extract_wc_cogs(meta_data: Any) -> Optional[Decimal]:
    if not isinstance(meta_data, list):
        return None
    for entry in meta_data:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip().lower()
        if key in WC_COGS_META_KEYS:
            parsed = _parse_decimal(entry.get("value"))
            if parsed is not None and parsed > Decimal("0"):
                return parsed.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return None


def _no_profit_condition():
    """Nothing is left of the selling price, which usually means the cost was typed in wrong."""
    unit_cost = (
        Product.cost_price + func.coalesce(Product.packaging_cost, 0) + func.coalesce(Product.handling_cost, 0)
    )
    return and_(Product.cost_price > 0, Product.regular_price > 0, unit_cost >= Product.regular_price)


class ProductService:
    @staticmethod
    async def _invalidate_product_caches(tenant_id: str) -> None:
        """Evict product coverage, overview, orders KPI, and P&L caches immediately."""
        try:
            await delete_cache(f"products:coverage:{tenant_id}")
            await delete_cache(f"orders:kpis:{tenant_id}")
            await delete_cache_prefix(f"overview:{tenant_id}:")
            await delete_cache_prefix(f"pnl:summary:{tenant_id}:")
        except Exception as e:
            logger.warning(f"Cache invalidation warning for tenant {tenant_id}: {e}")

    @staticmethod
    async def _run_cogs_backfill(db: AsyncSession, tenant_id: str) -> int:
        """Recalculate historical uncosted orders immediately after COGS updates."""
        try:
            from app.modules.orders.sync import OrderSyncQueueService

            result = await OrderSyncQueueService.retroactive_cogs_backfill(db, tenant_id)
            return int(result.get("orders_recalculated", 0))
        except Exception as e:
            logger.warning(f"Retroactive COGS backfill warning for tenant {tenant_id}: {e}")
            return 0

    @staticmethod
    def _compute_product_metrics(product: Product) -> dict:
        """Helper to calculate unit gross profit and margin percentage."""
        has_cost = product.cost_price is not None and product.cost_price > Decimal("0.00")
        unit_gross_profit = None
        margin_percentage = None

        if has_cost and product.regular_price is not None:
            total_unit_cost = (
                product.cost_price
                + (product.packaging_cost or Decimal("0.00"))
                + (product.handling_cost or Decimal("0.00"))
            )
            unit_gross_profit = product.regular_price - total_unit_cost
            if product.regular_price > Decimal("0.00"):
                margin_percentage = round(
                    (unit_gross_profit / product.regular_price) * Decimal("100"), 2
                )

        return {
            "has_cost": has_cost,
            "unit_gross_profit": unit_gross_profit,
            "margin_percentage": margin_percentage,
        }

    @staticmethod
    async def create_product(
        db: AsyncSession, tenant_id: str, product_in: ProductCreate
    ) -> Product:
        # Check SKU collision if provided
        if product_in.sku:
            existing = await db.execute(
                select(Product).where(
                    Product.tenant_id == tenant_id, Product.sku == product_in.sku
                )
            )
            if existing.scalars().first():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"A product with SKU '{product_in.sku}' already exists in this workspace.",
                )

        product = Product(
            tenant_id=tenant_id,
            name=product_in.name,
            sku=product_in.sku,
            category=product_in.category,
            description=product_in.description,
            image_url=product_in.image_url,
            regular_price=product_in.regular_price,
            cost_price=product_in.cost_price,
            packaging_cost=product_in.packaging_cost,
            handling_cost=product_in.handling_cost,
            is_active=product_in.is_active,
        )
        db.add(product)
        await db.flush()

        # Add variants if any
        if product_in.variants:
            for v_in in product_in.variants:
                variant = ProductVariant(
                    tenant_id=tenant_id,
                    product_id=product.id,
                    name=v_in.name,
                    sku=v_in.sku,
                    price=v_in.price or product.regular_price,
                    cost_price=v_in.cost_price or product.cost_price,
                    stock_quantity=v_in.stock_quantity,
                    attributes=v_in.attributes,
                    is_active=v_in.is_active,
                )
                db.add(variant)

        # Initial Cost History Entry if cost_price was provided
        if product_in.cost_price is not None:
            history = ProductCostHistory(
                tenant_id=tenant_id,
                product_id=product.id,
                old_cost_price=None,
                new_cost_price=product_in.cost_price,
                reason="Initial cost price setup",
            )
            db.add(history)

        await db.commit()
        if product_in.cost_price is not None and product_in.cost_price > Decimal("0"):
            await ProductService._run_cogs_backfill(db, tenant_id)
        await ProductService._invalidate_product_caches(tenant_id)

        # Fetch with relationships loaded
        return await ProductService.get_product_detail(db, tenant_id, product.id)

    @staticmethod
    async def get_product_detail(
        db: AsyncSession, tenant_id: str, product_id: str
    ) -> Product:
        result = await db.execute(
            select(Product)
            .where(Product.id == product_id, Product.tenant_id == tenant_id)
            .options(
                selectinload(Product.variants),
                selectinload(Product.cost_history),
            )
            # Re-read variants & cost history from the database even if this session already loaded the product,
            # otherwise the response right after a cost update / variant add shows stale lists.
            .execution_options(populate_existing=True)
        )
        product = result.scalars().first()
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found in this workspace",
            )

        # Attach computed fields
        metrics = ProductService._compute_product_metrics(product)
        for k, v in metrics.items():
            setattr(product, k, v)

        return product

    @staticmethod
    async def list_products(
        db: AsyncSession,
        tenant_id: str,
        search: Optional[str] = None,
        category: Optional[str] = None,
        has_cost: Optional[bool] = None,
        is_active: Optional[bool] = None,
        skip: int = 0,
        limit: int = 50,
        no_profit: bool = False,
    ) -> Tuple[List[Product], int]:
        query = select(Product).where(Product.tenant_id == tenant_id)

        if search:
            search_filter = f"%{search}%"
            query = query.where(
                or_(
                    Product.name.ilike(search_filter),
                    Product.sku.ilike(search_filter),
                )
            )

        if category:
            query = query.where(Product.category == category)

        if is_active is not None:
            query = query.where(Product.is_active == is_active)

        if has_cost is True:
            query = query.where(Product.cost_price.isnot(None), Product.cost_price > 0)
        elif has_cost is False:
            query = query.where(or_(Product.cost_price.is_(None), Product.cost_price == 0))

        if no_profit:
            query = query.where(_no_profit_condition())

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_res = await db.execute(count_query)
        total = total_res.scalar() or 0

        # Fetch paginated items
        result = await db.execute(
            # The id settles ties, so products of the same name never repeat or go missing between pages
            query.order_by(Product.name.asc(), Product.id.asc()).offset(skip).limit(limit)
        )
        products = list(result.scalars().all())

        # Single grouped query to attach sold_units & order_count per product
        sold_by_pid: Dict[str, Tuple[int, int]] = {}
        sold_by_sku: Dict[str, Tuple[int, int]] = {}
        sold_by_name: Dict[str, Tuple[int, int]] = {}
        if products:
            sales_stmt = (
                select(
                    OrderItem.product_id,
                    OrderItem.sku,
                    OrderItem.product_name,
                    func.coalesce(func.sum(OrderItem.quantity), 0).label("units"),
                    func.count(func.distinct(OrderItem.order_id)).label("orders"),
                )
                .join(Order, OrderItem.order_id == Order.id)
                .where(Order.tenant_id == tenant_id)
                .group_by(OrderItem.product_id, OrderItem.sku, OrderItem.product_name)
            )
            sales_res = await db.execute(sales_stmt)
            for row in sales_res.all():
                u = int(row.units or 0)
                oc = int(row.orders or 0)
                if row.product_id:
                    prev = sold_by_pid.get(row.product_id, (0, 0))
                    sold_by_pid[row.product_id] = (prev[0] + u, prev[1] + oc)
                if row.sku:
                    sk = row.sku.strip().lower()
                    prev = sold_by_sku.get(sk, (0, 0))
                    sold_by_sku[sk] = (prev[0] + u, prev[1] + oc)
                if row.product_name:
                    nm = row.product_name.strip().lower()
                    prev = sold_by_name.get(nm, (0, 0))
                    sold_by_name[nm] = (prev[0] + u, prev[1] + oc)

        # Attach computed metrics
        for p in products:
            metrics = ProductService._compute_product_metrics(p)
            for k, v in metrics.items():
                setattr(p, k, v)
            units, oc = sold_by_pid.get(p.id, (0, 0))
            if units == 0 and p.sku:
                units, oc = sold_by_sku.get(p.sku.strip().lower(), (0, 0))
            if units == 0 and p.name:
                units, oc = sold_by_name.get(p.name.strip().lower(), (0, 0))
            setattr(p, "sold_units", units)
            setattr(p, "order_count", oc)

        # Float sold products missing cost to the top so merchants prioritize revenue-impacting COGS
        products.sort(
            key=lambda p: (
                0 if (not getattr(p, "has_cost", False) and getattr(p, "sold_units", 0) > 0) else 1,
                -getattr(p, "sold_units", 0),
                (p.name or "").lower(),
            )
        )

        return products, total

    @staticmethod
    async def list_products_paginated(
        db: AsyncSession, tenant_id: str, page: int = 1, page_size: int = 50, **filters: Any
    ) -> dict:
        """One page of products, plus how many match in total and all categories for the filter."""
        items, total = await ProductService.list_products(
            db, tenant_id, skip=(page - 1) * page_size, limit=page_size, **filters
        )
        total_pages = max(1, -(-total // page_size))
        if page > total_pages:  # The last page may have emptied since it was opened
            page = total_pages
            items, total = await ProductService.list_products(
                db, tenant_id, skip=(page - 1) * page_size, limit=page_size, **filters
            )
        categories = await db.execute(
            select(Product.category)
            .where(Product.tenant_id == tenant_id, Product.category.isnot(None), Product.category != "")
            .distinct()
            .order_by(Product.category)
        )
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "categories": list(categories.scalars().all()),
        }

    @staticmethod
    async def update_product(
        db: AsyncSession, tenant_id: str, product_id: str, update_in: ProductUpdate
    ) -> Product:
        product = await ProductService.get_product_detail(db, tenant_id, product_id)

        # Check if cost price is being changed
        if (
            update_in.cost_price is not None
            and update_in.cost_price != product.cost_price
        ):
            history = ProductCostHistory(
                tenant_id=tenant_id,
                product=product,
                old_cost_price=product.cost_price,
                new_cost_price=update_in.cost_price,
                reason="Cost price updated via product edit",
            )
            db.add(history)
            product.cost_price = update_in.cost_price

        # Update other fields
        for field in [
            "name",
            "sku",
            "category",
            "description",
            "image_url",
            "regular_price",
            "packaging_cost",
            "handling_cost",
            "is_active",
        ]:
            val = getattr(update_in, field)
            if val is not None:
                setattr(product, field, val)

        await db.commit()
        if update_in.cost_price is not None and update_in.cost_price > Decimal("0"):
            await ProductService._run_cogs_backfill(db, tenant_id)
        await ProductService._invalidate_product_caches(tenant_id)
        return await ProductService.get_product_detail(db, tenant_id, product_id)

    @staticmethod
    async def update_cost_price(
        db: AsyncSession, tenant_id: str, product_id: str, cost_in: ProductCostUpdate
    ) -> Product:
        product = await ProductService.get_product_detail(db, tenant_id, product_id)

        if cost_in.variant_id:
            # Update variant cost
            var_res = await db.execute(
                select(ProductVariant).where(
                    ProductVariant.id == cost_in.variant_id,
                    ProductVariant.product_id == product_id,
                    ProductVariant.tenant_id == tenant_id,
                )
            )
            variant = var_res.scalars().first()
            if not variant:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Variant not found for this product",
                )

            old_cost = variant.cost_price
            variant.cost_price = cost_in.new_cost_price
            history = ProductCostHistory(
                tenant_id=tenant_id,
                product_id=product.id,
                variant_id=variant.id,
                old_cost_price=old_cost,
                new_cost_price=cost_in.new_cost_price,
                reason=cost_in.reason or f"Cost updated for variant {variant.name}",
            )
            db.add(history)
        else:
            # Update base product cost
            old_cost = product.cost_price
            product.cost_price = cost_in.new_cost_price
            history = ProductCostHistory(
                tenant_id=tenant_id,
                product_id=product.id,
                old_cost_price=old_cost,
                new_cost_price=cost_in.new_cost_price,
                reason=cost_in.reason or "Direct cost price update",
            )
            db.add(history)

        await db.commit()
        if cost_in.new_cost_price > Decimal("0"):
            await ProductService._run_cogs_backfill(db, tenant_id)
        await ProductService._invalidate_product_caches(tenant_id)
        return await ProductService.get_product_detail(db, tenant_id, product_id)

    @staticmethod
    async def delete_product(db: AsyncSession, tenant_id: str, product_id: str) -> dict:
        product = await ProductService.get_product_detail(db, tenant_id, product_id)
        await db.delete(product)
        await db.commit()
        await ProductService._invalidate_product_caches(tenant_id)
        return {"message": f"Product '{product.name}' deleted successfully"}

    @staticmethod
    async def add_variant(
        db: AsyncSession,
        tenant_id: str,
        product_id: str,
        variant_in: ProductVariantCreate,
    ) -> ProductVariant:
        product = await ProductService.get_product_detail(db, tenant_id, product_id)

        variant = ProductVariant(
            tenant_id=tenant_id,
            product_id=product.id,
            name=variant_in.name,
            sku=variant_in.sku,
            price=variant_in.price or product.regular_price,
            cost_price=variant_in.cost_price or product.cost_price,
            stock_quantity=variant_in.stock_quantity,
            attributes=variant_in.attributes,
            is_active=variant_in.is_active,
        )
        db.add(variant)
        await db.commit()
        await db.refresh(variant)
        return variant

    @staticmethod
    async def update_variant(
        db: AsyncSession,
        tenant_id: str,
        product_id: str,
        variant_id: str,
        update_in: ProductVariantUpdate,
    ) -> ProductVariant:
        result = await db.execute(
            select(ProductVariant).where(
                ProductVariant.id == variant_id,
                ProductVariant.product_id == product_id,
                ProductVariant.tenant_id == tenant_id,
            )
        )
        variant = result.scalars().first()
        if not variant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Variant not found",
            )

        # If cost price changes, record history
        if (
            update_in.cost_price is not None
            and update_in.cost_price != variant.cost_price
        ):
            history = ProductCostHistory(
                tenant_id=tenant_id,
                product_id=product_id,
                variant_id=variant.id,
                old_cost_price=variant.cost_price,
                new_cost_price=update_in.cost_price,
                reason=f"Variant '{variant.name}' cost updated",
            )
            db.add(history)

        for field in [
            "name",
            "sku",
            "price",
            "cost_price",
            "stock_quantity",
            "attributes",
            "is_active",
        ]:
            val = getattr(update_in, field)
            if val is not None:
                setattr(variant, field, val)

        await db.commit()
        await db.refresh(variant)
        return variant

    @staticmethod
    async def delete_variant(
        db: AsyncSession, tenant_id: str, product_id: str, variant_id: str
    ) -> dict:
        result = await db.execute(
            select(ProductVariant).where(
                ProductVariant.id == variant_id,
                ProductVariant.product_id == product_id,
                ProductVariant.tenant_id == tenant_id,
            )
        )
        variant = result.scalars().first()
        if not variant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Variant not found",
            )

        await db.delete(variant)
        await db.commit()
        return {"message": "Variant deleted successfully"}

    @staticmethod
    async def get_cost_coverage_stats(
        db: AsyncSession, tenant_id: str
    ) -> CostCoverageStats:
        cache_key = f"products:coverage:{tenant_id}"
        cached = await get_cache(cache_key)
        if cached:
            try:
                return CostCoverageStats(**cached)
            except Exception:
                pass

        # 1. Total products
        total_p_res = await db.execute(
            select(func.count(Product.id)).where(Product.tenant_id == tenant_id)
        )
        total_products = total_p_res.scalar() or 0

        # 2. Products with cost
        with_cost_res = await db.execute(
            select(func.count(Product.id)).where(
                Product.tenant_id == tenant_id,
                Product.cost_price.isnot(None),
                Product.cost_price > 0,
            )
        )
        products_with_cost = with_cost_res.scalar() or 0

        no_profit_res = await db.execute(
            select(func.count(Product.id)).where(Product.tenant_id == tenant_id, _no_profit_condition())
        )

        # 3. Variants stats
        total_v_res = await db.execute(
            select(func.count(ProductVariant.id)).where(
                ProductVariant.tenant_id == tenant_id
            )
        )
        total_variants = total_v_res.scalar() or 0

        v_with_cost_res = await db.execute(
            select(func.count(ProductVariant.id)).where(
                ProductVariant.tenant_id == tenant_id,
                ProductVariant.cost_price.isnot(None),
                ProductVariant.cost_price > 0,
            )
        )
        variants_with_cost = v_with_cost_res.scalar() or 0

        products_missing_cost = total_products - products_with_cost
        coverage_pct = (
            round((products_with_cost / total_products) * 100, 2)
            if total_products > 0
            else 0.0
        )

        stats = CostCoverageStats(
            total_products=total_products,
            products_with_cost=products_with_cost,
            products_missing_cost=products_missing_cost,
            cost_coverage_percentage=coverage_pct,
            products_without_profit=no_profit_res.scalar() or 0,
            total_variants=total_variants,
            variants_with_cost=variants_with_cost,
        )
        await set_cache(cache_key, stats.model_dump(mode="json"), ttl_seconds=180)
        return stats

    @staticmethod
    async def bulk_update_costs(
        db: AsyncSession, tenant_id: str, bulk_in: BulkCostUploadRequest
    ) -> BulkCostUploadResult:
        updated = 0
        errors = []

        # Preload tenant products & variants for fast O(1) batch matching (1,000+ rows safe)
        prod_res = await db.execute(select(Product).where(Product.tenant_id == tenant_id))
        products = prod_res.scalars().all()
        prod_by_sku = {p.sku.strip().lower(): p for p in products if p.sku}
        prod_by_name = {p.name.strip().lower(): p for p in products if p.name}

        var_res = await db.execute(
            select(ProductVariant).where(ProductVariant.tenant_id == tenant_id)
        )
        variants = var_res.scalars().all()
        var_by_sku = {v.sku.strip().lower(): v for v in variants if v.sku}

        for item in bulk_in.items:
            sku = item.sku.strip() if item.sku else ""
            pname = item.product_name.strip() if item.product_name else ""
            if not sku and not pname:
                continue

            # 1. Check matching variant SKU first
            variant = var_by_sku.get(sku.lower()) if sku else None
            if variant:
                old_cost = variant.cost_price
                variant.cost_price = item.cost_price
                db.add(
                    ProductCostHistory(
                        tenant_id=tenant_id,
                        product_id=variant.product_id,
                        variant_id=variant.id,
                        old_cost_price=old_cost,
                        new_cost_price=item.cost_price,
                        reason=item.reason or "Bulk CSV cost upload",
                    )
                )
                updated += 1
                continue

            # 2. Check base product by SKU, then fallback to case-insensitive product_name
            product = prod_by_sku.get(sku.lower()) if sku else None
            if not product and pname:
                product = prod_by_name.get(pname.lower())

            if product:
                old_cost = product.cost_price
                product.cost_price = item.cost_price
                if item.packaging_cost is not None:
                    product.packaging_cost = item.packaging_cost
                if item.handling_cost is not None:
                    product.handling_cost = item.handling_cost

                db.add(
                    ProductCostHistory(
                        tenant_id=tenant_id,
                        product_id=product.id,
                        old_cost_price=old_cost,
                        new_cost_price=item.cost_price,
                        reason=item.reason or "Bulk CSV cost upload",
                    )
                )
                updated += 1
            else:
                identifier = sku or pname
                errors.append(
                    {"sku": identifier, "error": f"'{identifier}' not found in catalog."}
                )

        await db.commit()
        orders_recalculated = 0
        if updated > 0 and bulk_in.auto_backfill_orders:
            orders_recalculated = await ProductService._run_cogs_backfill(db, tenant_id)
        await ProductService._invalidate_product_caches(tenant_id)

        return BulkCostUploadResult(
            updated_count=updated,
            failed_count=len(errors),
            orders_recalculated=orders_recalculated,
            errors=errors,
        )

    @staticmethod
    async def export_cost_template_csv(
        db: AsyncSession, tenant_id: str, missing_only: bool = True
    ) -> str:
        """Generate an Excel-ready CSV template populated with the tenant's actual catalog."""
        query = (
            select(Product)
            .where(Product.tenant_id == tenant_id, Product.is_active == True)
            .options(selectinload(Product.variants))
            .order_by(Product.name.asc())
        )
        if missing_only:
            query = query.where(or_(Product.cost_price.is_(None), Product.cost_price == 0))

        res = await db.execute(query)
        products = res.scalars().all()

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "sku",
                "product_name",
                "category",
                "selling_price",
                "cost_price",
                "packaging_cost",
                "handling_cost",
                "reason",
            ]
        )

        for p in products:
            writer.writerow(
                [
                    p.sku or "",
                    p.name,
                    p.category or "",
                    f"{Decimal(p.regular_price or 0):.2f}",
                    f"{Decimal(p.cost_price):.2f}" if p.cost_price is not None else "",
                    f"{Decimal(p.packaging_cost or 0):.2f}",
                    f"{Decimal(p.handling_cost or 0):.2f}",
                    "Excel bulk cost update",
                ]
            )
            for v in p.variants or []:
                if missing_only and v.cost_price is not None and v.cost_price > 0:
                    continue
                if v.sku and v.sku != p.sku:
                    writer.writerow(
                        [
                            v.sku,
                            f"{p.name} - {v.name}",
                            p.category or "",
                            f"{Decimal(v.price or p.regular_price or 0):.2f}",
                            f"{Decimal(v.cost_price):.2f}" if v.cost_price is not None else "",
                            f"{Decimal(p.packaging_cost or 0):.2f}",
                            f"{Decimal(p.handling_cost or 0):.2f}",
                            "Excel bulk variant cost update",
                        ]
                    )

        return buf.getvalue()

    @staticmethod
    async def apply_bulk_margin_rule(
        db: AsyncSession, tenant_id: str, rule_in: BulkMarginRuleRequest
    ) -> BulkMarginRuleResponse:
        """
        Apply a default COGS % of selling price (+ optional packaging/handling) across
        all uncosted (or category-filtered) products for 10-second onboarding at scale.
        """
        query = select(Product).where(
            Product.tenant_id == tenant_id,
            Product.is_active == True,
        )
        if rule_in.category:
            query = query.where(Product.category == rule_in.category)
        if rule_in.only_missing_cost:
            query = query.where(or_(Product.cost_price.is_(None), Product.cost_price == 0))

        res = await db.execute(query)
        products = res.scalars().all()

        updated_count = 0
        skipped_count = 0
        pct = Decimal(str(rule_in.cost_percent_of_price))
        reason = (
            rule_in.reason
            or f"Bulk margin rule ({pct}% of selling price)"
            + (f" [{rule_in.category}]" if rule_in.category else "")
        )

        for p in products:
            selling = Decimal(p.regular_price or 0)
            if selling <= Decimal("0"):
                skipped_count += 1
                continue

            new_cost = ((selling * pct) / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            old_cost = p.cost_price
            p.cost_price = new_cost
            if rule_in.packaging_cost is not None:
                p.packaging_cost = rule_in.packaging_cost
            if rule_in.handling_cost is not None:
                p.handling_cost = rule_in.handling_cost

            db.add(
                ProductCostHistory(
                    tenant_id=tenant_id,
                    product_id=p.id,
                    old_cost_price=old_cost,
                    new_cost_price=new_cost,
                    reason=reason,
                )
            )
            updated_count += 1

        await db.commit()
        orders_recalculated = 0
        if updated_count > 0 and rule_in.auto_backfill_orders:
            orders_recalculated = await ProductService._run_cogs_backfill(db, tenant_id)
        await ProductService._invalidate_product_caches(tenant_id)

        return BulkMarginRuleResponse(
            updated_count=updated_count,
            skipped_count=skipped_count,
            orders_recalculated=orders_recalculated,
            message=(
                f"Applied {pct}% cost rule to {updated_count} product(s)"
                + (
                    f" and recalculated {orders_recalculated} historical order(s)."
                    if orders_recalculated > 0
                    else "."
                )
            ),
        )

    @staticmethod
    async def import_products_from_orders(
        db: AsyncSession, tenant_id: str
    ) -> OrderCatalogBootstrapResponse:
        """
        Auto-discover products that were already ordered (via webhook, F-commerce, or manual orders)
        but do not yet exist in the Product catalog, creating them with Missing Cost so merchants
        can prioritize costing items that actually generate revenue.
        """
        existing_res = await db.execute(select(Product).where(Product.tenant_id == tenant_id))
        existing_products = existing_res.scalars().all()
        by_sku = {p.sku.strip().lower(): p for p in existing_products if p.sku}
        by_name = {p.name.strip().lower(): p for p in existing_products if p.name}

        items_stmt = (
            select(OrderItem)
            .join(Order, OrderItem.order_id == Order.id)
            .where(Order.tenant_id == tenant_id)
            .order_by(Order.order_date.desc())
        )
        items_res = await db.execute(items_stmt)
        order_items = items_res.scalars().all()

        created = 0
        matched = 0
        seen_keys = set()

        for item in order_items:
            raw_sku = (item.sku or "").strip()
            raw_name = (item.product_name or "").strip()
            if not raw_name and not raw_sku:
                continue

            sku_key = raw_sku.lower() if raw_sku else None
            name_key = raw_name.lower() if raw_name else None
            dedup_key = sku_key or name_key
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            found = (by_sku.get(sku_key) if sku_key else None) or (
                by_name.get(name_key) if name_key else None
            )
            if found:
                matched += 1
                continue

            generated_sku = raw_sku or f"ORD-{re.sub(r'[^A-Z0-9]+', '', raw_name.upper())[:12]}-{created + 1}"
            if generated_sku.lower() in by_sku:
                generated_sku = f"{generated_sku}-{created + 1}"

            prod = Product(
                tenant_id=tenant_id,
                name=raw_name or raw_sku,
                sku=generated_sku,
                category="From Orders",
                regular_price=Decimal(item.unit_price or 0),
                cost_price=None,
                packaging_cost=Decimal("0.00"),
                handling_cost=Decimal("0.00"),
                is_active=True,
            )
            db.add(prod)
            by_sku[generated_sku.lower()] = prod
            if name_key:
                by_name[name_key] = prod
            created += 1

        await db.commit()
        await ProductService._invalidate_product_caches(tenant_id)

        return OrderCatalogBootstrapResponse(
            created_products=created,
            existing_matched=matched,
            message=(
                f"Imported {created} new product(s) from your orders ({matched} already in catalog)."
                if created > 0
                else f"All {matched} ordered product(s) are already in your catalog."
            ),
        )

    @staticmethod
    async def sync_woocommerce_products(
        db: AsyncSession,
        tenant_id: str,
        req: WooCommerceProductSyncRequest,
    ) -> WooCommerceProductSyncResponse:
        """
        Pull all published products & variations from the connected WooCommerce store
        via paginated REST API v3, idempotently upserting by SKU/name and auto-detecting
        COGS meta keys (_wc_cog_cost, _alg_wc_cog_cost, _purchase_price, etc.).
        """
        from app.modules.orders.woocommerce import WooCommerceConnector
        from app.modules.couriers.crypto import decrypt_secret

        conn = await WooCommerceConnector._get_wc_connection(db, tenant_id)
        if not conn or not conn.api_consumer_key or not conn.api_consumer_secret:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "WooCommerce REST API credentials are not connected yet. "
                    "Please connect your WooCommerce Read/Write API keys from Overview Step 1 or Orders -> Connect Store first."
                ),
            )

        store_url = WooCommerceConnector.normalize_store_url(
            conn.api_store_url or conn.source_host or ""
        )
        ck = decrypt_secret(conn.api_consumer_key)
        cs = decrypt_secret(conn.api_consumer_secret)
        if not store_url or not ck or not cs:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Incomplete WooCommerce REST API configuration (missing Store URL or keys).",
            )

        is_mock = WooCommerceConnector.is_mock_wc_key(ck)
        wc_products: List[Dict[str, Any]] = []
        variations_by_wc_id: Dict[int, List[Dict[str, Any]]] = {}

        if is_mock:
            wc_products = [
                {
                    "id": 9001,
                    "name": "King Size Luxury Cotton Bedsheet",
                    "sku": "BED-KING-001",
                    "type": "simple",
                    "regular_price": "1850",
                    "price": "1850",
                    "categories": [{"name": "Bedsheets"}],
                    "images": [{"src": "https://example.com/bedsheet-king.jpg"}],
                    "short_description": "<p>100% combed cotton king size bedsheet with 2 pillow covers.</p>",
                    "meta_data": [{"key": "_wc_cog_cost", "value": "980"}],
                },
                {
                    "id": 9002,
                    "name": "Queen Size Floral Bedsheet Set",
                    "sku": "BED-QUEEN-002",
                    "type": "variable",
                    "regular_price": "1450",
                    "price": "1450",
                    "categories": [{"name": "Bedsheets"}],
                    "images": [],
                    "short_description": "Soft floral print queen bedsheet.",
                    "meta_data": [],
                },
                {
                    "id": 9003,
                    "name": "Microfiber Pillow Pair",
                    "sku": "",
                    "type": "simple",
                    "regular_price": "790",
                    "price": "790",
                    "categories": [{"name": "Pillows"}],
                    "images": [],
                    "short_description": "Ultra-soft hotel quality pillow pair.",
                    "meta_data": [],
                },
                {
                    "id": 9004,
                    "name": "Microfiber Pillow Pair",
                    "sku": "",
                    "type": "simple",
                    "regular_price": "850",
                    "price": "850",
                    "categories": [{"name": "Pillows"}],
                    "images": [],
                    "short_description": "Same title, distinct WC ID (design #2).",
                    "meta_data": [],
                },
            ]
            if req.include_variations:
                variations_by_wc_id[9002] = [
                    {
                        "id": 90021,
                        "sku": "BED-QUEEN-002-BLUE",
                        "regular_price": "1450",
                        "price": "1450",
                        "stock_quantity": 25,
                        "attributes": [{"name": "Color", "option": "Blue"}],
                        "meta_data": [{"key": "_alg_wc_cog_cost", "value": "760"}],
                    },
                    {
                        "id": 90022,
                        "sku": "BED-QUEEN-002-ROSE",
                        "regular_price": "1500",
                        "price": "1500",
                        "stock_quantity": 18,
                        "attributes": [{"name": "Color", "option": "Rose"}],
                        "meta_data": [],
                    },
                ]
        else:
            endpoint = f"{store_url}/wp-json/wc/v3/products"
            try:
                async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
                    for page in range(1, req.max_pages + 1):
                        resp = await client.get(
                            endpoint,
                            params={"per_page": 100, "page": page, "status": "publish"},
                            auth=(ck, cs),
                            headers={"Accept": "application/json"},
                        )
                        if resp.status_code != 200:
                            detail_msg = resp.text[:200]
                            raise HTTPException(
                                status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"WooCommerce Products API returned HTTP {resp.status_code}: {detail_msg}",
                            )
                        batch = resp.json()
                        if not isinstance(batch, list) or len(batch) == 0:
                            break
                        wc_products.extend(batch)

                        total_pages_hdr = resp.headers.get("X-WP-TotalPages") or resp.headers.get("x-wp-totalpages")
                        if total_pages_hdr and page >= int(total_pages_hdr):
                            break
                        if len(batch) < 100:
                            break

                    if req.include_variations:
                        variable_prods = [
                            wp for wp in wc_products if wp.get("type") == "variable" and wp.get("id")
                        ]
                        for wp in variable_prods[:50]:
                            wc_id = wp["id"]
                            try:
                                v_resp = await client.get(
                                    f"{endpoint}/{wc_id}/variations",
                                    params={"per_page": 100},
                                    auth=(ck, cs),
                                    headers={"Accept": "application/json"},
                                )
                                if v_resp.status_code == 200:
                                    v_list = v_resp.json()
                                    if isinstance(v_list, list):
                                        variations_by_wc_id[wc_id] = v_list
                            except Exception as ve:
                                logger.warning(f"Failed to fetch variations for WC product {wc_id}: {ve}")
            except HTTPException:
                raise
            except Exception as e:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Could not connect to WooCommerce store ({store_url}): {e}",
                )

        existing_res = await db.execute(
            select(Product)
            .where(Product.tenant_id == tenant_id)
            .options(selectinload(Product.variants))
        )
        existing_products = existing_res.scalars().all()
        by_sku = {p.sku.strip().lower(): p for p in existing_products if p.sku}
        by_name = {p.name.strip().lower(): p for p in existing_products if p.name}

        created_count = 0
        updated_count = 0
        synced_variants = 0
        costs_auto_detected = 0

        for wp in wc_products:
            wc_id = wp.get("id")
            name = (wp.get("name") or f"WooCommerce Product #{wc_id}").strip()
            raw_sku = (wp.get("sku") or "").strip()
            sku = raw_sku if raw_sku else f"WC-{wc_id}"

            price_dec = (
                _parse_decimal(wp.get("regular_price"))
                or _parse_decimal(wp.get("price"))
                or _parse_decimal(wp.get("sale_price"))
                or Decimal("0.00")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            categories = wp.get("categories") or []
            category_name = (
                str(categories[0].get("name")).strip()
                if isinstance(categories, list) and len(categories) > 0 and isinstance(categories[0], dict)
                else None
            )
            images = wp.get("images") or []
            image_url = (
                str(images[0].get("src")).strip()
                if isinstance(images, list) and len(images) > 0 and isinstance(images[0], dict)
                else None
            )
            description = _strip_html(wp.get("short_description") or wp.get("description"))
            detected_cost = _extract_wc_cogs(wp.get("meta_data"))

            existing = by_sku.get(sku.lower())
            if not existing:
                name_candidate = by_name.get(name.lower())
                # Only fall back to name-matching for manually/order-created items without a distinct store SKU
                if (
                    name_candidate
                    and not (name_candidate.sku or "").upper().startswith("WC-")
                    and (not raw_sku or not name_candidate.sku)
                ):
                    existing = name_candidate

            if existing:
                existing.name = name
                if not existing.sku:
                    existing.sku = sku
                    by_sku[sku.lower()] = existing
                if price_dec > Decimal("0"):
                    existing.regular_price = price_dec
                if category_name:
                    existing.category = category_name
                if image_url:
                    existing.image_url = image_url
                if description and not existing.description:
                    existing.description = description
                if detected_cost is not None and (
                    existing.cost_price is None or existing.cost_price == Decimal("0")
                ):
                    old_c = existing.cost_price
                    existing.cost_price = detected_cost
                    db.add(
                        ProductCostHistory(
                            tenant_id=tenant_id,
                            product_id=existing.id,
                            old_cost_price=old_c,
                            new_cost_price=detected_cost,
                            reason="Auto-imported from WooCommerce COGS meta",
                        )
                    )
                    costs_auto_detected += 1
                product_obj = existing
                updated_count += 1
            else:
                product_obj = Product(
                    tenant_id=tenant_id,
                    name=name,
                    sku=sku,
                    category=category_name,
                    description=description,
                    image_url=image_url,
                    regular_price=price_dec,
                    cost_price=detected_cost,
                    packaging_cost=Decimal("0.00"),
                    handling_cost=Decimal("0.00"),
                    is_active=True,
                )
                db.add(product_obj)
                await db.flush()
                if detected_cost is not None:
                    db.add(
                        ProductCostHistory(
                            tenant_id=tenant_id,
                            product_id=product_obj.id,
                            old_cost_price=None,
                            new_cost_price=detected_cost,
                            reason="Auto-imported from WooCommerce COGS meta",
                        )
                    )
                    costs_auto_detected += 1
                by_sku[sku.lower()] = product_obj
                by_name[name.lower()] = product_obj
                created_count += 1

            wc_vars = variations_by_wc_id.get(wc_id, [])
            if wc_vars:
                existing_vars = list(existing.variants or []) if existing else []
                v_by_sku = {v.sku.strip().lower(): v for v in existing_vars if v.sku}
                v_by_name = {v.name.strip().lower(): v for v in existing_vars if v.name}

                for wv in wc_vars:
                    wv_id = wv.get("id")
                    attrs = wv.get("attributes") or []
                    attr_dict = {}
                    attr_parts = []
                    for a in attrs:
                        if isinstance(a, dict):
                            an = str(a.get("name") or "Option")
                            ao = str(a.get("option") or "").strip()
                            if ao:
                                attr_dict[an] = ao
                                attr_parts.append(ao)
                    v_name = " / ".join(attr_parts) if attr_parts else f"Variant #{wv_id}"
                    v_sku = (wv.get("sku") or "").strip() or f"{sku}-V{wv_id}"
                    v_price = (
                        _parse_decimal(wv.get("regular_price"))
                        or _parse_decimal(wv.get("price"))
                        or price_dec
                    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    v_cost = _extract_wc_cogs(wv.get("meta_data"))
                    v_stock = int(wv.get("stock_quantity") or 0)

                    ex_v = v_by_sku.get(v_sku.lower()) or v_by_name.get(v_name.lower())
                    if ex_v:
                        ex_v.name = v_name
                        ex_v.price = v_price
                        ex_v.stock_quantity = v_stock
                        if attr_dict:
                            ex_v.attributes = attr_dict
                        if v_cost is not None and (ex_v.cost_price is None or ex_v.cost_price == 0):
                            ex_v.cost_price = v_cost
                            costs_auto_detected += 1
                    else:
                        new_v = ProductVariant(
                            tenant_id=tenant_id,
                            product_id=product_obj.id,
                            name=v_name,
                            sku=v_sku,
                            price=v_price,
                            cost_price=v_cost or product_obj.cost_price,
                            stock_quantity=v_stock,
                            attributes=attr_dict or None,
                            is_active=True,
                        )
                        db.add(new_v)
                        if v_cost is not None:
                            costs_auto_detected += 1
                    synced_variants += 1

        await db.commit()

        orders_recalculated = 0
        if req.auto_backfill_orders and (costs_auto_detected > 0 or created_count > 0):
            orders_recalculated = await ProductService._run_cogs_backfill(db, tenant_id)
        await ProductService._invalidate_product_caches(tenant_id)

        mode = "mock" if is_mock else "live"
        return WooCommerceProductSyncResponse(
            mode=mode,
            store_url=store_url,
            fetched_products=len(wc_products),
            created_products=created_count,
            updated_products=updated_count,
            synced_variants=synced_variants,
            costs_auto_detected=costs_auto_detected,
            orders_recalculated=orders_recalculated,
            message=(
                f"Synced {len(wc_products)} product(s) from WooCommerce "
                f"({created_count} new, {updated_count} updated, {synced_variants} variants"
                + (f", {costs_auto_detected} COGS auto-detected" if costs_auto_detected else "")
                + ")."
            ),
        )

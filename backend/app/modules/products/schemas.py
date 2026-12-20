from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from decimal import Decimal
from datetime import datetime


# ==========================================
# Variant Schemas
# ==========================================
class ProductVariantBase(BaseModel):
    name: str
    sku: Optional[str] = None
    price: Optional[Decimal] = None
    cost_price: Optional[Decimal] = None
    stock_quantity: int = 0
    attributes: Optional[Dict[str, Any]] = None
    is_active: bool = True


class ProductVariantCreate(ProductVariantBase):
    pass


class ProductVariantUpdate(BaseModel):
    name: Optional[str] = None
    sku: Optional[str] = None
    price: Optional[Decimal] = None
    cost_price: Optional[Decimal] = None
    stock_quantity: Optional[int] = None
    attributes: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class ProductVariantResponse(ProductVariantBase):
    id: str
    product_id: str
    tenant_id: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ==========================================
# Cost History Schemas
# ==========================================
class ProductCostUpdate(BaseModel):
    new_cost_price: Decimal = Field(..., ge=0, description="New cost price (COGS)")
    variant_id: Optional[str] = None
    reason: Optional[str] = "Manual update"


class ProductCostHistoryResponse(BaseModel):
    id: str
    product_id: str
    variant_id: Optional[str] = None
    old_cost_price: Optional[Decimal] = None
    new_cost_price: Decimal
    effective_from: datetime
    reason: Optional[str] = None

    class Config:
        from_attributes = True


# ==========================================
# Product Schemas
# ==========================================
class ProductBase(BaseModel):
    name: str
    sku: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None
    regular_price: Decimal = Decimal("0.00")
    cost_price: Optional[Decimal] = None
    packaging_cost: Decimal = Decimal("0.00")
    handling_cost: Decimal = Decimal("0.00")
    is_active: bool = True


class ProductCreate(ProductBase):
    variants: Optional[List[ProductVariantCreate]] = None


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    sku: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None
    regular_price: Optional[Decimal] = None
    cost_price: Optional[Decimal] = None
    packaging_cost: Optional[Decimal] = None
    handling_cost: Optional[Decimal] = None
    is_active: Optional[bool] = None


class ProductResponse(ProductBase):
    id: str
    tenant_id: str
    has_cost: bool
    unit_gross_profit: Optional[Decimal] = None
    margin_percentage: Optional[Decimal] = None
    sold_units: int = 0
    order_count: int = 0
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ProductDetailResponse(ProductResponse):
    variants: List[ProductVariantResponse] = []
    cost_history: List[ProductCostHistoryResponse] = []

    class Config:
        from_attributes = True


class CostCoverageStats(BaseModel):
    total_products: int
    products_with_cost: int
    products_missing_cost: int
    cost_coverage_percentage: float
    products_without_profit: int = 0  # Cost and packaging reach or exceed the selling price
    total_variants: int
    variants_with_cost: int


class PaginatedProductsResponse(BaseModel):
    items: List[ProductResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
    categories: List[str]


# ==========================================
# Bulk Cost Upload Schemas
# ==========================================
class BulkCostItem(BaseModel):
    sku: Optional[str] = None
    product_name: Optional[str] = None
    cost_price: Decimal = Field(..., ge=0)
    packaging_cost: Optional[Decimal] = Field(default=None, ge=0)
    handling_cost: Optional[Decimal] = Field(default=None, ge=0)
    reason: Optional[str] = "Bulk CSV cost upload"


class BulkCostUploadRequest(BaseModel):
    items: List[BulkCostItem]
    auto_backfill_orders: bool = True


class BulkCostUploadResult(BaseModel):
    updated_count: int
    failed_count: int
    orders_recalculated: int = 0
    errors: List[dict] = []


# ==========================================
# Scalable Sync & Bulk Margin Rule Schemas
# ==========================================
class WooCommerceProductSyncRequest(BaseModel):
    include_variations: bool = True
    auto_backfill_orders: bool = True
    max_pages: int = Field(default=20, ge=1, le=100)


class WooCommerceProductSyncResponse(BaseModel):
    mode: str
    store_url: str
    fetched_products: int
    created_products: int
    updated_products: int
    synced_variants: int
    costs_auto_detected: int
    orders_recalculated: int = 0
    message: str


class BulkMarginRuleRequest(BaseModel):
    cost_percent_of_price: Decimal = Field(..., gt=0, le=100)
    packaging_cost: Optional[Decimal] = Field(default=None, ge=0)
    handling_cost: Optional[Decimal] = Field(default=None, ge=0)
    only_missing_cost: bool = True
    category: Optional[str] = None
    reason: Optional[str] = None
    auto_backfill_orders: bool = True


class BulkMarginRuleResponse(BaseModel):
    updated_count: int
    skipped_count: int
    orders_recalculated: int = 0
    message: str


class OrderCatalogBootstrapResponse(BaseModel):
    created_products: int
    existing_matched: int
    message: str

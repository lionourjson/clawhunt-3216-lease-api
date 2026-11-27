"""示例资源：商品（Item）。金额一律以「分」存整数（price_cents），严禁存小数。"""
import uuid

from sqlalchemy import BigInteger, CheckConstraint, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AuditMixin, Base


class Item(AuditMixin, Base):
    __tablename__ = "items"
    __table_args__ = (
        # 金额以分存整数：不允许负数（0 表示免费/赠品）
        CheckConstraint("price_cents >= 0", name="ck_items_price_cents_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # 金额示例字段：单位是分（integer），比如 12.50 元 -> 1250
    price_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
